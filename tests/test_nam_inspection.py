"""Offline NAM selection, validation and independent converter checks."""
import json
import os
import struct
import zlib
from pathlib import Path

import pytest

from nux_mg30_mcp.assets import inspect_asset
from nux_mg30_mcp.nam import inspect_model_constraints
from nux_mg30_mcp.nam_conversion import convert_nam, validate_a2lite_namb

FIXTURES = Path(__file__).parent / 'fixtures'


def model():
    return json.loads((FIXTURES / 'synthetic-a2-lite.nam').read_bytes())


def make_container(path):
    bad_rate = model()
    bad_rate['sample_rate'] = 44100
    container = {'architecture': 'SlimmableContainer', 'config': {'submodels': [
        {'max_value': 0.5, 'model': bad_rate},
        {'max_value': 1.0, 'model': model()},
    ]}}
    path.write_text(json.dumps(container))


def test_inspection_lists_candidates_without_returning_embedded_models(tmp_path):
    source = tmp_path / 'container.nam'
    make_container(source)
    raw = source.read_bytes()
    info = inspect_asset(source)
    assert source.read_bytes() == raw
    assert info['submodel_count'] == 2 and info['offline_conversion_candidates'] == [1]
    assert info['gen2_constraints']['known_constraints_pass']
    assert not info['gen2_constraints']['offline_conversion_candidate']
    first, second = info['submodels']
    assert '48000' in first['offline_conversion_errors'][0]
    assert second['index'] == 1 and second['max_value'] == 1.0
    assert second['channels'] == 3 and second['weight_count'] == 1871
    assert second['offline_conversion_candidate'] and not second['upload_enabled']
    assert not info['upload_enabled'] and '"weights":' not in json.dumps(info)
    with pytest.raises(ValueError, match='48000'):
        convert_nam(source, tmp_path / 'declined.namb')
    for index in (-1, 2, True, 0.0):
        with pytest.raises(ValueError, match='index'):
            convert_nam(source, tmp_path / 'declined.namb', index)
    assert not (tmp_path / 'declined.namb').exists()


@pytest.mark.skipif(not os.environ.get('MG30_NAM2NAMB'), reason='optional upstream converter integration')
def test_convert_selected_child_without_altering_container(tmp_path):
    source, output = tmp_path / 'input.nam', tmp_path / 'chosen.namb'
    make_container(source)
    raw = source.read_bytes()
    result = convert_nam(source, output, submodel=1)
    assert result['submodel'] == 1 and not result['upload_enabled']
    assert source.read_bytes() == raw
    assert output.read_bytes() == (FIXTURES / 'synthetic-a2-lite.namb').read_bytes()
    assert inspect_asset(output)['gen2_container']['valid']


@pytest.mark.parametrize('bad', [
    b'null', b'[]', b'{"a":1,"a":2}', b'{"weights":[NaN]}',
    b'{"weights":[1e500]}', b'{"weights":[Infinity]}',
])
def test_bad_json_rejected_before_conversion(tmp_path, bad):
    source, output = tmp_path / 'input.nam', tmp_path / 'invalid.namb'
    source.write_bytes(bad)
    with pytest.raises(ValueError):
        inspect_asset(source)
    with pytest.raises(ValueError):
        convert_nam(source, output)
    assert not output.exists()


def test_malformed_children_report_failures_without_hiding_usable_siblings(tmp_path):
    source = tmp_path / 'broken.nam'
    source.write_text(json.dumps({
        'architecture': 'SlimmableContainer', 'config': {'submodels': [
            None, {'model': {'architecture': 'WaveNet', 'config': None}}, {'model': model()},
        ]},
    }))
    result = inspect_asset(source)
    assert result['offline_conversion_candidates'] == [2]
    assert all(r['offline_conversion_errors'] for r in result['submodels'][:2])
    with pytest.raises(ValueError, match='model object'):
        convert_nam(source, tmp_path / 'invalid.namb')


def test_malformed_layers_and_out_of_range_weights_do_not_pass_preflight():
    for field in ('head', 'layer1x1', 'head1x1', 'activation', 'dilations', 'gating_mode'):
        candidate = model()
        candidate['config']['layers'][0][field] = None
        assert not inspect_model_constraints(candidate)['offline_conversion_candidate']
    for value in (True, '1.0', 10**400, -1e39, float('nan'), float('inf')):
        candidate = model()
        candidate['weights'][1] = value
        checks = inspect_model_constraints(candidate)
        assert not checks['known_constraints_pass']
        assert 'float32' in checks['offline_conversion_errors'][0]


def test_namb_metadata_rejected_even_with_recomputed_crc():
    for index, value in ((35, b'\x08'), (44, struct.pack('<d', float('nan'))), (68, b'\x01')):
        raw = bytearray((FIXTURES / 'synthetic-a2-lite.namb').read_bytes())
        raw[index:index+len(value)] = value
        struct.pack_into('<I', raw, 24, zlib.crc32(raw[:24] + raw[28:]))
        with pytest.raises(ValueError, match='metadata'):
            validate_a2lite_namb(raw)
