import json
import os
from pathlib import Path
import struct
import zlib

import pytest

from nux_mg30_mcp.nam_conversion import convert_nam, validate_a2lite_namb

FIXTURES = Path(__file__).parent/'fixtures'


def fixture():
    # Produced independently by upstream nam2namb from our synthetic JSON.
    return bytearray((FIXTURES/'synthetic-a2-lite.namb').read_bytes())


def repair_crc(raw):
    struct.pack_into('<I', raw, 24, zlib.crc32(raw[:24]+raw[28:]))
    return raw


def test_independent_converter_fixture():
    raw = fixture()
    report = validate_a2lite_namb(raw)
    assert report['weight_count'] == 1871 and report['crc_verified']
    assert not report['upload_enabled']
    model = json.loads((FIXTURES/'synthetic-a2-lite.nam').read_text())
    assert raw[report['weights_offset']:] == struct.pack('<1871f', *model['weights'])


@pytest.mark.parametrize('position,value', [(0, 0), (12, 0), (80, 2), (84, 2),
                                         (88+6, 8), (88+18, 0), (88+28, 1)])
def test_rejects_bad_headers_and_shapes(position, value):
    raw = fixture()
    raw[position] = value
    with pytest.raises(ValueError):
        validate_a2lite_namb(repair_crc(raw))


def test_rejects_corruption_and_nonfinite_weights():
    raw = fixture()
    raw[-1] ^= 1
    with pytest.raises(ValueError, match='CRC'):
        validate_a2lite_namb(raw)
    struct.pack_into('<f', raw, len(raw)-4, float('nan'))
    with pytest.raises(ValueError, match='Non-finite'):
        validate_a2lite_namb(repair_crc(raw))
    with pytest.raises(ValueError):
        validate_a2lite_namb(raw[:-1])


def test_conversion_requires_tool_and_preserves_existing_output(tmp_path, monkeypatch):
    source = FIXTURES/'synthetic-a2-lite.nam'
    output = tmp_path/'output.namb'
    monkeypatch.setenv('MG30_NAM2NAMB', '/missing/nam2namb')
    with pytest.raises(RuntimeError, match='Install upstream'):
        convert_nam(source, output)
    assert not output.exists()
    output.write_bytes(b'preserve')
    with pytest.raises(FileExistsError):
        convert_nam(source, output)
    assert output.read_bytes() == b'preserve'


@pytest.mark.skipif(not os.environ.get('MG30_NAM2NAMB'), reason='optional upstream converter integration')
def test_real_upstream_converter(tmp_path):
    output = tmp_path/'output.namb'
    result = convert_nam(FIXTURES/'synthetic-a2-lite.nam', output)
    assert result['crc_verified'] and not result['upload_enabled']
    assert output.read_bytes() == fixture()
