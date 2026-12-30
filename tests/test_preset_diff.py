"""Offline cross-format comparisons and read-only manual scene observation."""
import json
from copy import deepcopy
from pathlib import Path

import mido
import pytest

from nux_mg30_mcp import protocol as P
from nux_mg30_mcp.device import MG30
from nux_mg30_mcp.ir import unpack_pairs
from nux_mg30_mcp.preset_diff import compare_parts, diff_presets, observe_scene

_FIX = Path(__file__).parent / 'fixtures' / 'gen2'
_IDENTITY = {'model': 'MG-30', 'firmware': 'v6.0.5'}


def _parts(program=24, cmd=P.CMD_PRESET):
    parts = [json.loads((_FIX / f'current{i}.json').read_text()) for i in range(3)]
    for part in parts:
        part[3], part[5] = cmd, program
    return parts


def test_diff_separates_visible_fields_from_unmapped_bits():
    before, after = _parts(), _parts()
    after[0] = P.set_slots(after[0], {**P.name_slots('Updated'), 94: 1, 95: 0})
    after[1] = P.set_slots(after[1], {3: P.BYPASS_FLAG | 8, 28: 99})
    # Flip a high bit co-located with a recognized change and an unknown tail byte.
    after[1][7 + 4] ^= 1
    after[2][-1] ^= 1
    original = deepcopy((before, after))
    report = compare_parts(MG30(), before, after)
    assert not report['preset_payloads_equal']
    first, second, third = report['changes']
    assert [entry['part'] for entry in report['changes']] == [0, 1, 2]
    assert first['name'] == {'before': 'GEN2 fixture', 'after': 'Updated'}
    assert first['chain']['before'] == P.CHAIN_NAMES
    assert first['chain']['after'][:2] == ['comp', 'wah']
    assert first['unmapped_payload_offsets'] == []
    amp = second['blocks']['amp']
    assert amp['before'] == {'model': 'Dual Rect', 'number': 16, 'on': True}
    assert amp['after'] == {'model': 'Class A15', 'number': 8, 'on': False}
    assert amp['raw_controls'] == [{'index': 1, 'before': 42, 'after': 99,
                                    'before_label': 'gain', 'after_label': 'gain'}]
    assert second['unmapped_payload_offsets'] == [4]
    assert third == {'part': 2, 'unmapped_payload_offsets': [212]}
    assert (before, after) == original


def test_offline_diff_export_bank_and_quicktone_ignore_only_framing_and_ir(tmp_path, monkeypatch):
    device = MG30()
    monkeypatch.setattr(device, 'connect', lambda: pytest.fail('Offline diff opened MIDI'))
    export = tmp_path / 'current.json'
    bank = tmp_path / 'bank.json'
    quicktone = tmp_path / 'tone.mg30patch'
    export.write_text(json.dumps({'identity': _IDENTITY, 'parts': _parts(24, P.CMD_CURRENT),
                                  'decoded': [{'name': 'stale'}]}))
    bank.write_text(json.dumps({'01A': _parts(0), '32D': _parts(127)}))
    record = (127).to_bytes(4, 'little') + b''.join(unpack_pairs(p[7:]) for p in _parts())
    quicktone.write_bytes(record + bytes(9901 - len(record)) + b'X')
    original = {p: p.read_bytes() for p in (export, bank, quicktone)}
    with pytest.raises(ValueError, match='multi-slot'):
        diff_presets(device, export, bank)
    with pytest.raises(ValueError, match='not found'):
        diff_presets(device, bank, export, before_preset='02A')
    for source, target in ((bank, '32D'), (quicktone, None)):
        report = diff_presets(device, export, source, before_preset=24, after_preset=target)
        assert report['before'] == '07A' and report['after'] == '32D'
        assert report['preset_payloads_equal'] and not report['changes']
        assert 'IR' in report['scope'] and 'NAM' in report['scope']
    assert original == {p: p.read_bytes() for p in original}


def test_malformed_or_wrongly_addressed_sources_are_rejected(tmp_path):
    device = MG30()
    good = tmp_path / 'one.json'
    bad = tmp_path / 'bad.json'
    good.write_text(json.dumps({'07A': _parts()}))
    assert diff_presets(device, good, good)['preset_payloads_equal']
    for entry in ({'identity': {**_IDENTITY, 'firmware': 'v5.0.2'}, 'parts': _parts()},
                  {'07A': _parts(0)}, {'07A': _parts()[:-1]}, {'07A': _parts(cmd=P.CMD_CURRENT)}):
        bad.write_text(json.dumps(entry))
        with pytest.raises(ValueError):
            diff_presets(device, bad, good)
    bad.write_text(json.dumps({'identity': _IDENTITY, 'parts': _parts()}))
    with pytest.raises(ValueError):
        diff_presets(device, good, bad, after_preset='01A')


class SceneReplay:
    """Only permit position and current-buffer reads. A manual action occurs during collect."""

    def __init__(self):
        self.positions = [(24, 0), (24, 0), (24, 2), (24, 2)]
        self.parts = _parts(24, P.CMD_CURRENT)
        self.trace = []
        self.messages = [mido.Message('control_change', control=24, value=n) for n in (50, 80)]

    def query(self, data, predicate):
        if data == P.HEADER + [0x15, P.OP_READ]:
            self.trace.append('position')
            program, scene = self.positions.pop(0)
            reply = P.HEADER + [0x15, P.OP_DATA, program, 0, 0, scene, 0, 0, 0, 0]
        else:
            assert data == P.read_request(P.CMD_CURRENT, self.parts[0][5], data[6])
            self.trace.append(data[6])
            reply = self.parts[data[6]].copy()
        assert predicate(reply)
        return reply

    def collect(self, seconds):
        self.trace.append(('collect', seconds))
        for part in self.parts:
            part[5] = self.positions[0][0]
        self.parts[1] = P.set_slots(self.parts[1], {28: 80})
        return [(0.01 * i, message) for i, message in enumerate(self.messages)]


@pytest.fixture
def device():
    dev = MG30()
    dev.port = dev.transport = SceneReplay()
    dev.identity = dict(_IDENTITY)
    return dev


def test_observation_brackets_the_manual_action_without_guessing_a_mapping(device):
    trace = device.transport.trace
    report = observe_scene(device, 2.5, ready=lambda: trace.append('ready'))
    snapshot = ['position', 0, 1, 2, 'position']
    assert trace == snapshot + ['ready', ('collect', 2.5)] + snapshot
    assert (report['scene_field_before'], report['scene_field_after']) == (0, 2)
    assert not report['program_change_observed']
    assert report['messages'] == {'control_change': 2}
    assert report['received_cc_counts'] == {'24': 2}
    assert [change['part'] for change in report['comparison']['changes']] == [1]
    assert 'cannot establish' in report['interpretation']


@pytest.mark.parametrize('event', [True, False])
def test_program_change_detected_even_if_position_returns_or_event_missing(device, event):
    if event:
        device.transport.messages.append(mido.Message('program_change', program=2))
    else:
        device.transport.positions[-2:] = [(0, 2)] * 2
    report = observe_scene(device)
    assert report['program_change_observed']
    assert report['comparison']['after'] == ('07A' if event else '01A')
    assert 'confounds' in report['interpretation']


@pytest.mark.parametrize('index,position', [(1, (24, 1)), (3, (20, 2))])
def test_unstable_snapshot_cancels_scene_report(device, index, position):
    device.transport.positions[index] = position
    with pytest.raises(RuntimeError, match='Position changed'):
        observe_scene(device)
    assert (('collect', 10) in device.transport.trace) == (index == 3)


def test_duration_and_firmware_rejected_before_observation(device):
    for seconds in (True, '10', 0, 0.9, 45.1, float('nan'), float('inf')):
        with pytest.raises(ValueError):
            observe_scene(device, seconds)
    device.identity['firmware'] = 'v5.0.2'
    with pytest.raises(RuntimeError, match='GEN2'):
        observe_scene(device)
    assert not device.transport.trace
