"""Shared normal-mode workflows. Only synthetic files and in-memory devices."""
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from nux_mg30_mcp import ir_library, workflows
from nux_mg30_mcp import protocol as P
from nux_mg30_mcp.device import MG30
from nux_mg30_mcp.write_policy import permit_ir

FIX = Path(__file__).parent / 'fixtures' / 'gen2'


def test_library_rank_limit_and_path_confinement(tmp_path, monkeypatch):
    library = tmp_path / 'library'
    folder = library / '4x12'
    folder.mkdir(parents=True)
    (folder / 'SM-57 V30.WAV').touch()
    (folder / 'V30.wav').touch()
    outside = tmp_path / 'private.wav'
    outside.touch()
    (folder / 'V30 SM57.wav').symlink_to(outside)
    monkeypatch.setenv('MG30_IR_LIBRARY', str(library))
    rows = ir_library.discover('SM57 V30 4×12 V30')
    assert [r['score'] for r in rows] == [3, 2]
    assert rows[0]['matched'] == ['sm57', 'v30', '4x12']
    assert ir_library.discover('sm57 v30 4x12', 1) == rows[:1]
    with pytest.raises(ValueError, match='inside'):
        ir_library.inspect(str(folder / 'V30 SM57.wav'))
    with pytest.raises(ValueError, match='limit'):
        ir_library.discover(limit=0)


class CompareSlots:
    def __init__(self):
        self.requests = []

    def metadata(self, slot):
        return {'slot': slot, 'status': int(slot != 0), 'name': f'Different name {slot}'}

    def read_block(self, slot, offset, command=0x10):
        self.requests.append((slot, offset, command))
        if command == 0x10:
            return bytes([int(slot == 3)]) * 128
        if offset == 576:
            return bytes(47) + bytes([int(slot == 2)]) + b'X'*80
        return bytes(128)


def test_matching_short_circuits_misses_but_checks_last_graph_byte(monkeypatch):
    slots = CompareSlots()
    monkeypatch.setattr(ir_library, 'IRReader', lambda _: slots)
    monkeypatch.setattr(ir_library, 'load_prepared', lambda _: (bytes(8192), bytes(1200)))
    dev = Mock()
    result = ir_library.find_matching(dev, 'ir.json', last=3)
    assert result['matches'] == [1] and result['audio_only'] == [2] and result['empty'] == [0]
    assert len(slots.requests) == 2 * 74 + 1 and slots.requests[-1] == (3, 2016, 0x10)
    for index, action in enumerate(('upload', 'reuse', 'reuse_audio_different_graph',
                                    'replacement_requires_approval')):
        slots.requests.clear()
        report = ir_library.find_matching(dev, 'ir.json', preset=P.preset_name(index))
        assert report['paired']['action'] == action
        assert all(r[0] == index for r in slots.requests)
    with pytest.raises(ValueError):
        ir_library.find_matching(dev, 'ir.json', first=1, preset='01A')


def test_paired_save_validates_before_edit_and_after_selection(monkeypatch):
    dev = Mock(scene=0)
    parts = [json.loads((FIX / f'current{i}.json').read_text()) for i in range(3)]
    dev.read_current.return_value = parts
    dev.write_preset.return_value = {'verified': True}
    monkeypatch.setenv('MG30_WRITE_MODE', 'scratch')
    monkeypatch.setenv('MG30_SCRATCH_SLOTS', '01A')
    monkeypatch.setenv('MG30_SCRATCH_IR', '127')
    with pytest.raises(RuntimeError, match='outside'):
        permit_ir(127)
    with pytest.raises(ValueError):
        workflows.save_current(dev, '01A', 'bad' * 10, 0)
    with pytest.raises(ValueError):
        workflows.save_current(dev, '01A', 'Good', 1)
    with pytest.raises(RuntimeError, match='outside'):
        workflows.save_current(dev, '01B', 'Good', 1)
    assert not dev.mock_calls
    parts[0][5] = 1
    with pytest.raises(RuntimeError, match='changed'):
        workflows.save_current(dev, '01A', 'Good', 0)
    parts[0][5] = 0
    parts[0] = P.set_slots(parts[0], {9: 2})
    with pytest.raises(RuntimeError, match='no longer active'):
        workflows.save_current(dev, '01A', 'Good', 0)
    dev.write_preset.assert_not_called()
    parts[0] = P.set_slots(parts[0], {9: 20})
    result = workflows.save_current(dev, '01A', 'Good', 0)
    assert result['ir_slot'] == 0 and result['verified']
    target, saved = dev.write_preset.call_args.args
    assert target == 0 and all(P.get_name(d) == 'Good' for d in saved)
    assert P.get_block_switch(saved[0], 'ir') == (20, True)


def test_disallow_gen2_asset_operations_on_v5():
    dev = MG30()
    dev.port = object()
    dev.identity = {'model': 'MG-30', 'firmware': 'v5.0.2'}
    with pytest.raises(RuntimeError, match='v6.0.5'):
        workflows.ir_reader(dev)


def test_default_preparation_mirrors_library_without_overwriting(tmp_path, monkeypatch):
    import soundfile as sf
    root = tmp_path / 'IRs'
    cabinet = root / 'original' / 'cab.wav'
    cabinet.parent.mkdir(parents=True)
    sf.write(cabinet, [0.125], 48000)
    original = cabinet.read_bytes()
    monkeypatch.setenv('MG30_IR_LIBRARY', str(root))
    result = ir_library.prepare(cabinet)
    target = root / 'converted' / 'original' / 'cab.spectral.json'
    assert result['output'] == str(target) and target.stat().st_mode & 0o077 == 0
    assert cabinet.read_bytes() == original
    with pytest.raises(FileExistsError):
        ir_library.prepare(cabinet)
    with pytest.raises(ValueError, match='inside'):
        ir_library.prepare(tmp_path / 'outside.wav')
    with pytest.raises(ValueError):
        ir_library.prepare(cabinet, normalization='../../new')


def test_automatic_ir_output_rejects_directory_escape(tmp_path, monkeypatch):
    root = tmp_path / 'IRs'
    root.mkdir()
    wav = root / 'cab.wav'
    wav.touch()
    (root / 'converted').symlink_to(tmp_path, target_is_directory=True)
    monkeypatch.setenv('MG30_IR_LIBRARY', str(root))
    with pytest.raises(ValueError, match='converted directory'):
        ir_library.prepare(wav)
