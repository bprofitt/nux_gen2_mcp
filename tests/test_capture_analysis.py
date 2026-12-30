"""Only synthetic local capture records. No MIDI ports or private data."""
import json
import struct
from pathlib import Path

import pytest

from nux_mg30_mcp import capture_analysis as analysis
from nux_mg30_mcp import protocol as P
from nux_mg30_mcp.ir import pack_pairs
from nux_mg30_mcp.nam import pack_bits

FIX = Path(__file__).parent / 'fixtures' / 'gen2'


def sysex(data, direction='rx'):
    return direction, bytes([0xF0, *data, 0xF7])


def frame(cmd, op, body, direction='rx'):
    return sysex(P.HEADER + [cmd, op] + body, direction)


def position(field, slot=73):
    return [frame(21, 0, [], 'tx'), frame(21, 2, [slot, 0, 0, field, 0, 0, 0, 0])]


def preset(cmd, part, slot=73, gain=12):
    data = json.loads((FIX / f'current{part}.json').read_text())
    data[3] = cmd
    data[5] = slot
    return P.set_slots(data, {**P.name_slots('Private Tone'), 28: gain})


def read(data, slot=None):
    cmd, _, actual, part = data[3:7]
    return [sysex(P.read_request(cmd, actual if slot is None else slot, part), 'tx'), sysex(data)]


def summarize(tmp_path, events):
    path = tmp_path / 'traffic.jsonl'
    with path.open('w') as stream:
        for index, (direction, raw) in enumerate(events):
            record = {'utc': '2026-01-01T01:23:45+00:00', 'monotonic': 100000 + index,
                      'direction': direction, 'hex': raw.hex(' '), 'serial': 'private-id'}
            stream.write(json.dumps(record) + '\n')
    original = path.read_bytes()
    result = analysis.analyze_capture(tmp_path)
    assert result == analysis.analyze_capture(path)
    text = json.dumps(result, allow_nan=False)
    for private in ('Private Tone', 'private-id', str(tmp_path), '01:23:45', '2026-01-01',
                    'private name', '07A', 'f0 43 58', '100000'):
        assert private not in text
    assert path.read_bytes() == original
    return result


def test_scene_transitions_are_descriptive_and_require_fresh_replies(tmp_path):
    events = position(0)
    for i in range(3):
        events.extend(read(preset(P.CMD_CURRENT, i)))
    events.extend([('rx', bytes([0xB0, 79, 1])), ('rx-stale', bytes([0xB1, 24, 20])),
                   frame(0x7E, 2, [0] * 8), frame(0x7E, 2, [0] * 8, 'rx-stale')])
    events.extend(position(2))
    for i in range(3):
        events.extend(read(preset(P.CMD_CURRENT, i, gain=31 if i == 1 else 12)))
    events.append(('tx', bytes([0xB0, 79, 1])))
    events.extend(position(2))
    events.extend(read(preset(P.CMD_CURRENT, 1), slot=14))
    events.append(('rx', bytes([0xC0, 73])))
    events.extend(position(1))
    result = summarize(tmp_path, events)
    scenes = result['scenes']
    assert scenes['position_counts'] == [1, 1, 2]
    assert scenes['same_program_transitions'] == {'0->2': 1, '2->2': 1}
    assert scenes['changed_parts_across_field_changes'] == {'1': 1}
    assert scenes['current_parts_by_last_field'] == [[1, 1, 1], [0, 0, 0], [1, 1, 1]]
    assert scenes['notifications_7e'] == {'rx': 1, 'rx-stale': 1}
    assert scenes['cc_counts'] == {'rx': {'79': 1}, 'tx': {'79': 1}, 'rx-stale': {'24': 1}}
    assert scenes['intervals_with_events']['rx_7e']['changed'] == 1
    assert scenes['intervals_with_events']['rx_cc79']['changed'] == 1
    assert scenes['intervals_with_events']['tx_cc79']['unchanged'] == 1
    assert result['reads']['current']['wrong_slot'] == 1


@pytest.mark.parametrize('complete', [True, False])
def test_scene_observer_brackets_each_snapshot_with_position_reads(tmp_path, complete):
    events = position(1)
    for i in range(3 if complete else 2):
        events.extend(read(preset(P.CMD_CURRENT, i)))
    events.extend(position(1))
    events.append(frame(0x7E, 2, [0] * 8))
    events.extend(position(0))
    for i in range(3):
        events.extend(read(preset(P.CMD_CURRENT, i, gain=20)))
    events.extend(position(0))
    scenes = summarize(tmp_path, events)['scenes']
    assert scenes['intervals_with_events'] == {'rx_7e': {'changed': 1, 'unchanged': 0}}
    assert scenes['changed_parts_across_field_changes'] == ({'0,1,2': 1} if complete else {})


def test_cc80_evidence_tracks_only_last_fresh_event_for_same_program(tmp_path):
    events = position(0)
    events.extend([('rx', bytes([0xB0, 80, 5])), ('rx', bytes([0xB0, 80, 8])),
                   ('rx-stale', bytes([0xB0, 80, 1]))])
    events.extend(position(2))
    events.append(('tx', bytes([0xB0, 80, 2])))
    events.extend(position(2))
    events.append(('rx', bytes([0xB0, 80, 5])))
    events.extend(position(1, slot=20))
    scenes = summarize(tmp_path, events)['scenes']
    assert scenes['cc80_values'] == {'rx': {'5': 2, '8': 1}, 'tx': {'2': 1}, 'rx-stale': {'1': 1}}
    assert scenes['fields_after_last_cc80'] == {'rx': {'8': [0, 0, 1]}, 'tx': {'2': [0, 0, 1]}}
    assert scenes['intervals_with_events'] == {'rx_cc80': {'changed': 1, 'unchanged': 0},
                                               'tx_cc80': {'changed': 0, 'unchanged': 1}}


def test_collection_reads_separate_from_paired_ir_transactions(tmp_path):
    events = ir_frames(0x6A, 0, True)
    wrong_address = pack_pairs(struct.pack('<HH', 64, 0))
    events.append(frame(0x6A, 0, wrong_address + [0, 0], 'tx'))
    result = summarize(tmp_path, events)
    assert result['reads']['collection_audio']['matched'] == 1
    assert result['events']['malformed'] == 1
    assert result['ir_transfers']['started'] == 0


def nam_request(offset=None):
    raw = (bytes([0, 9, 4]) + bytes(145) if offset is None else
           struct.pack('<4BII', 0, 9, 0, 0, offset, 8192) + bytes(136))
    return frame(0x58, P.OP_READ, pack_bits(raw), 'tx')


def nam_data(offset=None, padded=False):
    if offset is None:
        # Metadata bytes 3..7 have no specified interpretation.
        return struct.pack('<4BII128s', 0, 9, 4, 17, 81, 128, b'private name')
    body = b'private name'.ljust(min(136, 8192 - offset), b'Q')
    return struct.pack('<4BII', 0, 9, 0, 2, offset, 8192) + (body.ljust(136, b'\0') if padded else body)


@pytest.mark.parametrize('padded', [True, False])
def test_nam_read_counts_and_packet_lengths_with_short_or_padded_tail(tmp_path, padded):
    events = []
    for offset in [None, *range(0, 8192, 136), None]:
        events.extend([nam_request(offset), frame(0x58, 2, pack_bits(nam_data(offset, padded)))])
    events.append(frame(0x58, 2, pack_bits(nam_data(0)), 'rx-stale'))
    reads = summarize(tmp_path, events)['reads']
    assert reads['nam_metadata'] == {'requests': 2, 'matched': 2, 'unpaired': 0,
                                     'mismatches': {}, 'reply_lengths': {'165': 2}}
    assert reads['nam_model'] == {'requests': 61, 'matched': 61, 'unpaired': 0,
                                  'mismatches': {},
                                  'reply_lengths': {'175': 61} if padded else {'175': 60, '56': 1}}


def test_nam_mismatch_reasons_leave_fresh_request_pending(tmp_path):
    events = [nam_request(8160)]
    raw = nam_data(8160, padded=True)
    for index in (0, 1, 2, 4, 8, -1):
        broken = bytearray(raw)
        broken[index] ^= 1
        events.append(frame(0x58, 2, pack_bits(broken)))
    packed = pack_bits(raw)
    events.append(frame(0x58, 2, packed[:-1]))
    events.append(frame(0x58, 2, packed[:-1] + [64]))
    events.append(frame(0x58, 2, packed))
    events.append(frame(0x58, 2, packed))
    events.append(frame(0x58, 2, []))
    events.append(nam_request())
    metadata = bytearray(nam_data())
    metadata[8] ^= 1
    events.append(frame(0x58, 2, pack_bits(metadata)))
    reads = summarize(tmp_path, events)['reads']
    assert reads['nam_model']['mismatches'] == dict.fromkeys(
        ('kind', 'slot', 'subcommand', 'offset', 'total', 'padding', 'length', 'packing'), 1)
    assert reads['nam_model']['requests'] == reads['nam_model']['matched'] == 1
    assert reads['nam_model']['unpaired'] == reads['nam_unknown']['unpaired'] == 1
    assert reads['nam_metadata']['matched'] == 0
    assert reads['nam_metadata']['mismatches'] == {'total': 1}


def test_bad_nam_requests_and_unbounded_length_variation(tmp_path):
    events = [nam_request(8192), nam_request(8),
              frame(0x58, 0, pack_bits(bytes([0, 10, 4]) + bytes(145)), 'tx'),
              frame(0x58, 0, pack_bits(nam_data(0)), 'tx'), nam_request(0)]
    events.extend(frame(0x58, 2, [0] * n) for n in range(20))
    events.append(frame(0x58, 2, pack_bits(nam_data(0))))
    result = summarize(tmp_path, events)
    assert result['events']['malformed'] == 4
    model = result['reads']['nam_model']
    assert model['requests'] == model['matched'] == 1
    assert model['mismatches'] == {'length': 20}
    assert model['reply_lengths']['other'] == 12 and model['reply_lengths']['175'] == 1


def _preset_write():
    events = []
    for i in range(3):
        part = preset(P.CMD_PRESET, i)
        events.append(sysex(P.as_write(part, 73), 'tx'))
        events.append(frame(P.CMD_PRESET, P.OP_ACK, [73, i] + [0] * 6))
    events.append(sysex(P.commit_request(73), 'tx'))
    events.append(frame(P.CMD_COMMIT, P.OP_ACK, [1] + [0] * 7))
    return events


@pytest.mark.parametrize('outcome', ['incomplete', 'different_readbacks', 'identical_readbacks'])
def test_acknowledgement_is_independent_of_all_part_readback(tmp_path, outcome):
    events = _preset_write()
    for i in range(3):
        if i == 2 and outcome == 'incomplete':
            break
        gain = 88 if i == 2 and outcome == 'different_readbacks' else 12
        events.extend(read(preset(P.CMD_PRESET, i, gain=gain)))
    result = summarize(tmp_path, events)
    assert result['preset_transfers']['started'] == result['preset_transfers']['complete_writes'] == 1
    assert result['preset_transfers'][outcome] == 1
    assert result['acknowledgements']['stored']['lengths'] == {'13': 3}
    assert result['acknowledgements']['stored']['address_bytes_equal'] == 3
    assert result['acknowledgements']['commit']['address_bytes_different'] == 1


def test_mixed_and_stale_replies_do_not_establish_readback(tmp_path):
    events = _preset_write()
    events.extend(read(preset(P.CMD_PRESET, 0)))
    events.extend(read(preset(P.CMD_PRESET, 1)))
    events.extend(read(preset(P.CMD_PRESET, 2, slot=33)))
    events.append(sysex(P.read_request(P.CMD_PRESET, 73, 2), 'tx'))
    events.append(sysex(preset(P.CMD_PRESET, 2), 'rx-stale'))
    events.append(sysex(preset(P.CMD_PRESET, 1)))
    events.append(frame(P.CMD_PRESET, P.OP_ACK, [73, 2]))
    events.append(frame(P.CMD_PRESET, P.OP_ACK, [73, 2], 'rx-stale'))
    result = summarize(tmp_path, events)
    assert result['preset_transfers']['incomplete'] == 1
    assert result['preset_transfers']['identical_readbacks'] == 0
    assert result['reads']['stored']['wrong_part_or_offset'] == 1
    assert result['acknowledgements']['stored']['lengths'] == {'13': 3, '7': 1}
    assert result['acknowledgements']['stored']['unpaired'] == 1
    assert result['events']['rx-stale'] == 2


def ir_frames(cmd, offset, reading, corrupt=False):
    if cmd == 9:
        address = [14]
        raw = bytearray(struct.pack('<I32s', 1, b'private name'))
    else:
        address = pack_pairs(struct.pack('<HH', 14, offset))
        raw = bytearray(128)
        if cmd == 0x11 and offset == 576 and reading:
            raw[48:] = b'\xFF' * 80
    if corrupt:
        raw[47 if cmd == 0x11 else 0] ^= 1
    payload = address + pack_pairs(raw)
    if reading:
        return [frame(cmd, 0, address + [0] * (8 - len(address)), 'tx'), frame(cmd, 2, payload)]
    return [frame(cmd, 1, payload, 'tx'), frame(cmd, 3, [1] + [0] * 7)]


@pytest.mark.parametrize('corrupt', [False, True])
def test_ir_comparison_requires_audio_graph_and_metadata_but_ignores_padding(tmp_path, corrupt):
    events = []
    audio = [(16, i) for i in range(0, 2048, 32)]
    graph = [(17, i) for i in range(0, 600, 64)]
    for cmd, offset in [*audio, (9, 0), *graph]:
        events.extend(ir_frames(cmd, offset, False))
    for cmd, offset in [(9, 0), *audio, *graph]:
        events.extend(ir_frames(cmd, offset, True, corrupt and cmd == 17 and offset == 576))
    result = summarize(tmp_path, events)
    assert result['acknowledgements']['ir_graph']['paired_by_command'] == 10
    assert result['reads']['ir_audio']['matched'] == 64
    assert result['reads']['ir_metadata']['matched'] == 1
    assert result['ir_transfers']['identical_readbacks'] == int(not corrupt)
    assert result['ir_transfers']['different_readbacks'] == int(corrupt)


def test_malformed_frames_interrupt_transactions(tmp_path):
    events = _preset_write()
    events.extend([('rx', bytes([0xF0, 0x43, 0x58, 0x70])),
                   frame(0x10, 2, [4, 0, 0] + [0] * 195),
                   frame(0x0C, 2, [1, 2]), frame(0x15, 2, [0, 0, 0, 3, 0, 0, 0, 0]),
                   frame(0x09, 2, [0]), ('rx', bytes([0xC0, 0xFF]))])
    for i in range(3):
        events.extend(read(preset(P.CMD_PRESET, i)))
    result = summarize(tmp_path, events)
    assert result['events']['malformed'] == 6
    assert result['preset_transfers']['incomplete'] == 1
    assert result['preset_transfers']['identical_readbacks'] == 0


@pytest.mark.parametrize('raw', [
    b'', b'not-json', b'[]', b'{"direction":"rx", "hex": "secret"}',
    b'{"direction":"rx", "hex":"42", "hex":"42"}', b'{"direction":"secret", "hex":"42"}',
    b'{"direction":"rx", "hex":null}', b'{"direction":"rx", "hex":""}', b'\xff', b'x' * 16500,
])
def test_reject_bad_records_without_leaking_details(tmp_path, raw):
    path = tmp_path / 'secret'
    path.write_bytes(raw)
    with pytest.raises(ValueError) as error:
        analysis.analyze_capture(path)
    assert 'secret' not in str(error.value)
    with pytest.raises(ValueError) as error:
        analysis.analyze_capture(tmp_path / 'secret-missing')
    assert 'secret' not in str(error.value)
