import struct
import pytest
from nux_mg30_mcp.nam import pack_bits, unpack_bits, inspect_namb, slot_info
from nux_mg30_mcp.nam import LITE_KERNELS, LITE_DILATIONS, inspect_model_constraints


def test_synthetic_model_constraints_do_not_enable_upload():
    layer = {'kernel_sizes': LITE_KERNELS, 'dilations': LITE_DILATIONS,
             'channels': 1, 'bottleneck': 1,
             'head': {'kernel_size': 16, 'out_channels': 1, 'bias': True},
             'layer1x1': {'active': True}, 'head1x1': {'active': False},
             'activation': {'type': 'LeakyReLU', 'negative_slope': 0.01}}
    model = {'architecture': 'WaveNet', 'config': {'layers': [layer]}, 'weights': [0.0]*267}
    result = inspect_model_constraints(model)
    assert result['known_constraints_pass'] and not result['upload_enabled']
    layer['dilations'] = [1, 2, 4]
    assert not inspect_model_constraints(model)['known_constraints_pass']


def test_distinct_asset_bit_packing():
    for size in (1, 7, 8, 140, 148, 256):
        raw = bytes(i % 256 for i in range(size))
        assert unpack_bits(pack_bits(raw), size) == raw
    assert pack_bits(b'\xff\xff') == [127, 127, 3]
    with pytest.raises(ValueError):
        unpack_bits([127, 127, 4], 2)


def test_synthetic_header_is_not_a_compatibility_claim():
    raw = bytearray(32+4*267)
    struct.pack_into('<H', raw, 4, 1)
    struct.pack_into('<II', raw, 12, 32, 267)
    result = inspect_namb(raw)
    assert result['channels_inferred'] == 1
    assert result['device_compatibility'] == 'unqualified'
    assert not result['upload_enabled']
    with pytest.raises(ValueError, match='bounds'):
        inspect_namb(raw[:-1])


def test_nam_metadata_address_and_length():
    class Transport:
        def query(self, data, predicate):
            assert len(data) == 175 and data[:5] == [67, 88, 112, 88, 0]
            raw = bytearray(unpack_bits(data[5:], 148)[:140])
            struct.pack_into('<I', raw, 8, 128)
            raw[12:23] = b'USER AMP 10'
            reply = [67, 88, 112, 88, 2] + pack_bits(raw)
            assert predicate(reply)
            return reply
    assert slot_info(Transport(), 9)['name'] == 'USER AMP 10'
    with pytest.raises(ValueError):
        slot_info(Transport(), 10)
