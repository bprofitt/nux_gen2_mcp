"""GEN2 IR reads and explicitly guarded writes recovered from QuickTone 2.6.7.16."""
import hashlib
import os
import struct

HEADER = [0x43, 0x58, 0x70]


def pack_pairs(raw: bytes) -> list[int]:
    if len(raw) % 2:
        raise ValueError('Pair encoding requires an even byte count')
    result = []
    for pos in range(0, len(raw), 2):
        value = int.from_bytes(raw[pos:pos+2], 'big')
        result.extend((value >> 14, (value >> 7) & 127, value & 127))
    return result


def unpack_pairs(data) -> bytes:
    if len(data) % 3 or any(not isinstance(b, int) or not 0 <= b < 128 for b in data):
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


class IRReader:
    def __init__(self, transport):
        self.transport = transport

    def metadata(self, slot):
        validate_slot(slot)
        prefix = HEADER + [9, 2, slot]
        data = self.transport.query(HEADER + [9, 0, slot] + [0]*7,
                                    lambda d: d[:6] == prefix)
        raw = unpack_pairs(data[6:])
        if len(raw) != 36:
            raise ValueError(f'IR metadata expected 36 bytes, received {len(raw)}')
        return {'slot': slot, 'status': struct.unpack_from('<I', raw)[0],
                'name': raw[4:].split(b'\0', 1)[0].decode('utf-8', errors='replace'),
                'raw_hex': raw.hex()}

    def read_block(self, slot, offset, command=0x10):
        validate_slot(slot)
        step, count = {0x10: (32, 2048), 0x11: (64, 600)}[command]
        if type(offset) is not int or offset < 0 or offset >= count or offset % step:
            raise ValueError('Invalid IR block offset')
        address = pack_pairs(struct.pack('<HH', slot, offset))
        prefix = HEADER + [command, 2] + address
        data = self.transport.query(HEADER + [command, 0] + address + [0, 0],
                                    lambda d: d[:11] == prefix)
        raw = unpack_pairs(data[5:])
        if len(raw) != 132:
            raise ValueError(f'IR block expected 132 bytes, received {len(raw)}')
        return raw[4:]

    def backup(self, slot):
        metadata = self.metadata(slot)
        main = b''.join(self.read_block(slot, n) for n in range(0, 2048, 32))
        auxiliary = b''.join(self.read_block(slot, n, 0x11) for n in range(0, 600, 64))[:1200]
        return {'format': 'mg30-gen2-ir-raw-v1', 'metadata': metadata,
                'main_hex': main.hex(), 'auxiliary_hex': auxiliary.hex(),
                'sha256': hashlib.sha256(main + auxiliary).hexdigest(),
                'upload_enabled': False}

    def qualify_delta(self, slot, backup_path):
        """Explicit scratch-only flat IR experiment; not a general asset uploader.

        QuickTone import order: main 0x10, metadata 0x09, graph 0x11.
        The synthetic unit impulse has a flat spectrum; its display is flat too.
        """
        # Half-amplitude distinguishes the transfer from the factory empty-slot
        # unit impulse and gives a conservative -6 dB acoustic test signal.
        main = bytes(8192-4) + struct.pack('<f', 0.5)
        auxiliary = struct.pack('<H', 152) * 600
        return self.upload(slot, main, auxiliary, 'GEN2-DELTA', backup_path)

    def upload(self, slot, main, auxiliary, name, backup_path):
        """Upload validated native data only to an explicitly authorized scratch slot."""
        import json
        import math
        from pathlib import Path
        validate_slot(slot)
        if os.environ.get('MG30_SCRATCH_IR') != str(slot):
            raise RuntimeError('IR writes require explicit MG30_SCRATCH_IR approval')
        if len(main) != 8192 or len(auxiliary) != 1200:
            raise ValueError('IR requires 2048 float32 samples and 600 uint16 graph values')
        values = struct.unpack('<2048f', main)
        if not all(math.isfinite(v) and abs(v) <= 16 for v in values) or not any(values):
            raise ValueError('IR must contain finite, non-silent samples with magnitude <=16')
        if not name or len(name.encode('ascii')) > 31 or any(ord(c) < 32 for c in name):
            raise ValueError('IR name must be 1..31 printable ASCII characters')
        metadata = struct.pack('<I', 1) + name.encode('ascii').ljust(32, b'\0')
        original = self.backup(slot)
        with Path(backup_path).open('x') as stream:
            json.dump(original, stream, indent=2)
        for offset in range(0, 2048, 32):
            self._write_block(slot, offset, main[offset*4:offset*4+128], 0x10)
        self.transport.query(HEADER + [9, 1, slot] + pack_pairs(metadata),
                             lambda d: d[:5] == HEADER + [9, 3], retries=0)
        for offset in range(0, 600, 64):
            self._write_block(slot, offset, auxiliary[offset*2:offset*2+128].ljust(128, b'\0'), 0x11)
        actual = self.backup(slot)
        if (actual['main_hex'] != main.hex() or actual['auxiliary_hex'] != auxiliary.hex()
                or actual['metadata']['raw_hex'] != metadata.hex()):
            raise RuntimeError('IR readback mismatch; original backup retained for recovery')
        return {'slot': slot, 'verified': True, 'sha256': actual['sha256'],
                'original_backup': str(backup_path), 'persistence': 'power cycle not yet tested'}

    def _write_block(self, slot, offset, raw, command):
        if len(raw) != 128:
            raise ValueError('IR write block requires 128 bytes')
        self.transport.query(HEADER + [command, 1] + pack_pairs(struct.pack('<HH', slot, offset) + raw),
                             lambda d: d[:5] == HEADER + [command, 3], retries=0)
