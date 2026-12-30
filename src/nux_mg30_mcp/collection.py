"""Experimental read-only access to the separate MG-30 COLLECTION audio bank."""

import hashlib
import struct
from pathlib import Path

from . import protocol as P
from .ir import decode_ir_backup, pack_pairs, read_ir_json, unpack_pairs
from .ir_conversion import decode_prepared
from .storage import write_json

COLLECTION_AUDIO = 0x6A
COLLECTION_SLOTS = 64
COLLECTION_FORMAT = 'mg30-gen2-collection-audio-v1'


def _validate_slot(slot):
    if type(slot) is not int or not 0 <= slot < COLLECTION_SLOTS:
        raise ValueError('COLLECTION slot must be 0..63')


def _summary(slot, audio):
    return {
        'format': COLLECTION_FORMAT, 'slot': slot, 'experimental': True,
        'samples': 2048, 'bytes': len(audio), 'scope': 'audio_bytes_only', 'restorable': False,
        'audio_sha256': hashlib.sha256(audio).hexdigest(),
        'snapshot_sha256': hashlib.sha256(bytes([slot]) + audio).hexdigest(),
    }


def decode_collection(record: dict) -> bytes:
    """Validate an audio-only snapshot, including the slot-bound checksum."""
    if not isinstance(record, dict) or record.get('format') != COLLECTION_FORMAT:
        raise ValueError('Expected a COLLECTION audio snapshot')
    _validate_slot(record.get('slot'))
    encoded = record.get('audio_hex')
    if not isinstance(encoded, str) or len(encoded) != 16384:
        raise ValueError('Expected 8192 bytes of COLLECTION audio hex')
    audio = bytes.fromhex(encoded)
    if len(audio) != 8192:
        raise ValueError('Expected 8192 bytes of COLLECTION audio')
    for key, value in _summary(record['slot'], audio).items():
        if type(record.get(key)) is not type(value) or record[key] != value:
            raise ValueError('COLLECTION snapshot metadata or checksum mismatch')
    return audio


def _reference_audio(source):
    record = read_ir_json(source)
    if record.get('format') == COLLECTION_FORMAT:
        return decode_collection(record)
    if record.get('format') == 'mg30-gen2-ir-raw-v1':
        audio, _, metadata = decode_ir_backup(record)
        if metadata['status'] != 1:
            raise ValueError('Cannot compare an empty paired IR slot')
        return audio
    return decode_prepared(record)[0]


def _read_block(transport, slot, offset):
    address = pack_pairs(struct.pack('<HH', slot, offset))
    request = P.HEADER + [COLLECTION_AUDIO, P.OP_READ] + address + [0, 0]
    prefix = P.HEADER + [COLLECTION_AUDIO, P.OP_DATA] + address
    try:
        reply = transport.query(request, lambda d: d[:11] == prefix, retries=0)
    except TimeoutError:
        raise TimeoutError(f'COLLECTION audio read timed out at sample {offset}') from None
    if (len(reply) != 203 or reply[:11] != prefix
            or any(type(value) is not int for value in reply[:11])):
        raise ValueError(f'Invalid COLLECTION audio reply at sample {offset}')
    return unpack_pairs(reply[11:])


def read_collection(device, slot, source=None, output=None):
    """Compare or export 64 addressed audio blocks. Never read a graph or change slots."""
    _validate_slot(slot)
    expected = _reference_audio(source) if source is not None else None
    target = Path(output).expanduser().absolute() if output is not None else None
    if target is not None and (target.exists() or target.is_symlink()):
        raise FileExistsError(f'COLLECTION snapshot already exists at {target}')

    with device.lock:
        device.ensure_gen2()
        audio = b''.join(_read_block(device.transport, slot, n) for n in range(0, 2048, 32))

    summary = _summary(slot, audio)
    if target is not None:
        write_json(target, {**summary, 'audio_hex': audio.hex()})
        summary['output'] = str(target)
    if expected is not None:
        summary['expected_audio_sha256'] = hashlib.sha256(expected).hexdigest()
        summary['verified'] = audio == expected
    return summary
