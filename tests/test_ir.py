import struct

import pytest

from nux_mg30_mcp.ir import HEADER, IRReader, pack_pairs, unpack_pairs


def test_pair_codec_all_16bit_values():
    raw = b''.join(n.to_bytes(2, 'big') for n in range(65536))
    assert unpack_pairs(pack_pairs(raw)) == raw
    assert pack_pairs(bytes.fromhex('7f000020')) == [1, 126, 0, 0, 0, 32]


@pytest.mark.parametrize('bad', [[4, 0, 0], [0, 128, 0], [0, 0], [-1, 0, 0]])
def test_invalid_encoding(bad):
    with pytest.raises(ValueError):
        unpack_pairs(bad)


class SyntheticTransport:
    def __init__(self):
        self.requests = []

    def query(self, data, predicate, **kwargs):
        self.requests.append(data)
        command = data[3]
        assert data[4] == 0  # Reader must never issue writes
        if command == 9:
            reply = HEADER + [9, 2, data[5]] + pack_pairs(struct.pack('<I', 0) + b'--------'.ljust(32, b'\0'))
        else:
            slot, offset = struct.unpack('<HH', unpack_pairs(data[5:11]))
            body = bytes([offset // (32 if command == 16 else 64)]) * 128
            reply = HEADER + [command, 2] + pack_pairs(struct.pack('<HH', slot, offset) + body)
        assert predicate(reply)
        assert not predicate(HEADER + [99] + reply[4:])
        return reply


def test_full_backup_addresses_and_final_short_auxiliary_block():
    transport = SyntheticTransport()
    result = IRReader(transport).backup(127)
    assert len(transport.requests) == 75
    assert result['metadata']['status'] == 0
    assert len(bytes.fromhex(result['main_hex'])) == 8192
    aux = bytes.fromhex(result['auxiliary_hex'])
    assert len(aux) == 1200 and aux[-48:] == bytes([9])*48
    assert all(len(r) == 13 for r in transport.requests)


def test_write_guard_precedes_even_backup(monkeypatch, tmp_path):
    monkeypatch.setenv('MG30_WRITE_MODE', 'scratch')
    monkeypatch.setenv('MG30_SCRATCH_SLOTS', '32C')
    transport = SyntheticTransport()
    with pytest.raises(RuntimeError, match='outside'):
        IRReader(transport).qualify_delta(127, tmp_path/'backup.json')
    assert transport.requests == []


def test_upload_requires_readback_not_only_ack(monkeypatch, tmp_path):
    class AckWithoutStorage(SyntheticTransport):
        def query(self, data, predicate, **kwargs):
            if data[4] == 1:
                reply = HEADER + [data[3], 3, 1] + [0]*7
                assert predicate(reply)
                return reply
            return super().query(data, predicate, **kwargs)
    monkeypatch.setenv('MG30_SCRATCH_IR', '127')
    backup = tmp_path/'original.json'
    with pytest.raises(RuntimeError, match='readback mismatch'):
        IRReader(AckWithoutStorage()).qualify_delta(127, backup)
    assert backup.exists()
