"""GEN2 IR reads and explicitly guarded writes recovered from QuickTone 2.6.7.16."""
import hashlib
import math
import struct
from pathlib import Path

from .storage import read_json, write_json
from .write_policy import permit_ir

HEADER = [0x43, 0x58, 0x70]
_RAW_FORMAT = 'mg30-gen2-ir-raw-v1'


def pack_pairs(raw: bytes) -> list[int]:
    if len(raw) % 2:
        raise ValueError('Pair encoding requires an even byte count')
    result = []
    for pos in range(0, len(raw), 2):
        value = int.from_bytes(raw[pos:pos+2], 'big')
        result.extend((value >> 14, (value >> 7) & 127, value & 127))
    return result


def unpack_pairs(data) -> bytes:
    if len(data) % 3 or any(type(b) is not int or not 0 <= b < 128 for b in data):
        raise ValueError('Invalid pair encoding')
    raw = bytearray()
    for pos in range(0, len(data), 3):
        a, b, c = data[pos:pos+3]
        if a > 3:
            raise ValueError('Noncanonical pair encoding')
        raw.extend(((a << 14) | (b << 7) | c).to_bytes(2, 'big'))
    return bytes(raw)


def validate_slot(slot):
    if type(slot) is not int or not 0 <= slot <= 127:
        raise ValueError('IR slot must be 0..127')


def read_ir_json(path) -> dict:
    return read_json(path, limit=128 * 1024, label='IR')


def _hex_bytes(value, length, label):
    if not isinstance(value, str) or len(value) != 2 * length:
        raise ValueError(f'Expected {length} bytes of {label} hex')
    raw = bytes.fromhex(value)
    if len(raw) != length:
        raise ValueError(f'Invalid {label} hex')
    return raw


def decode_ir_payload(record: dict) -> tuple[bytes, bytes]:
    """Decode the two wire buffers common to prepared IRs and raw backups."""
    main = _hex_bytes(record.get('main_hex'), 8192, 'IR audio')
    graph = _hex_bytes(record.get('auxiliary_hex'), 1200, 'IR graph')
    if hashlib.sha256(main + graph).hexdigest() != record.get('sha256'):
        raise ValueError('IR payload checksum mismatch')
    return main, graph


def _metadata(slot, raw):
    if len(raw) != 36:
        raise ValueError(f'IR metadata expected 36 bytes, received {len(raw)}')
    status = struct.unpack_from('<I', raw)[0]
    if status not in (0, 1):
        raise ValueError(f'Unknown IR status {status} in slot {slot}')
    return {'slot': slot, 'status': status,
            'name': raw[4:].split(b'\0', 1)[0].decode('utf-8', errors='replace'),
            'raw_hex': raw.hex()}


def _backup_hash(metadata, main, graph):
    # The legacy sha256 deliberately covers only audio and graph (for matching).
    header = bytes([metadata['slot']]) + bytes.fromhex(metadata['raw_hex'])
    return hashlib.sha256(header + main + graph).hexdigest()


def decode_ir_backup(record: dict) -> tuple[bytes, bytes, dict]:
    """Validate metadata against the raw wire bytes, including legacy v1 backups."""
    if record.get('format') != _RAW_FORMAT:
        raise ValueError('Expected MG-30 raw IR backup')
    main, graph = decode_ir_payload(record)
    saved = record.get('metadata')
    if not isinstance(saved, dict):
        raise ValueError('Missing IR backup metadata')
    validate_slot(saved.get('slot'))
    metadata = _metadata(saved['slot'], _hex_bytes(saved.get('raw_hex'), 36, 'IR metadata'))
    if (type(saved.get('status')) is not int or saved['status'] != metadata['status']
            or saved.get('name') != metadata['name']):
        raise ValueError('IR backup metadata disagrees with raw bytes')
    if 'backup_sha256' in record and _backup_hash(metadata, main, graph) != record['backup_sha256']:
        raise ValueError('IR backup checksum mismatch')
    return main, graph, metadata


def load_ir_backup(path) -> tuple[bytes, bytes, dict]:
    return decode_ir_backup(read_ir_json(path))


def _save_backup(record, path):
    path = Path(path).expanduser().absolute()
    write_json(path, record)
    return str(path)


def _compare(actual, main, graph, metadata=None):
    """Prepared files contain no slot name, so verify occupancy in that case."""
    checks = {
        'audio': actual['main_hex'] == main.hex(),
        'graph': actual['auxiliary_hex'] == graph.hex(),
        'metadata': (actual['metadata']['status'] == 1 if metadata is None
                     else actual['metadata']['raw_hex'] == metadata.hex()),
    }
    mismatches = [key for key, passed in checks.items() if not passed]
    return {'slot': actual['metadata']['slot'], 'verified': not mismatches,
            'checks': checks, 'mismatches': mismatches,
            'metadata_check': 'occupied' if metadata is None else 'exact',
            'expected_sha256': hashlib.sha256(main + graph).hexdigest(),
            'actual_sha256': actual['sha256']}


class IRReader:
    def __init__(self, transport):
        self.transport = transport

    def metadata(self, slot):
        validate_slot(slot)
        prefix = HEADER + [9, 2, slot]
        data = self.transport.query(HEADER + [9, 0, slot] + [0]*7,
                                    lambda d: d[:6] == prefix)
        if data[:6] != prefix:
            raise ValueError('Unexpected IR metadata reply')
        return _metadata(slot, unpack_pairs(data[6:]))

    def read_block(self, slot, offset, command=0x10):
        validate_slot(slot)
        if command not in (0x10, 0x11):
            raise ValueError('Unknown IR block command')
        step, count = {0x10: (32, 2048), 0x11: (64, 600)}[command]
        if type(offset) is not int or offset < 0 or offset >= count or offset % step:
            raise ValueError('Invalid IR block offset')
        address = pack_pairs(struct.pack('<HH', slot, offset))
        prefix = HEADER + [command, 2] + address
        data = self.transport.query(HEADER + [command, 0] + address + [0, 0],
                                    lambda d: d[:11] == prefix)
        if data[:11] != prefix:
            raise ValueError('Unexpected IR block address')
        raw = unpack_pairs(data[5:])
        if len(raw) != 132:
            raise ValueError(f'IR block expected 132 bytes, received {len(raw)}')
        return raw[4:]

    def backup(self, slot):
        metadata = self.metadata(slot)
        main = b''.join(self.read_block(slot, n) for n in range(0, 2048, 32))
        auxiliary = b''.join(self.read_block(slot, n, 0x11) for n in range(0, 600, 64))[:1200]
        return {'format': _RAW_FORMAT, 'metadata': metadata,
                'main_hex': main.hex(), 'auxiliary_hex': auxiliary.hex(),
                'sha256': hashlib.sha256(main + auxiliary).hexdigest(),
                'backup_sha256': _backup_hash(metadata, main, auxiliary)}

    def backup_to_file(self, slot, backup_path):
        record = self.backup(slot)
        return {'backup': _save_backup(record, backup_path),
                'sha256': record['sha256'], 'metadata': record['metadata']}

    def verify(self, slot, source_path):
        """Read-only comparison against an exact backup or an occupied prepared IR."""
        validate_slot(slot)
        record = read_ir_json(source_path)
        if record.get('format') == _RAW_FORMAT:
            main, graph, metadata = decode_ir_backup(record)
            expected = bytes.fromhex(metadata['raw_hex'])
        else:
            from .ir_conversion import decode_prepared
            main, graph = decode_prepared(record)
            expected = None
        return _compare(self.backup(slot), main, graph, expected)

    def qualify_delta(self, slot, backup_path, *, replace=False):
        """Upload a synthetic half-amplitude impulse for explicit qualification."""
        main = bytes(8192-4) + struct.pack('<f', 0.5)
        auxiliary = struct.pack('<H', 152) * 600
        return self.upload(slot, main, auxiliary, 'GEN2-DELTA', backup_path, replace=replace)

    def upload(self, slot, main, auxiliary, name, backup_path, *, replace=False):
        """Upload to an explicit destination. Only replace occupied slots on request."""
        if (not isinstance(name, str) or not name.strip() or len(name) > 31
                or not name.isascii() or not name.isprintable()):
            raise ValueError('IR name must be 1..31 printable ASCII characters')
        metadata = struct.pack('<I', 1) + name.encode('ascii').ljust(32, b'\0')
        return self._transfer(slot, main, auxiliary, metadata, backup_path, replace)

    def restore(self, slot, source_path, backup_path, *, replace=False):
        """Replay a validated occupied backup including all original metadata bytes."""
        validate_slot(slot)
        return self.restore_record(slot, read_ir_json(source_path), backup_path, replace=replace)

    def restore_record(self, slot, record, backup_path, *, replace=False):
        """Restore a standalone or embedded raw record without an intermediate file."""
        validate_slot(slot)
        main, graph, metadata = decode_ir_backup(record)
        if metadata['status'] != 1:
            raise ValueError('Clearing a slot from an empty IR backup remains unqualified')
        return self._transfer(slot, main, graph, bytes.fromhex(metadata['raw_hex']), backup_path, replace)

    def _transfer(self, slot, main, graph, metadata, backup_path, replace):
        permit_ir(slot)
        if type(replace) is not bool:
            raise ValueError('replace must be a boolean')
        if not (isinstance(main, bytes) and len(main) == 8192
                and isinstance(graph, bytes) and len(graph) == 1200):
            raise ValueError('IR requires 2048 float32 samples and 600 uint16 graph values')
        values = struct.unpack('<2048f', main)
        if not all(math.isfinite(v) and abs(v) <= 16 for v in values) or not any(values):
            raise ValueError('IR must contain finite, non-silent samples with magnitude <=16')

        original = self.backup(slot)
        occupied = original['metadata']['status'] == 1
        if _compare(original, main, graph, metadata)['verified']:
            return {'slot': slot, 'verified': True, 'unchanged': True,
                    'sha256': original['sha256'], 'original_backup': None}
        if occupied and not replace:
            raise RuntimeError(f'IR slot {slot} is occupied. Replacement requires --replace or replace=true')
        path = _save_backup(original, backup_path)
        try:
            if self.metadata(slot) != original['metadata']:
                raise RuntimeError('Slot changed during backup')
        except Exception as exc:
            raise RuntimeError(f'IR slot {slot} could not be reconfirmed. '
                               f'No writes sent. Backup: {path}') from exc

        # Never blindly retry, resume, or auto-restore after an uncertain write.
        # Report the exact stage and saved path even if the caller auto-named it.
        try:
            for offset in range(0, 2048, 32):
                stage = f'audio sample {offset}'
                self._write_block(slot, offset, main[offset*4:offset*4+128], 0x10)
            stage = 'metadata'
            self._write(HEADER + [9, 1, slot] + pack_pairs(metadata))
            for offset in range(0, 600, 64):
                stage = f'graph point {offset}'
                block = graph[offset*2:offset*2+128].ljust(128, b'\0')
                self._write_block(slot, offset, block, 0x11)
            stage = 'readback'
            actual = self.backup(slot)
            result = _compare(actual, main, graph, metadata)
            if not result['verified']:
                raise RuntimeError('IR readback mismatch: ' + ', '.join(result['mismatches']))
        except Exception as exc:
            detail = 'response timed out' if isinstance(exc, TimeoutError) else str(exc)
            recovery = ('Verify or restore the original backup before retrying.' if occupied
                        else 'Original slot was empty. Clearing it is unqualified.')
            raise RuntimeError(f'IR slot {slot} uncertain at {stage}: {detail}. '
                               f'Original backup: {path}. {recovery}') from exc
        return {'slot': slot, 'verified': True, 'unchanged': False, 'sha256': actual['sha256'],
                'original_backup': path, 'persistence': 'power cycle not yet tested'}

    def _write(self, data):
        # The synthetic ACK fixture has a 13-byte envelope. The individual
        # body fields are unqualified, so success requires exact readback.
        prefix = HEADER + [data[3], 3]
        reply = self.transport.query(data, lambda d: d[:5] == prefix, retries=0)
        if (len(reply) != 13 or reply[:5] != prefix
                or any(type(b) is not int or not 0 <= b < 128 for b in reply)):
            raise RuntimeError('Malformed IR write acknowledgement')

    def _write_block(self, slot, offset, raw, command):
        if len(raw) != 128:
            raise ValueError('IR write block requires 128 bytes')
        self._write(HEADER + [command, 1] + pack_pairs(struct.pack('<HH', slot, offset) + raw))
