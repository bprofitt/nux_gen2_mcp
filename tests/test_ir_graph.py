"""Synthetic impulses and analytic frequency responses for the optional graph."""

import hashlib
import json

import numpy as np
import pytest
import soundfile as sf

from nux_mg30_mcp.ir_conversion import decode_prepared, load_prepared, prepare_ir


def test_response_graph_changes_only_display_and_checksum(tmp_path):
    source = tmp_path / 'impulse.wav'
    sf.write(source, [0.0, -0.5], 48000, subtype='FLOAT')
    original = source.read_bytes()
    files = [tmp_path / f'{policy}.json' for policy in ('default', 'neutral', 'response')]
    default = prepare_ir(source, files[0])
    assert default == prepare_ir(source, files[1], graph='neutral')
    assert files[0].read_bytes() == files[1].read_bytes()
    response = prepare_ir(source, files[2], graph='response')
    assert default['graph'] == 'neutral-placeholder'
    assert response['graph'] == 'native-response-v1'
    audio, placeholder = load_prepared(files[0])
    same_audio, graph = load_prepared(files[2])
    assert audio == same_audio
    assert placeholder == (152).to_bytes(2, 'little') * 600
    assert graph == (305).to_bytes(2, 'little') * 600
    assert response['sha256'] == hashlib.sha256(audio + graph).hexdigest() != default['sha256']
    with pytest.raises(FileExistsError):
        prepare_ir(source, files[2], graph='response')
    assert original == source.read_bytes()


@pytest.mark.parametrize('highpass', [False, True])
def test_peak_hold_and_log_frequency_scale(tmp_path, highpass):
    source, output = tmp_path / 'two_taps.wav', tmp_path / 'prepared.json'
    sf.write(source, [0.25, -0.25 if highpass else 0.25], 48000, subtype='FLOAT')
    prepare_ir(source, output, 'none', 'response')
    graph = np.frombuffer(load_prepared(output)[1], '<u2').astype(int)
    # |1 +/- z^-1| has a monotonic response, so every peak lies at a band edge.
    angles = np.geomspace(20, 22050, 601) * np.pi / 48000
    peaks = np.sin(angles[1:]) if highpass else np.cos(angles[:-1])
    expected = 305 * (1 + np.log10(peaks / peaks.max()) / 3)
    np.testing.assert_allclose(graph, expected, atol=1)
    assert graph.max() == 305


def test_floor_and_scale_invariance(tmp_path):
    source = tmp_path / 'difference.wav'
    sf.write(source, [0.25, -0.5, 0.25], 48000, subtype='FLOAT')
    graphs = []
    for mode in ('none', 'peak'):
        output = tmp_path / f'{mode}.json'
        prepare_ir(source, output, mode, 'response')
        graphs.append(load_prepared(output)[1])
    assert graphs[0] == graphs[1]
    points = np.frombuffer(graphs[0], '<u2')
    assert points[0] == 0 and points[-1] == 305


@pytest.mark.parametrize('policy', ['neutral', 'response'])
def test_graph_and_metadata_must_match_even_with_valid_checksum(tmp_path, policy):
    source, output = tmp_path / 'taps.wav', tmp_path / 'prepared.json'
    sf.write(source, [0.25, 0.5], 44100, subtype='FLOAT')
    prepare_ir(source, output, graph=policy)
    data = json.loads(output.read_text())
    main, graph = decode_prepared(data)
    other = 'neutral-placeholder' if policy == 'response' else 'native-response-v1'
    for label in (other, 'response', None, []):
        with pytest.raises(ValueError, match='graph'):
            decode_prepared(dict(data, graph=label))
    changed = graph[:-1] + bytes([graph[-1] ^ 1])
    with pytest.raises(ValueError, match='graph'):
        decode_prepared(dict(data, auxiliary_hex=changed.hex(),
                             sha256=hashlib.sha256(main + changed).hexdigest()))
    if policy == 'response':
        changed_main = np.ones(2048, dtype='<f4').tobytes()
        with pytest.raises(ValueError, match='graph'):
            decode_prepared(dict(data, main_hex=changed_main.hex(),
                                 sha256=hashlib.sha256(changed_main + graph).hexdigest()))


def test_reject_unknown_graph_before_reading_or_saving(tmp_path):
    output = tmp_path / 'prepared.json'
    with pytest.raises(ValueError, match='graph'):
        prepare_ir(tmp_path / 'missing.wav', output, graph='unknown')
    assert not output.exists()
