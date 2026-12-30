"""Synthetic impulses and analytic filter responses, no USB device or user IRs."""
import hashlib
import json
import struct
from xml.etree import ElementTree

import numpy as np
import pytest
import soundfile as sf

from nux_mg30_mcp.ir_conversion import load_prepared, prepare_ir
from nux_mg30_mcp.ir_response import analyze_ir


def test_source_and_prepared_response_follow_actual_gain(tmp_path):
    source, prepared = tmp_path / 'delta.wav', tmp_path / 'delta.json'
    sf.write(source, [0.5], 48000, subtype='FLOAT')
    original = source.read_bytes()
    prepare_ir(source, prepared)
    before = prepared.read_bytes()
    raw = analyze_ir(source)
    normalized = analyze_ir(prepared)
    assert raw['source_format'] == 'wav' and raw['normalization'] == 'none'
    assert raw['magnitude_db'] == pytest.approx([-6.0206] * 120)
    assert normalized['source_format'] == 'prepared'
    assert normalized['magnitude_db'] == [0] * 120
    assert load_prepared(prepared)[1] == struct.pack('<H', 152) * 600
    assert before == prepared.read_bytes() and source.read_bytes() == original
    assert len(list(tmp_path.iterdir())) == 2


def test_two_tap_lowpass_and_exclusive_svg(tmp_path):
    source = tmp_path / 'cab.wav'
    sf.write(source, [0.5, 0.5], 48000, subtype='FLOAT')
    svg = tmp_path / 'response.svg'
    result = analyze_ir(source, svg, points=41)
    hz = np.geomspace(20, 20000, 41)
    assert result['frequencies_hz'] == pytest.approx(hz)
    expected = 20 * np.log10(np.cos(np.pi * hz / 48000))
    assert result['magnitude_db'] == pytest.approx(expected, abs=1e-6)
    assert result['sampled_peak']['hz'] == 20
    assert result['output_svg'] == str(svg)
    trace = ElementTree.parse(svg).find('.//{http://www.w3.org/2000/svg}polyline')
    assert len(trace.attrib['points'].split()) == 2048
    before = svg.read_bytes()
    with pytest.raises(FileExistsError):
        analyze_ir(source, svg)
    assert svg.read_bytes() == before
    with pytest.raises(ValueError, match='SVG'):
        analyze_ir(source, tmp_path / 'response.txt')


def test_response_handles_spectral_null_and_resampling(tmp_path):
    source, prepared = tmp_path / 'test.wav', tmp_path / 'prepared.json'
    sf.write(source, [0.5] + [0] * 11 + [0.5], 48000)
    result = analyze_ir(source, points=10)
    assert result['frequencies_hz'][6] == 2000
    assert result['magnitude_db'][6] == result['floor_db'] == -180
    json.dumps(result, allow_nan=False)
    sf.write(source, [[0.25, 0.5]] + [[0, 0]] * 50, 44100)
    prepare_ir(source, prepared, normalization='none')
    assert analyze_ir(source)['magnitude_db'] == analyze_ir(prepared)['magnitude_db']


def test_legacy_backup_uses_audio_not_auxiliary_graph(tmp_path):
    path = tmp_path / 'backup.json'
    main = bytes(8188) + struct.pack('<f', 0.5)
    auxiliary = bytes(1200)
    saved = {
        'format': 'mg30-gen2-ir-raw-v1',
        'main_hex': main.hex(), 'auxiliary_hex': auxiliary.hex(),
        'sha256': hashlib.sha256(main + auxiliary).hexdigest(),
        'metadata': {'slot': 0, 'status': 1, 'name': 'IR',
                     'raw_hex': struct.pack('<I32s', 1, b'IR').hex()},
        'upload_enabled': False,
    }
    path.write_text(json.dumps(saved))
    result = analyze_ir(path, points=8)
    assert result['source_format'] == 'backup'
    assert result['magnitude_db'] == pytest.approx([-6.0206] * 8)
    saved['metadata'].update(status=0, raw_hex=struct.pack('<I32s', 0, b'IR').hex())
    path.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match='empty'):
        analyze_ir(path)
    saved['sha256'] = '0' * 64
    path.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match='checksum'):
        analyze_ir(path)


@pytest.mark.parametrize('points', [True, 7, 42.5, 2049])
def test_points_checked_before_file_access(points):
    with pytest.raises(ValueError, match='points'):
        analyze_ir('missing.wav', points=points)


def test_rejects_malformed_prepared_files_even_with_valid_payload_hash(tmp_path):
    source, prepared = tmp_path / 'delta.wav', tmp_path / 'delta.json'
    sf.write(source, [0.5], 48000)
    prepare_ir(source, prepared)
    valid = json.loads(prepared.read_text())
    for name, value in (
        ('sample_rate', 44100), ('samples', 4096), ('encoding', 'float'),
        ('source', {}), ('source_sha256', 'bad'), ('normalization', 'unknown'),
        ('gain', float('nan')), ('gain', True), ('graph', 'unqualified'),
    ):
        prepared.write_text(json.dumps({**valid, name: value}))
        with pytest.raises(ValueError):
            load_prepared(prepared)
    auxiliary = bytes.fromhex(valid['auxiliary_hex'])
    for main in (bytes(8191), bytes(8192), *(struct.pack('<f', v) + bytes(8188)
                                             for v in (float('nan'), float('inf'), -17))):
        prepared.write_text(json.dumps({
            **valid, 'main_hex': main.hex(), 'sha256': hashlib.sha256(main + auxiliary).hexdigest(),
        }))
        with pytest.raises(ValueError):
            load_prepared(prepared)
