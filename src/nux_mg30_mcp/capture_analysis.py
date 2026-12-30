"""Offline summaries of local GEN2 traffic. Never emit addresses, names or payloads."""
from __future__ import annotations

import json
import struct
from collections import Counter
from pathlib import Path

from . import protocol as P
from .collection import COLLECTION_AUDIO, COLLECTION_SLOTS
from .ir import unpack_pairs
from .nam import unpack_bits

_MAX_BYTES = 64 * 1024 * 1024
_MAX_EVENTS = 100_000
_MAX_LINE = 16 * 1024
_POSITION = 0x15
_EDITOR = 0x62
_IR_META, _IR_AUDIO, _IR_GRAPH = 9, 0x10, 0x11
_NAMES = {P.CMD_CURRENT: 'current', P.CMD_PRESET: 'stored', P.CMD_COMMIT: 'commit',
          _IR_META: 'ir_metadata', _IR_AUDIO: 'ir_audio', _IR_GRAPH: 'ir_graph',
          _POSITION: 'position', _EDITOR: 'editor', COLLECTION_AUDIO: 'collection_audio'}
# Compare the same offsets in requests and replies without assigning undocumented
# semantics to ACK body fields. Lengths exclude the outer F0 and F7.
_ADDRESS_WIDTH = {P.CMD_PRESET: 2, P.CMD_COMMIT: 2, _IR_META: 1, _IR_AUDIO: 6, _IR_GRAPH: 6}
_PRESET_ORDER = [(P.CMD_PRESET, i) for i in range(P.PARTS)]
_IR_ORDER = ([(_IR_AUDIO, i) for i in range(0, 2048, 32)] + [(_IR_META, 0)]
             + [(_IR_GRAPH, i) for i in range(0, 600, 64)])
_NAM = 0x58
_NAM_NAMES = {0: 'nam_model', 4: 'nam_metadata'}
_NAM_HEADER = struct.Struct('<4BII')
_NAM_STEP, _NAM_SIZE = 136, 8192


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate key')
    return result


def _events(source):
    """Limit input even if it is still growing. Never include a path in an error."""
    try:
        path = Path(source).expanduser()
        if path.is_dir():
            path /= 'traffic.jsonl'
        if not path.is_file():
            raise OSError
        stream = path.open('rb')
    except (OSError, ValueError, RuntimeError, TypeError):
        raise ValueError('Expected a readable MIDI traffic file or capture directory') from None
    size = count = 0
    with stream:
        while True:
            try:
                line = stream.readline(_MAX_LINE + 1)
            except OSError:
                raise ValueError('Unable to read MIDI traffic') from None
            if not line:
                break
            count += 1
            size += len(line)
            if len(line) > _MAX_LINE or count > _MAX_EVENTS or size > _MAX_BYTES:
                raise ValueError('Capture exceeds analysis limits')
            try:
                event = json.loads(line.decode('utf-8'), object_pairs_hook=_unique)
                direction = event['direction']
                if direction not in ('rx', 'rx-stale', 'tx'):
                    raise ValueError
                raw = bytes.fromhex(event['hex'])
                if not raw:
                    raise ValueError
            except (KeyError, ValueError, TypeError, RecursionError):
                raise ValueError(f'Invalid MIDI traffic record at line {count}') from None
            yield direction, raw
    if not count:
        raise ValueError('Empty MIDI traffic file')


def _payload(cmd, op, data):
    """Parse only documented transfer addresses and logical payload bytes."""
    reading = op == P.OP_READ
    if cmd == _POSITION:
        if (reading and len(data) != 5) or (not reading and (len(data) != 13 or data[8] >= 3)):
            raise ValueError
        return None, 0, None
    if cmd == _EDITOR:
        if data != P.editor_version_request():
            raise ValueError
        return None, 0, None
    if cmd == P.CMD_COMMIT:
        if len(data) != 13 or data != P.commit_request(data[5]):
            raise ValueError
        return data[5], 0, None
    if cmd in (P.CMD_CURRENT, P.CMD_PRESET):
        if reading:
            if len(data) != 13 or data != P.read_request(cmd, data[5], data[6]):
                raise ValueError
        else:
            P.validate_part(data[:4] + [P.OP_DATA] + data[5:])
        return data[5], data[6], bytes(data[7:])
    if cmd == _IR_META:
        if reading:
            if len(data) != 13 or any(data[6:]):
                raise ValueError
            return data[5], 0, None
        raw = unpack_pairs(data[6:])
        if len(raw) != 36 or int.from_bytes(raw[:4], 'little') not in (0, 1):
            raise ValueError
        return data[5], 0, raw
    if len(data) != (13 if reading else 203) or (reading and any(data[11:])):
        raise ValueError
    slot, offset = struct.unpack('<HH', unpack_pairs(data[5:11]))
    step, count = (64, 600) if cmd == _IR_GRAPH else (32, 2048)
    slots = COLLECTION_SLOTS if cmd == COLLECTION_AUDIO else 128
    if slot >= slots or offset >= count or offset % step:
        raise ValueError
    # The final graph block contains only 24 meaningful uint16 values.
    length = min(step, count - offset) * (128 // step)
    return slot, offset, None if reading else unpack_pairs(data[11:])[:length]


def _count_length(counts, length, known):
    """Keep the histogram bounded even for many distinct malformed lengths."""
    label = str(length)
    counts[label if length in known or label in counts or len(counts) < 8 else 'other'] += 1


def _nam_request(packed):
    raw = unpack_bits(packed, 148)
    kind, slot, sub, item, offset, total = _NAM_HEADER.unpack_from(raw)
    if kind or slot >= 10 or sub not in _NAM_NAMES or item or any(raw[_NAM_HEADER.size:]):
        raise ValueError
    if sub == 4:
        if offset or total:
            raise ValueError
    elif total != _NAM_SIZE or offset >= total or offset % _NAM_STEP:
        raise ValueError
    return slot, offset, sub


def _nam_mismatch(packed, slot, offset, sub):
    """Return only the first rejected condition, never a captured value."""
    useful = min(_NAM_STEP, _NAM_SIZE - offset)
    sizes = (140,) if sub == 4 else (_NAM_HEADER.size + useful, 148)
    size = len(packed) * 7 // 8
    if size not in sizes or len(packed) != (size * 8 + 6) // 7:
        return 'length'
    try:
        raw = unpack_bits(packed, size)
    except ValueError:
        return 'packing'
    kind, address, command, _, start, total = _NAM_HEADER.unpack_from(raw)
    if kind:
        return 'kind'
    if address != slot:
        return 'slot'
    if command != sub:
        return 'subcommand'
    if sub == 0 and start != offset:
        return 'offset'
    if total != (128 if sub == 4 else _NAM_SIZE):
        return 'total'
    if sub == 0 and any(raw[_NAM_HEADER.size + useful:]):
        return 'padding'
    return None


class _Transfer:
    """Compare just the next addressed readback after an ordered transfer."""

    def __init__(self, order):
        self.order = order
        self.summary = dict(started=0, complete_writes=0, identical_readbacks=0,
                            different_readbacks=0, incomplete=0)
        self.reset()

    def reset(self):
        if getattr(self, 'sent', None):
            self.summary['incomplete'] += 1
        self.sent = {}
        self.read = set()
        self.same = True
        self.ready = False

    def write(self, slot, key, payload):
        if key == self.order[0]:
            self.reset()
            self.summary['started'] += 1
            self.slot = slot
        elif (not self.sent or slot != self.slot or len(self.sent) == len(self.order)
              or key != self.order[len(self.sent)]):
            self.reset()
            return
        self.sent[key] = payload
        if self.order == _IR_ORDER and len(self.sent) == len(self.order):
            self.commit(slot)

    def commit(self, slot):
        if len(self.sent) != len(self.order) or self.slot != slot or self.ready:
            self.reset()
            return
        self.ready = True
        self.summary['complete_writes'] += 1

    def compare(self, slot, key, payload):
        if not self.ready or self.slot != slot:
            return
        if key in self.read:
            # Do not silently combine parts from separate readback attempts.
            self.reset()
            return
        self.read.add(key)
        self.same &= self.sent[key] == payload
        if len(self.read) == len(self.order):
            self.summary['identical_readbacks' if self.same else 'different_readbacks'] += 1
            self.sent.clear()
            self.reset()


class _Scenes:
    """Associate observed changes with intervals between matched position reads."""

    def __init__(self):
        self.controls = {d: Counter() for d in ('tx', 'rx', 'rx-stale')}
        self.cc80_values = {d: Counter() for d in self.controls}
        self.cc80_fields = {'rx': {}, 'tx': {}}
        self.notifications = Counter()
        self.positions = [0, 0, 0]
        self.parts = [[0] * 3 for _ in range(3)]
        self.transitions = Counter()
        self.after = {}
        self.changed_parts = Counter()
        self.reset()

    def reset(self):
        self.position = None
        self.markers = set()
        self.last_cc80 = None
        self.snapshot = {}
        self.previous = None

    def observe_control(self, direction, number, value):
        self.controls[direction][str(number)] += 1
        if number == 80:
            self.cc80_values[direction][str(value)] += 1
            if direction != 'rx-stale':
                self.last_cc80 = direction, str(value)
        if number in (79, 80) and direction != 'rx-stale':
            self.markers.add(f'{direction}_cc{number}')

    def observe_position(self, slot, field):
        self.positions[field] += 1
        if self.position is not None and self.position[0] == slot:
            before = self.position[1]
            self.transitions[f'{before}->{field}'] += 1
            for marker in self.markers:
                counts = self.after.setdefault(marker, {'changed': 0, 'unchanged': 0})
                counts['changed' if before != field else 'unchanged'] += 1
            if self.last_cc80:
                direction, value = self.last_cc80
                self.cc80_fields[direction].setdefault(value, [0, 0, 0])[field] += 1
            # The live observer polls position immediately before and after a
            # snapshot. A confirming poll must preserve a complete snapshot.
            if before != field:
                self.previous = self.snapshot if len(self.snapshot) == P.PARTS else None
                self.snapshot = {}
            elif 0 < len(self.snapshot) < P.PARTS:
                self.snapshot = {}
                self.previous = None
        else:
            self.reset()
        self.position = slot, field
        self.markers.clear()
        self.last_cc80 = None

    def observe_part(self, slot, part, payload):
        if self.position is None or self.position[0] != slot:
            return
        self.parts[self.position[1]][part] += 1
        if part in self.snapshot:
            self.snapshot = {}
            self.previous = None
        self.snapshot[part] = payload
        if self.previous and len(self.snapshot) == P.PARTS:
            changed = [str(i) for i in range(P.PARTS) if self.previous[i] != self.snapshot[i]]
            self.changed_parts[','.join(changed) or 'none'] += 1
            self.previous = None

    def summary(self):
        return {'position_counts': self.positions, 'current_parts_by_last_field': self.parts,
                'same_program_transitions': self.transitions, 'intervals_with_events': self.after,
                'changed_parts_across_field_changes': self.changed_parts,
                'cc80_values': self.cc80_values, 'fields_after_last_cc80': self.cc80_fields,
                'cc_counts': self.controls, 'notifications_7e': self.notifications}


class _Analysis:
    def __init__(self):
        self.events = Counter()
        self.acks = {}
        self.reads = {}
        self.pending = None
        self.scenes = _Scenes()
        self.preset = _Transfer(_PRESET_ORDER)
        self.ir = _Transfer(_IR_ORDER)

    def interrupt(self):
        self.pending = None
        self.scenes.reset()
        self.preset.reset()
        self.ir.reset()

    def ack_stats(self, cmd):
        return self.acks.setdefault(_NAMES[cmd], {
            'requests': 0, 'lengths': Counter(), 'paired_by_command': 0,
            'unpaired': 0, 'address_bytes_equal': 0, 'address_bytes_different': 0,
        })

    def ack(self, cmd, data):
        stats = self.ack_stats(cmd)
        _count_length(stats['lengths'], len(data), (13,))
        if not self.pending or self.pending[:2] != (cmd, P.OP_WRITE):
            stats['unpaired'] += 1
            return
        stats['paired_by_command'] += 1
        width = _ADDRESS_WIDTH.get(cmd)
        if width and len(data) >= 5 + width:
            equal = data[5:5+width] == self.pending[4]
            stats['address_bytes_equal' if equal else 'address_bytes_different'] += 1
        self.pending = None

    def nam(self, direction, data):
        packed = data[5:]
        if direction == 'tx' and data[4] == P.OP_READ:
            slot, offset, sub = _nam_request(packed)
            self.pending = (_NAM, P.OP_READ, slot, offset, sub)
        elif direction != 'rx' or data[4] != P.OP_DATA:
            self.events['other_sysex'] += 1
            return
        paired = self.pending and self.pending[0] == _NAM
        if paired:
            slot, offset, sub = self.pending[2:]
        else:
            # Classify unsolicited packets only when the header is decodable.
            size = len(packed) * 7 // 8
            sub = None
            if size in (44, 140, 148):
                try:
                    sub = unpack_bits(packed, size)[2]
                except ValueError:
                    pass
        name = _NAM_NAMES.get(sub, 'nam_unknown')
        stats = self.reads.setdefault(name, dict(requests=0, matched=0, unpaired=0,
                                                  reply_lengths=Counter(), mismatches=Counter()))
        if direction == 'tx':
            stats['requests'] += 1
            return
        _count_length(stats['reply_lengths'], len(data), (56, 165, 175))
        if not paired:
            stats['unpaired'] += 1
            return
        reason = _nam_mismatch(packed, slot, offset, sub)
        if reason:
            stats['mismatches'][reason] += 1
        else:
            stats['matched'] += 1
            self.pending = None

    def frame(self, direction, data):
        if len(data) < 5:
            raise ValueError
        cmd, op = data[3:5]
        if cmd == _NAM:
            self.nam(direction, data)
            return
        if cmd == 0x7E and op == P.OP_DATA and direction == 'rx':
            self.scenes.notifications[direction] += 1
            self.scenes.markers.add('rx_7e')
            return
        if cmd not in _NAMES:
            self.events['other_sysex'] += 1
            return
        if direction == 'rx' and op == P.OP_ACK and cmd in (*_ADDRESS_WIDTH, _EDITOR):
            self.ack(cmd, data)
            return
        if ((direction == 'tx' and op not in (P.OP_WRITE, P.OP_READ))
                or (direction == 'rx' and op != P.OP_DATA)
                or (op == P.OP_WRITE and cmd in (P.CMD_CURRENT, _POSITION, COLLECTION_AUDIO))
                or (op != P.OP_WRITE and cmd in (_EDITOR, P.CMD_COMMIT))):
            raise ValueError
        slot, offset, payload = _payload(cmd, op, data)
        transfer = self.preset if cmd in (P.CMD_PRESET, P.CMD_COMMIT) else self.ir
        if direction == 'tx':
            self.pending = (cmd, op, slot, offset, data[5:5+_ADDRESS_WIDTH.get(cmd, 0)])
        if op == P.OP_WRITE:
            self.ack_stats(cmd)['requests'] += 1
            if cmd == P.CMD_COMMIT:
                transfer.commit(slot)
            elif cmd != _EDITOR:
                transfer.write(slot, (cmd, offset), payload)
            return
        reads = self.reads.setdefault(_NAMES[cmd], dict(requests=0, matched=0, wrong_slot=0,
                                                        wrong_part_or_offset=0, unpaired=0))
        if op == P.OP_READ:
            reads['requests'] += 1
        elif not self.pending or self.pending[:2] != (cmd, P.OP_READ):
            reads['unpaired'] += 1
        elif slot != self.pending[2]:
            reads['wrong_slot'] += 1
        elif offset != self.pending[3]:
            reads['wrong_part_or_offset'] += 1
        else:
            reads['matched'] += 1
            self.pending = None
            if cmd == _POSITION:
                self.scenes.observe_position(data[5], data[8])
            elif cmd == P.CMD_CURRENT:
                self.scenes.observe_part(slot, offset, payload)
            elif cmd != COLLECTION_AUDIO:
                transfer.compare(slot, (cmd, offset), payload)

    def event(self, direction, raw):
        self.events[direction] += 1
        if direction == 'tx':
            self.pending = None
        kind = raw[0] & 0xF0
        if raw[0] == 0xF0:
            if raw[-1] != 0xF7 or any(v >= 128 for v in raw[1:-1]):
                raise ValueError
            if raw[1:4] != bytes(P.HEADER):
                if raw[1:-1] == b'CX\x00' and direction == 'tx':
                    self.interrupt()
                self.events['other_sysex'] += 1
                return
            if direction == 'rx-stale':
                if raw[4:6] == bytes([0x7E, P.OP_DATA]):
                    self.scenes.notifications[direction] += 1
                return
            self.frame(direction, list(raw[1:-1]))
        elif kind in (0xB0, 0xC0):
            if len(raw) != (3 if kind == 0xB0 else 2) or any(v >= 128 for v in raw[1:]):
                raise ValueError
            if kind == 0xC0:
                self.events['program_changes'] += 1
                self.scenes.reset()
            else:
                self.scenes.observe_control(direction, raw[1], raw[2])
        else:
            self.events['other_midi'] += 1

    def result(self):
        self.interrupt()
        return {'format': 'mg30-gen2-capture-summary-v1', 'events': self.events,
                'acknowledgements': self.acks, 'reads': self.reads, 'scenes': self.scenes.summary(),
                'preset_transfers': self.preset.summary, 'ir_transfers': self.ir.summary,
                'limits': [
                    'ACK and NAM reply lengths exclude F0 and F7. Address byte equality is only a comparison.',
                    'NAM mismatches count the first rejected condition per reply to a pending request.',
                    'Only fresh addressed replies count for readback. IR graph padding is excluded.',
                    'CC80 field counts use the last fresh event between same-program position reads.',
                    'Scene counts describe requested part indices and observed field changes. '
                    'No controller action or scene mapping is inferred.',
                    'A capture cannot establish hardware identity, audible behavior or power-cycle persistence.',
                ]}


def analyze_capture(source: str | Path) -> dict:
    """Summarize a traffic.jsonl file or capture directory locally, without MIDI I/O."""
    analysis = _Analysis()
    for direction, raw in _events(source):
        try:
            analysis.event(direction, raw)
        except ValueError:
            analysis.events['malformed'] += 1
            analysis.interrupt()
    return analysis.result()
