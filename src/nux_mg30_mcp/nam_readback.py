"""Experimental, read-only GEN2 NAM snapshots and A2-Lite comparisons.

Read framing is based on the public editor evidence cited in NAM-PROTOCOL.md.
No model data is ever transmitted. A missing block cannot be silently zero-filled.
"""
from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from pathlib import Path

from . import protocol as P
from .nam import (
    inspect_model_constraints,
    pack_bits,
    parse_nam,
    select_model,
    slot_info,
    unpack_bits,
)
from .nam_conversion import validate_a2lite_namb
from .storage import new_backup, read_json, write_json

_SIZE = 8192
_STEP = 136
_FORMAT = 'mg30-gen2-nam-raw-v1'
_PREFIX = P.HEADER + [0x58, P.OP_DATA]
_HEADER = struct.Struct('<4BII')


def _check_slot(slot):
    if type(slot) is not int or not 0 <= slot < 10:
        raise ValueError('NAM slot must be 0..9')


def _read_chunk(transport, slot, offset):
    length = min(_STEP, _SIZE - offset)
    header = _HEADER.pack(0, slot, 0, 0, offset, _SIZE)
    request = P.HEADER + [0x58, P.OP_READ] + pack_bits(header + bytes(_STEP))

    def matches(data):
        if data[:5] != _PREFIX:
            return False
        # The final packet may have exactly 32 useful bytes or a fixed buffer.
        size = (len(data) - 5) * 7 // 8
        if size not in (_HEADER.size + length, _HEADER.size + _STEP):
            return False
        try:
            raw = unpack_bits(data[5:], size)
        except ValueError:
            return False
        kind, address, sub, _, start, total = _HEADER.unpack_from(raw)
        return (kind, address, sub, start, total) == (0, slot, 0, offset, _SIZE)

    reply = transport.query(request, matches)
    if not matches(reply):
        raise ValueError(f'Unexpected NAM data at offset {offset}')
    raw = unpack_bits(reply[5:], (len(reply)-5)*7//8)
    if any(raw[_HEADER.size+length:]):
        raise ValueError('Nonzero NAM packet padding')
    return raw[3], raw[_HEADER.size:_HEADER.size+length]


@dataclass(frozen=True)
class _Snapshot:
    metadata: bytes
    item_type: int
    payload: bytes

    @property
    def digest(self):
        return hashlib.sha256(self.metadata + bytes([self.item_type]) + self.payload).hexdigest()

    def summary(self):
        return {'format': _FORMAT, 'slot': self.metadata[1], 'item_type': self.item_type,
                'name': self.metadata[12:44].split(b'\0', 1)[0].decode('utf-8', 'replace'),
                'bytes': len(self.payload), 'sha256': self.digest,
                'payload_sha256': hashlib.sha256(self.payload).hexdigest(),
                'all_zero': not any(self.payload), 'upload_enabled': False,
                'qualification': 'Experimental full read. Hardware confirmation pending.'}


def _snapshot(device, slot):
    _check_slot(slot)
    with device.lock:
        device.ensure_gen2()
        first = slot_info(device.transport, slot)
        blocks = []
        item_type = None
        for offset in range(0, _SIZE, _STEP):
            current_type, block = _read_chunk(device.transport, slot, offset)
            if item_type is not None and current_type != item_type:
                raise ValueError('NAM item type changed during read')
            item_type = current_type
            blocks.append(block)
        if slot_info(device.transport, slot) != first:
            raise RuntimeError('NAM slot metadata changed during read')
    return _Snapshot(bytes.fromhex(first['raw_hex']), item_type, b''.join(blocks))


def backup_nam(device, slot, output=None):
    """Read one slot, bracketing the weight reads with identical metadata."""
    _check_slot(slot)
    path = (Path(output).expanduser() if output else new_backup(f'nam_{slot}')).absolute()
    if path.suffix.casefold() in ('.nam', '.namb'):
        raise ValueError('Use a JSON backup filename, not a model extension')
    if path.exists() or path.is_symlink():
        raise FileExistsError(f'NAM backup already exists: {path}')
    snapshot = _snapshot(device, slot)
    write_json(path, {'format': _FORMAT, 'metadata_hex': snapshot.metadata.hex(),
                      'item_type': snapshot.item_type, 'payload_hex': snapshot.payload.hex(),
                      'sha256': snapshot.digest})
    return {**snapshot.summary(), 'backup': str(path)}


def _load(source):
    data = read_json(source, limit=32 * 1024, label='NAM backup')
    if (set(data) != {'format', 'metadata_hex', 'item_type', 'payload_hex', 'sha256'}
            or data['format'] != _FORMAT or type(data['item_type']) is not int
            or not 0 <= data['item_type'] <= 255):
        raise ValueError('Invalid GEN2 NAM backup')

    def decode(key, size):
        encoded = data[key]
        if not isinstance(encoded, str) or len(encoded) != size*2:
            raise ValueError(f'Invalid NAM {key} length')
        raw = bytes.fromhex(encoded)
        if len(raw) != size:
            raise ValueError(f'Invalid NAM {key} data')
        return raw

    metadata = decode('metadata_hex', 140)
    kind, slot, sub, _, _, size = _HEADER.unpack_from(metadata)
    _check_slot(slot)
    if (kind, sub, size) != (0, 4, 128):
        raise ValueError('Unexpected NAM backup metadata')
    snap = _Snapshot(metadata, data['item_type'], decode('payload_hex', _SIZE))
    if snap.digest != data['sha256']:
        raise ValueError('NAM backup checksum mismatch')
    return snap


def _reference(source, submodel):
    path = Path(source).expanduser()
    suffix = path.suffix.casefold()
    if type(submodel) is not int or submodel < 0 or (suffix != '.nam' and submodel):
        raise ValueError('Use a nonnegative submodel index with a .nam file only')
    if suffix not in ('.nam', '.namb'):
        original = _load(path)
        return original.payload, original
    limit = 64 * 1024 * 1024 if suffix == '.nam' else 1024 * 1024
    with path.open('rb') as stream:
        raw = stream.read(limit+1)
    if len(raw) > limit:
        raise ValueError('NAM model exceeds size limit')
    if suffix == '.namb':
        report = validate_a2lite_namb(raw)
        weights = raw[report['weights_offset']:]
    else:
        model = parse_nam(raw)
        checks = inspect_model_constraints(model, submodel)
        if not checks['offline_conversion_candidate']:
            raise ValueError('; '.join(checks['offline_conversion_errors']))
        weights = struct.pack('<1871f', *select_model(model, submodel)['weights'])
    return weights.ljust(_SIZE, b'\0'), None


def _compare(snapshot, expected, original):
    report = snapshot.summary()
    mismatches = []
    if original is not None:
        if original.metadata[2:] != snapshot.metadata[2:]:
            mismatches.append('metadata')
        if original.item_type != snapshot.item_type:
            mismatches.append('item_type')
        if expected != snapshot.payload:
            mismatches.append('payload')
    else:
        boundary = 1871 * 4
        if snapshot.payload[:boundary] != expected[:boundary]:
            mismatches.append('weights')
        if any(snapshot.payload[boundary:]):
            mismatches.append('padding')
    return {**report, 'verified': not mismatches, 'mismatches': mismatches,
            'compared': 'slot record and payload' if original else 'A2-Lite float32 weights and zero padding',
            'model_loaded_confirmed': False}


def inspect_nam_backup(archive, source=None, submodel=0):
    """Validate a saved backup offline and optionally compare its contents."""
    saved = _load(archive)
    if source is not None:
        return _compare(saved, *_reference(source, submodel))
    if type(submodel) is not int or submodel != 0:
        raise ValueError('A submodel requires a reference file')
    return saved.summary()


def verify_nam(device, slot, source, submodel=0):
    """Compare one full live slot to a validated reference. Never writes."""
    _check_slot(slot)
    reference = _reference(source, submodel)
    return _compare(_snapshot(device, slot), *reference)
