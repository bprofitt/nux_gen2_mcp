"""Simulate every read in an experimental GEN2 NAM snapshot. No MIDI required."""
import hashlib
import json
import struct
import threading
import zlib
from pathlib import Path

import pytest

from nux_mg30_mcp.nam import pack_bits, unpack_bits
from nux_mg30_mcp.nam_readback import backup_nam, inspect_nam_backup, verify_nam

FIXTURES = Path(__file__).parent / 'fixtures'
SLOT = 9
METADATA = struct.pack('<4BII32s', 0, SLOT, 4, 0, 0, 128, 'Café'.encode()) + bytes(95) + b'X'
PAYLOAD = bytes(range(256)) * 32
OFFSETS = [None, *range(0, 8192, 136), None]
DATA = [0x43, 0x58, 0x70, 0x58, 2]


class Pedal:
    """One transaction, including metadata before and after the 61 blocks."""

    def __init__(self, payload=PAYLOAD, full_tail=False, metadata=METADATA, item_type=3):
        self.payload = payload
        self.full_tail = full_tail
        self.metadata = metadata
        self.item_type = item_type
        self.lock = threading.Lock()
        self.transport = self
        self.reads = 0
        self.ready = False
        self.previous = None

    def ensure_gen2(self):
        assert self.lock.locked() and not self.ready
        self.ready = True

    def query(self, data, predicate):
        assert self.ready and self.lock.locked()
        assert data[:5] == [0x43, 0x58, 0x70, 0x58, 0]
        offset = OFFSETS[self.reads]
        self.reads += 1
        if offset is None:
            request = bytes([0, SLOT, 4]) + bytes(145)
            raw = self.metadata
        else:
            request = struct.pack('<4BII', 0, SLOT, 0, 0, offset, 8192) + bytes(136)
            body = self.payload[offset:offset+136]
            if self.full_tail:
                body = body.ljust(136, b'\0')
            raw = struct.pack('<4BII', 0, SLOT, 0, self.item_type, offset, 8192) + body
        assert unpack_bits(data[5:], 148) == request
        if self.previous is not None:
            assert not predicate(self.previous), 'A stale packet matched the next request'
        reply = DATA + pack_bits(raw)
        assert predicate(reply)
        self.previous = reply
        return reply


@pytest.mark.parametrize('full_tail', [False, True])
def test_exact_capture_and_private_backup(tmp_path, monkeypatch, full_tail):
    monkeypatch.setenv('MG30_DATA_DIR', str(tmp_path))
    pedal = Pedal(full_tail=full_tail)
    summary = backup_nam(pedal, SLOT)
    assert pedal.reads == 63 and not pedal.lock.locked()
    path = Path(summary.pop('backup'))
    assert path.parent == tmp_path / 'backups' and path.stat().st_mode & 0o077 == 0
    assert summary == inspect_nam_backup(path)
    assert summary['name'] == 'Café' and summary['slot'] == SLOT
    assert summary['bytes'] == 8192 and not summary['all_zero'] and not summary['upload_enabled']
    assert summary['payload_sha256'] == hashlib.sha256(PAYLOAD).hexdigest()
    assert summary['sha256'] == hashlib.sha256(METADATA + b'\x03' + PAYLOAD).hexdigest()
    assert 'payload_hex' not in summary and 'metadata_hex' not in summary
    saved = json.loads(path.read_text())
    assert bytes.fromhex(saved['payload_hex']) == PAYLOAD
    assert bytes.fromhex(saved['metadata_hex']) == METADATA
    assert saved['item_type'] == 3


@pytest.mark.parametrize('problem', [
    'kind', 'address', 'sub', 'offset', 'size', 'command', 'op', 'short', 'long',
    'non-midi', 'packed-padding', 'packet-padding', 'timeout', 'item-type',
    'metadata-address', 'metadata-length', 'metadata-truncated', 'metadata-changed',
])
def test_bad_or_missing_reply_cannot_produce_a_backup(tmp_path, problem):
    pedal = Pedal(full_tail=True)
    query = pedal.query
    target = tmp_path / 'failed.json'

    def fail_one(data, predicate):
        reply = query(data, predicate)
        index = 63 if problem.startswith('metadata-') else 62
        if pedal.reads != index:
            return reply
        if problem == 'timeout':
            raise TimeoutError('No matching response')
        raw = bytearray(unpack_bits(reply[5:], 140 if index == 63 else 148))
        positions = {'kind': 0, 'address': 1, 'sub': 2, 'offset': 4, 'size': 8,
                     'item-type': 3, 'packet-padding': -1, 'metadata-address': 1,
                     'metadata-length': 8, 'metadata-changed': -1}
        if problem in positions:
            raw[positions[problem]] ^= 1
            reply = DATA + pack_bits(raw)
        elif problem in ('short', 'metadata-truncated'):
            reply.pop()
        elif problem == 'long':
            reply.append(0)
        elif problem in ('command', 'op'):
            reply[3 if problem == 'command' else 4] ^= 1
        else:
            reply[-1] |= 128 if problem == 'non-midi' else 64
        if problem in ('kind', 'address', 'sub', 'offset', 'size', 'command', 'op',
                       'short', 'long', 'non-midi', 'packed-padding', 'metadata-address'):
            assert not predicate(reply)
        # Even a transport that returns a rejected reply must fail closed.
        return reply

    pedal.query = fail_one
    with pytest.raises((ValueError, RuntimeError, TimeoutError)):
        backup_nam(pedal, SLOT, target)
    assert not target.exists() and not pedal.lock.locked()


def test_exclusive_destination_before_and_after_the_read(tmp_path):
    for extension in ('.nam', '.NAMB'):
        with pytest.raises(ValueError):
            backup_nam(None, SLOT, tmp_path / ('archive' + extension))
    path = tmp_path / 'archive.json'
    path.write_text('keep')
    with pytest.raises(FileExistsError):
        backup_nam(None, SLOT, path)
    assert path.read_text() == 'keep'
    path.unlink()
    path.symlink_to(tmp_path / 'missing')
    with pytest.raises(FileExistsError):
        backup_nam(None, SLOT, path)
    assert not path.exists()
    path.unlink()
    pedal = Pedal()
    query = pedal.query

    def concurrent_create(data, predicate):
        if not pedal.reads:
            path.write_text('concurrent writer')
        return query(data, predicate)

    pedal.query = concurrent_create
    with pytest.raises(FileExistsError):
        backup_nam(pedal, SLOT, path)
    assert path.read_text() == 'concurrent writer'


@pytest.fixture
def models(tmp_path):
    # Nonzero values, signed zero, non-exact float32 and a nonzero final byte.
    model = json.loads((FIXTURES / 'synthetic-a2-lite.nam').read_text())
    model['weights'][0:3] = [-0.0, -0.375, 0.1]
    model['weights'][-1] = 1.25
    weights = struct.pack('<1871f', *model['weights'])
    binary = bytearray((FIXTURES / 'synthetic-a2-lite.namb').read_bytes())
    binary[-len(weights):] = weights
    struct.pack_into('<I', binary, 24, zlib.crc32(binary[:24] + binary[28:]))
    plain, namb, children = tmp_path / 'amp.nam', tmp_path / 'amp.namb', tmp_path / 'bundle.NAM'
    plain.write_text(json.dumps(model))
    namb.write_bytes(binary)
    children.write_text(json.dumps({'architecture': 'SlimmableContainer', 'config': {
        'submodels': [{'model': {**model, 'sample_rate': 44100}}, {'model': model}]}}))
    return weights.ljust(8192, b'\0'), plain, namb, children


def test_a2lite_and_archives_compare_offline_or_live_without_claiming_loading(tmp_path, models):
    payload, plain, namb, children = models
    archive = tmp_path / 'saved.json'
    backup_nam(Pedal(payload), SLOT, archive)
    for source, child in [(plain, 0), (namb, 0), (children, 1), (archive, 0)]:
        before = source.read_bytes()
        pedal = Pedal(payload)
        live = verify_nam(pedal, SLOT, source, child)
        assert pedal.reads == 63
        assert live == inspect_nam_backup(archive, source, child)
        assert live['verified'] and live['mismatches'] == []
        assert not live['model_loaded_confirmed'] and not live['upload_enabled']
        assert source.read_bytes() == before


def test_last_weight_and_last_payload_byte_are_independently_compared(tmp_path, models):
    payload, plain, namb, _ = models
    archive, other = tmp_path / 'saved.json', tmp_path / 'other.json'
    backup_nam(Pedal(payload), SLOT, archive)
    changed = bytearray(payload)
    changed[1871*4-1] ^= 1
    assert verify_nam(Pedal(changed), SLOT, plain)['mismatches'] == ['weights']
    changed[1871*4-1] ^= 1
    changed[-1] ^= 1
    assert verify_nam(Pedal(changed), SLOT, namb)['mismatches'] == ['padding']
    assert verify_nam(Pedal(changed), SLOT, archive)['mismatches'] == ['payload']
    backup_nam(Pedal(changed, metadata=METADATA[:-1] + b'Y', item_type=7), SLOT, other)
    result = inspect_nam_backup(other, archive)
    assert not result['verified'] and result['mismatches'] == ['metadata', 'item_type', 'payload']


def test_opaque_metadata_header_bytes_are_preserved_and_compared(tmp_path):
    archive = tmp_path / 'reference.json'
    backup_nam(Pedal(), SLOT, archive)
    for index in range(3, 8):
        changed = bytearray(METADATA)
        changed[index] ^= 0x80
        path = tmp_path / f'metadata_{index}.json'
        backup_nam(Pedal(metadata=bytes(changed)), SLOT, path)
        result = inspect_nam_backup(path, archive)
        assert not result['verified'] and result['mismatches'] == ['metadata']


def test_invalid_sources_and_slots_rejected_before_hardware(tmp_path, models):
    payload, plain, namb, children = models
    for slot in (True, -1, 10, '1', 1.0):
        with pytest.raises(ValueError):
            backup_nam(None, slot, tmp_path / 'failed.json')
        with pytest.raises(ValueError):
            verify_nam(None, slot, tmp_path / 'missing')
    for source, child in ((plain, 1), (children, 0), (children, 2), (plain, -1),
                          (children, True), (plain, 0.0), (namb, 1)):
        with pytest.raises(ValueError):
            verify_nam(None, SLOT, source, child)
    namb.write_bytes(namb.read_bytes()[:-1] + b'\xff')
    with pytest.raises(ValueError, match='CRC'):
        verify_nam(None, SLOT, namb)
    namb.write_bytes(bytes(1024 * 1024 + 1))
    with pytest.raises(ValueError, match='limit'):
        verify_nam(None, SLOT, namb)
    plain.write_text('{"weights": [], "weights": []}')
    with pytest.raises(ValueError, match='Duplicate'):
        verify_nam(None, SLOT, plain)
    archive = tmp_path / 'saved.json'
    backup_nam(Pedal(payload), SLOT, archive)
    for index in (1, -1, False, 0.0, None):
        with pytest.raises(ValueError):
            inspect_nam_backup(archive, submodel=index)
    with pytest.raises(ValueError):
        verify_nam(None, SLOT, archive, 1)


def test_validate_archive_shape_address_and_integrity_before_midi(tmp_path):
    archive = tmp_path / 'saved.json'
    assert backup_nam(Pedal(bytes(8192)), SLOT, archive)['all_zero']
    valid = json.loads(archive.read_text())
    bad_records = [
        {'unexpected': 1}, {'format': 'other'}, {'metadata_hex': '00'},
        {'item_type': True}, {'item_type': -1}, {'item_type': 256},
        {'sha256': None}, {'payload_hex': 'not hex'}, {'payload_hex': '01'*8192},
        {'payload_hex': '00'*8191 + '  '}, {'metadata_hex': None},
    ]
    for pos, value in ((0, 1), (1, 10), (2, 5), (8, 127), (9, 1), (10, 1), (11, 1)):
        # Correct checksum cannot legitimize an invalid slot or metadata header.
        meta = bytearray(METADATA)
        meta[pos] = value
        digest = hashlib.sha256(meta + b'\x03' + bytes(8192)).hexdigest()
        bad_records.append({'metadata_hex': meta.hex(), 'sha256': digest})
    for changes in bad_records:
        archive.write_text(json.dumps({**valid, **changes}))
        with pytest.raises(ValueError):
            verify_nam(None, SLOT, archive)
    archive.write_text('{"sha256": null, ' + json.dumps(valid)[1:])
    with pytest.raises(ValueError, match='Duplicate'):
        inspect_nam_backup(archive)
    archive.write_text('{}' + ' ' * 32768)
    with pytest.raises(ValueError, match='limit'):
        verify_nam(None, SLOT, archive)


def test_malformed_metadata_prefix_rejected_without_writing(tmp_path):
    device = Pedal()
    device.query = lambda *args: DATA[:3] + [0x57, 2] + pack_bits(METADATA)
    output = tmp_path / 'wrong-reply.json'
    with pytest.raises(ValueError, match='metadata reply'):
        backup_nam(device, SLOT, output)
    assert not output.exists()
