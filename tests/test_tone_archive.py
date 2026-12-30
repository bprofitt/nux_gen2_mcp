"""One private file, two independently verified single-component restores."""
import hashlib
import json
import struct
from copy import deepcopy
from pathlib import Path

import pytest

from nux_mg30_mcp import protocol as P
from nux_mg30_mcp.device import MG30
from nux_mg30_mcp.ir import load_ir_backup, pack_pairs, unpack_pairs
from nux_mg30_mcp.preset_diff import diff_presets
from nux_mg30_mcp.tone_archive import (
    backup_tone,
    compare_tone,
    inspect_tone,
    read_tone_parts,
    restore_tone_component,
)

FIX = Path(__file__).parent / 'fixtures' / 'gen2'


class Pedal:
    """Respond only to stored-preset and per-slot IR transactions."""

    def __init__(self):
        self.parts, self.metadata, self.blocks = {}, {}, {}
        self.writes = []
        self.interrupt = None
        for slot in (0, 24):
            self.parts[slot] = []
            for part in range(3):
                frame = json.loads((FIX / f'current{part}.json').read_text())
                frame[3], frame[5] = P.CMD_PRESET, slot
                values = P.name_slots('Source' if slot else 'Target')
                values[9] = 20 if slot and part == 2 else 6
                self.parts[slot].append(P.set_slots(frame, values))
            name = 'Café'.encode() if slot else b'old'
            self.metadata[slot] = struct.pack('<I', 1) + name.ljust(31, b'\0') + b'X'
            self.blocks[slot, 0x10] = bytearray(bytes(8188) + struct.pack('<f', 0.125 if slot else 0.5))
            self.blocks[slot, 0x11] = bytearray(struct.pack('<600H', *range(600)))

    def query(self, data, predicate, **kwargs):
        assert data[:3] == P.HEADER
        cmd, op, slot, part = data[3:7]
        assert op in (P.OP_READ, P.OP_WRITE)
        if cmd == P.CMD_PRESET:
            if op == P.OP_WRITE:
                self.parts[slot][part] = data[:4] + [P.OP_DATA] + data[5:]
            reply = self.parts[slot][part].copy()
        elif cmd == P.CMD_COMMIT:
            assert op == P.OP_WRITE and slot == part
        elif cmd == 9:
            if op == P.OP_WRITE:
                self.metadata[slot] = unpack_pairs(data[6:])
            reply = P.HEADER + [9, 2, slot] + pack_pairs(self.metadata[slot])
        else:
            assert cmd in (0x10, 0x11)
            slot, offset = struct.unpack('<HH', unpack_pairs(data[5:11]))
            buffer = self.blocks[slot, cmd]
            start = offset * (4 if cmd == 0x10 else 2)
            stop = min(start + 128, len(buffer))
            if op == P.OP_WRITE:
                buffer[start:stop] = unpack_pairs(data[11:])[:stop-start]
            reply = P.HEADER + [cmd, 2] + data[5:11] + pack_pairs(buffer[start:stop].ljust(128, b'\0'))
        if op == P.OP_WRITE:
            assert kwargs['retries'] == 0
            self.writes.append((slot, cmd))
            if self.interrupt == len(self.writes):
                raise TimeoutError('Lost response')
            reply = P.HEADER + [cmd, P.OP_ACK] + data[5:7] + [0] * 6
        assert predicate(reply)
        return reply


@pytest.fixture
def device(tmp_path, monkeypatch):
    monkeypatch.setenv('MG30_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('MG30_WRITE_MODE', 'normal')
    dev = MG30()
    dev.port = dev.transport = Pedal()
    dev.identity = {'model': 'MG-30', 'firmware': 'v6.0.5'}
    return dev


def test_backup_and_summary_are_private_and_reusable(device, tmp_path):
    result = backup_tone(device, '07A')
    archive = Path(result['backup'])
    assert archive.parent == tmp_path / 'backups'
    assert archive.stat().st_mode & 0o077 == 0
    original = archive.read_bytes()
    info = inspect_tone(archive)
    assert info['checksum_verified'] and info['sha256'] == result['sha256']
    assert info['custom_ir_parts'] == [2] and info['ir_name'] == 'Café'
    assert info['preset'] == '07A' and info['ir_slot'] == 24
    assert 'main_hex' not in json.dumps(info) and 'parts' not in info
    with pytest.raises(FileExistsError):
        backup_tone(device, 24, archive)
    assert compare_tone(device, archive)['verified']
    for component in ('ir', 'preset'):
        assert restore_tone_component(device, archive, '07A', component)['unchanged']
    assert not device.transport.writes and archive.read_bytes() == original


def test_exact_cross_slot_recovery_one_component_at_a_time(device):
    pedal = device.transport
    original = deepcopy(pedal.parts)
    archive = backup_tone(device, 24)['backup']
    diff = compare_tone(device, archive, 0)
    assert not diff['verified'] and diff['mismatched_parts'] == [0, 1, 2]
    assert diff['ir_mismatches'] == ['audio', 'metadata']
    ir_step, preset_step = diff['plan']
    assert ir_step['component'] == 'ir' and ir_step['replace_required']
    assert preset_step['action'] == 'blocked'
    with pytest.raises(ValueError, match='IR first'):
        restore_tone_component(device, archive, '01A', 'preset')
    with pytest.raises(RuntimeError, match='occupied'):
        restore_tone_component(device, archive, '01A', 'ir')
    assert not pedal.writes

    recovered = restore_tone_component(device, archive, '01A', 'ir', replace=True)
    assert recovered['verified'] and recovered['target'] == '01A'
    assert load_ir_backup(recovered['original_backup'])[2]['name'] == 'old'
    assert pedal.metadata[0] == pedal.metadata[24] and pedal.parts == original
    assert len(pedal.writes) == 75
    assert all(slot == 0 and cmd in (9, 0x10, 0x11) for slot, cmd in pedal.writes)
    pending = compare_tone(device, archive, '01A')
    assert not pending['verified'] and not pending['ir_mismatches']
    assert pending['plan'][0]['component'] == 'preset' and pending['plan'][0]['action'] == 'restore'

    copied = restore_tone_component(device, archive, 0, 'preset')
    assert copied['verified'] and copied['component'] == 'preset'
    assert json.loads(Path(copied['backup']).read_text()) == {'01A': original[0]}
    assert pedal.writes[75:] == [(0, P.CMD_PRESET)] * 3 + [(0, P.CMD_COMMIT)]
    assert compare_tone(device, archive, 0)['verified'] and pedal.parts[24] == original[24]
    pedal.blocks[0, 0x11][-1] ^= 1
    assert compare_tone(device, archive, 0)['ir_mismatches'] == ['graph']


def test_empty_ir_cannot_clear_but_independent_preset_can_be_restored(device):
    pedal = device.transport
    pedal.metadata[0] = bytes(36)
    archive = backup_tone(device, 0)['backup']
    assert not inspect_tone(archive)['ir_occupied']
    plan = compare_tone(device, archive, 24)['plan']
    assert plan[0]['action'] == 'blocked' and plan[1]['action'] == 'restore'
    with pytest.raises(ValueError, match='empty'):
        restore_tone_component(device, archive, 24, 'ir', replace=True)
    assert restore_tone_component(device, archive, 24, 'preset')['verified']
    assert all(cmd in (P.CMD_COMMIT, P.CMD_PRESET) for _, cmd in pedal.writes)


@pytest.mark.parametrize('bad', ['identity', 'parts', 'paired', 'checksum', 'metadata', 'duplicate', 'size'])
def test_bad_archive_detected_offline_and_before_device_io(device, bad, monkeypatch):
    archive = Path(backup_tone(device, 24)['backup'])
    record = json.loads(archive.read_text())
    record.pop('sha256')
    if bad == 'identity':
        record['identity']['firmware'] = 'v5.0.2'
    if bad == 'parts':
        record['preset']['07A'][1][5] = 0
    if bad == 'paired':
        record['preset']['01A'] = record['preset'].pop('07A')
    if bad == 'metadata':
        record['ir']['backup_sha256'] = 'a' * 64
    checksum = hashlib.sha256(json.dumps(record, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    record['sha256'] = checksum if bad != 'checksum' else 'b' * 64
    content = json.dumps(record)
    if bad == 'duplicate':
        content = '{"ir": null,' + content[1:]
    if bad == 'size':
        content += ' ' * 262144
    archive.write_text(content)
    monkeypatch.setattr(device, 'ensure_gen2', lambda: pytest.fail('must validate before device access'))
    with pytest.raises(ValueError):
        inspect_tone(archive)
    with pytest.raises(ValueError):
        restore_tone_component(device, archive, 0, 'ir', replace=True)


def test_separate_destination_guards_and_firmware(device, monkeypatch):
    archive = backup_tone(device, 24)['backup']
    monkeypatch.setenv('MG30_WRITE_MODE', 'scratch')
    monkeypatch.setenv('MG30_SCRATCH_SLOTS', '07A')
    assert all(step['action'] == 'blocked' for step in compare_tone(device, archive, 0)['plan'])
    for component in ('ir', 'preset'):
        with pytest.raises(RuntimeError, match='outside'):
            restore_tone_component(device, archive, 0, component)
    for target, component in ((False, 'ir'), (None, 'preset'), ('07A', 'both'), ('07A', 'nam')):
        with pytest.raises(ValueError):
            restore_tone_component(device, archive, target, component)
    with pytest.raises(ValueError):
        restore_tone_component(device, archive, 24, 'preset', replace=True)
    device.identity['firmware'] = 'v5.0.2'
    for component in ('ir', 'preset'):
        with pytest.raises(RuntimeError, match='GEN2'):
            restore_tone_component(device, archive, 24, component)
    assert not device.transport.writes


def test_read_changes_cancel_archive(device, tmp_path, monkeypatch):
    query = device.transport.query
    def changed(data, *args, **kwargs):
        if data[3] == 9:
            device.transport.parts[24][1][-1] ^= 1
            monkeypatch.setattr(device.transport, 'query', query)
        return query(data, *args, **kwargs)

    monkeypatch.setattr(device.transport, 'query', changed)
    output = tmp_path / 'backup.json'
    with pytest.raises(RuntimeError, match='changed'):
        backup_tone(device, 24, output)
    assert not output.exists()


def test_unsafe_audio_can_be_preserved_but_never_written(device):
    device.transport.blocks[24, 0x10][:4] = struct.pack('<f', float('nan'))
    archive = backup_tone(device, 24)['backup']
    assert 'unsafe' in inspect_tone(archive)['ir_restore_blocker']
    for component in ('ir', 'preset'):
        with pytest.raises(ValueError):
            restore_tone_component(device, archive, 0, component, replace=component == 'ir')
    assert not device.transport.writes


def test_partial_ir_transfer_retains_backup_and_leaves_preset_untouched(device, tmp_path):
    archive = backup_tone(device, 24)['backup']
    before = deepcopy(device.transport.parts)
    device.transport.interrupt = 3
    with pytest.raises(RuntimeError, match='uncertain at audio sample 64') as failure:
        restore_tone_component(device, archive, 0, 'ir', replace=True)
    backup, = (tmp_path / 'backups').glob('ir_before_restore_0_*.json')
    assert str(backup) in str(failure.value) and load_ir_backup(backup)[2]['name'] == 'old'
    assert device.transport.parts == before and len(device.transport.writes) == 3


def test_offline_diff_validates_both_components_without_modifying_input(device, tmp_path):
    archive = Path(backup_tone(device, 24)['backup'])
    data = json.loads(archive.read_text())
    bank = tmp_path / 'bank.json'
    bank.write_text(json.dumps(data['preset']))
    assert diff_presets(MG30(), archive, bank)['preset_payloads_equal']
    original = deepcopy(data)
    assert read_tone_parts(data) == device.transport.parts[24]
    assert data == original
    data['ir']['metadata']['name'] = 'edited'
    with pytest.raises(ValueError, match='checksum'):
        read_tone_parts(data)
    archive.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='checksum'):
        diff_presets(MG30(), archive, bank)


def test_frequency_response_validates_the_entire_archive(device):
    from nux_mg30_mcp.ir_response import analyze_ir

    archive = Path(backup_tone(device, 24)['backup'])
    response = analyze_ir(archive, points=8)
    assert response['source_format'] == 'tone'
    assert response['magnitude_db'] == pytest.approx([-18.0618] * 8)
    corrupt = json.loads(archive.read_text())
    corrupt['preset']['07A'][2][-1] ^= 1
    archive.write_text(json.dumps(corrupt))
    with pytest.raises(ValueError, match='checksum'):
        analyze_ir(archive)
