import json

import numpy as np
import pytest
import soundfile as sf

from nux_mg30_mcp.ir_conversion import prepare_ir, load_prepared


def test_delta_spectral_normalization_and_layout(tmp_path):
    source, output = tmp_path/'delta.wav', tmp_path/'prepared.json'
    sf.write(source, [0.5]+[0]*2047, 48000, subtype='PCM_24')
    original = source.read_bytes()
    result = prepare_ir(source, output)
    samples = np.frombuffer(load_prepared(output)[0], dtype='<f4')
    assert result['gain'] == pytest.approx(2)
    assert samples[-1] == 1 and np.count_nonzero(samples) == 1
    assert source.read_bytes() == original
    with pytest.raises(FileExistsError):
        prepare_ir(source, output)


def test_resample_stereo_padding_and_checksum(tmp_path):
    source, output = tmp_path/'stereo.wav', tmp_path/'prepared.json'
    sf.write(source, np.array([[0.5, 0.25]]+[[0, 0]]*20), 44100, subtype='FLOAT')
    result = prepare_ir(source, output, 'peak')
    assert result['source']['channels'] == 2
    raw, graph = load_prepared(output)
    assert len(raw) == 8192 and len(graph) == 1200
    assert np.max(np.abs(np.frombuffer(raw, '<f4'))) == 1
    data = json.loads(output.read_text()); data['main_hex'] = '00'+data['main_hex'][2:]
    data['sha256'] = 'bad'
    output.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='checksum'):
        load_prepared(output)


def test_silence_rejected(tmp_path):
    source = tmp_path/'silent.wav'
    sf.write(source, [0.0]*100, 48000)
    with pytest.raises(ValueError, match='Silent'):
        prepare_ir(source, tmp_path/'out.json')
