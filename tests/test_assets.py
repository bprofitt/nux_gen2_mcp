import json
import wave

import pytest

from nux_mg30_mcp.assets import inspect_asset


def test_wav_inspection_preserves_original(tmp_path):
    path = tmp_path/'impulse.wav'
    with wave.open(str(path), 'wb') as f:
        f.setnchannels(1); f.setsampwidth(3); f.setframerate(48000)
        f.writeframes(b'\0' * 3 * 1024)
    original = path.read_bytes()
    info = inspect_asset(str(path))
    assert (info['sample_rate'], info['bits_per_sample'], info['frames']) == (48000, 24, 1024)
    assert info['device_compatibility'] == 'unqualified'
    assert not info['upload_enabled']
    assert path.read_bytes() == original


def test_truncated_wav_rejected(tmp_path):
    path = tmp_path/'bad.wav'
    path.write_bytes(b'RIFF\xff\xff\xff\x00WAVE')
    with pytest.raises(ValueError, match='Truncated'):
        inspect_asset(str(path))


def test_nam_metadata_does_not_claim_compatibility(tmp_path):
    path = tmp_path/'model.nam'
    path.write_text(json.dumps({'architecture': 'LSTM', 'weights': [1, 2], 'config': {}}))
    info = inspect_asset(str(path))
    assert info['architecture'] == 'LSTM' and info['weight_count'] == 2
    assert not info['upload_enabled']
