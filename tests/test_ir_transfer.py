"""Synthetic GEN2 transfer failures and recovery. No hardware claims."""
import hashlib
import json
import struct

import pytest

from nux_mg30_mcp.ir import (
    HEADER,
    IRReader,
    decode_ir_backup,
    load_ir_backup,
    pack_pairs,
    unpack_pairs,
)

SLOT = 24
MAIN = bytes(8188) + struct.pack('<f', 0.125)
GRAPH = struct.pack('<600H', *range(600))
# Non-ASCII name and nonzero tail to catch a lossy restore via the upload API.
META = struct.pack('<I', 1) + 'Café'.encode().ljust(31, b'\0') + b'X'


class Slot:
    """One memory-backed slot that handles the documented messages only."""

    def __init__(self):
        self.audio = bytearray(MAIN)
        self.graph = bytearray(GRAPH)
        self.meta = META
        self.writes = []
        self.interrupt = None

    def query(self, data, predicate, **kwargs):
        assert data[:3] == HEADER
        command, op = data[3:5]
        if command == 9:
            assert data[5] == SLOT
            if op == 0:
                reply = HEADER + [9, 2, SLOT] + pack_pairs(self.meta)
            else:
                self.meta = unpack_pairs(data[6:])
        else:
            assert command in (0x10, 0x11)
            slot, offset = struct.unpack('<HH', unpack_pairs(data[5:11]))
            assert slot == SLOT
            buf, width = (self.audio, 4) if command == 0x10 else (self.graph, 2)
            start, end = width * offset, min(width * offset + 128, len(buf))
            assert start % 128 == 0 and start < end
            if op == 0:
                body = buf[start:end].ljust(128, b'\xff')  # trailing graph padding is irrelevant
                reply = HEADER + [command, 2] + data[5:11] + pack_pairs(body)
            else:
                raw = unpack_pairs(data[11:])
                assert len(raw) == 128
                buf[start:end] = raw[:end-start]
        if op != 0:
            assert op == 1 and kwargs['retries'] == 0
            self.writes.append(command)
            if self.interrupt == len(self.writes):
                raise TimeoutError('wire payload')
            reply = HEADER + [command, 3, 1] + [0]*7
        assert predicate(reply)
        return reply


@pytest.fixture
def slot(monkeypatch):
    monkeypatch.setenv('MG30_WRITE_MODE', 'normal')
    return Slot()


def test_explicit_replacement_and_lossless_restore(slot, tmp_path):
    reader = IRReader(slot)
    original, edited = tmp_path / 'old.json', tmp_path / 'new.json'
    with pytest.raises(RuntimeError, match='occupied'):
        reader.qualify_delta(SLOT, original)
    assert not original.exists() and not slot.writes
    result = reader.qualify_delta(SLOT, original, replace=True)
    assert result['verified'] and result['original_backup'] == str(original)
    assert original.stat().st_mode & 0o077 == 0
    assert slot.writes == [0x10]*64 + [9] + [0x11]*10
    assert reader.verify(SLOT, original)['mismatches'] == ['audio', 'graph', 'metadata']
    assert load_ir_backup(original)[2]['name'] == 'Café'

    with pytest.raises(RuntimeError, match='occupied'):
        reader.restore(SLOT, original, edited)
    with pytest.raises(FileExistsError):
        reader.restore(SLOT, original, original, replace=True)
    assert len(slot.writes) == 75
    result = reader.restore(SLOT, original, edited, replace=True)
    assert result['verified'] and (slot.audio, slot.graph, slot.meta) == (MAIN, GRAPH, META)
    assert load_ir_backup(edited)[2]['name'] == 'GEN2-DELTA'
    assert reader.verify(SLOT, original)['checks'] == {'audio': True, 'graph': True, 'metadata': True}
    reused = reader.restore(SLOT, original, tmp_path / 'unused.json')
    assert reused['unchanged'] and len(slot.writes) == 150
    assert not (tmp_path / 'unused.json').exists()


@pytest.mark.parametrize('stop,stage', [(2, 'audio sample 32'), (65, 'metadata'), (75, 'graph point 576')])
def test_failure_retains_path_and_allows_explicit_recovery(slot, tmp_path, stop, stage):
    slot.interrupt = stop
    reader = IRReader(slot)
    backup = tmp_path / 'before.json'
    with pytest.raises(RuntimeError, match=stage) as failure:
        reader.qualify_delta(SLOT, backup, replace=True)
    assert str(backup) in str(failure.value) and 'wire payload' not in str(failure.value)
    assert len(slot.writes) == stop
    assert load_ir_backup(backup)[0:2] == (MAIN, GRAPH)
    reader.restore(SLOT, backup, tmp_path / 'partial.json', replace=True)
    assert reader.verify(SLOT, backup)['verified']


def test_empty_slot_has_no_supported_clear_operation(slot, tmp_path):
    slot.meta = bytes(36)
    reader = IRReader(slot)
    original = tmp_path / 'empty.json'
    result = reader.qualify_delta(SLOT, original)
    assert result['verified'] and not result['unchanged']
    with pytest.raises(ValueError, match='empty'):
        reader.restore(SLOT, original, tmp_path / 'new.json', replace=True)
    assert len(slot.writes) == 75


def test_reject_bad_saved_metadata_and_accept_legacy_v1(slot, tmp_path):
    reader = IRReader(slot)
    path = tmp_path / 'saved.json'
    assert reader.backup_to_file(SLOT, path)['backup'] == str(path)
    record = json.loads(path.read_text())
    legacy = dict(record)
    legacy.pop('backup_sha256')
    assert decode_ir_backup(legacy)[:2] == (MAIN, GRAPH)
    for changes in ({'slot': 0}, {'slot': False}, {'status': True}, {'name': 'Different'},
                    {'raw_hex': META[:-1].hex()}, {'raw_hex': (META[:-1] + b'Q').hex()}):
        bad = dict(record, metadata=dict(record['metadata'], **changes))
        with pytest.raises(ValueError):
            decode_ir_backup(bad)
    for bad in ({}, {'main_hex': '00'}, {'auxiliary_hex': None}, {'sha256': 'x'}):
        with pytest.raises(ValueError):
            decode_ir_backup(dict(record, **bad) if bad else bad)
    with pytest.raises(FileExistsError):
        reader.backup_to_file(SLOT, path)
    assert json.loads(path.read_text()) == record
    assert not slot.writes


@pytest.mark.parametrize('contents', [b'[]', b'bad json', b'{}' + b' '*131072, b'\xff'])
def test_malformed_backup_requires_no_midi(tmp_path, contents):
    path = tmp_path / 'invalid.json'
    path.write_bytes(contents)
    with pytest.raises(ValueError):
        IRReader(None).restore(SLOT, path, tmp_path / 'unused.json', replace=True)


def test_refuse_nonfinite_even_with_valid_checksum(slot, tmp_path):
    slot.audio[0:4] = struct.pack('<f', float('nan'))
    reader = IRReader(slot)
    path = tmp_path / 'nan.json'
    reader.backup_to_file(SLOT, path)
    with pytest.raises(ValueError, match='finite'):
        reader.restore(SLOT, path, tmp_path / 'new.json', replace=True)
    assert not slot.writes


@pytest.mark.parametrize('bad', ['status', 'offset', 'short', 'changed', 'ack'])
def test_malformed_replies_stop_before_more_writes(slot, monkeypatch, tmp_path, bad):
    query = slot.query
    metadata_reads = 0

    def corrupt(data, predicate, **kwargs):
        nonlocal metadata_reads
        reply = query(data, predicate, **kwargs)
        if data[3:5] == [9, 0]:
            metadata_reads += 1
            if bad == 'status':
                return reply[:6] + pack_pairs(struct.pack('<I', 7) + bytes(32))
            if bad == 'changed' and metadata_reads == 2:
                return reply[:6] + pack_pairs(bytes(36))
        if data[3:5] == [0x10, 0]:
            if bad == 'offset':
                reply[10] ^= 1
            if bad == 'short':
                return reply[:-3]
        if bad == 'ack' and data[4] == 1:
            return reply[:5]
        return reply

    monkeypatch.setattr(slot, 'query', corrupt)
    with pytest.raises((ValueError, RuntimeError)):
        IRReader(slot).qualify_delta(SLOT, tmp_path / 'saved.json', replace=True)
    assert len(slot.writes) == (1 if bad == 'ack' else 0)


def test_prepared_comparison_checks_occupancy_but_has_no_expected_name(slot, tmp_path):
    import soundfile as sf

    from nux_mg30_mcp.ir_conversion import prepare_ir
    path = tmp_path / 'delta.json'
    source = tmp_path / 'delta.wav'
    sf.write(source, [0.5] + [0]*2047, 48000, subtype='PCM_24')
    prepare_ir(source, path, normalization='none')
    reader = IRReader(slot)
    reader.qualify_delta(SLOT, tmp_path / 'before.json', replace=True)
    result = reader.verify(SLOT, path)
    assert result['verified'] and result['metadata_check'] == 'occupied'
    assert result['actual_sha256'] == hashlib.sha256(slot.audio + slot.graph).hexdigest()
    slot.meta = bytes(36)
    assert reader.verify(SLOT, path)['mismatches'] == ['metadata']
    slot.graph[-1] ^= 1
    assert reader.verify(SLOT, path)['mismatches'] == ['graph', 'metadata']
    assert len(slot.writes) == 75


def test_duplicate_ir_keys_rejected_before_restore(slot, tmp_path):
    record = IRReader(slot).backup(SLOT)
    path = tmp_path / 'duplicate.json'
    path.write_text('{"metadata": null, ' + json.dumps(record)[1:])
    with pytest.raises(ValueError, match='Duplicate'):
        IRReader(slot).restore(SLOT, path, tmp_path / 'new.json', replace=True)
    assert not slot.writes


def test_filesystem_failure_prevents_transfer(slot, tmp_path, monkeypatch):
    def fail(_path, _record):
        raise OSError('disk full')

    monkeypatch.setattr('nux_mg30_mcp.ir.write_json', fail)
    with pytest.raises(OSError, match='disk full'):
        IRReader(slot).qualify_delta(SLOT, tmp_path / 'new.json', replace=True)
    assert not slot.writes
