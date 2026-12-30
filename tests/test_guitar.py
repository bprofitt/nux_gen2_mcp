"""Private calibration and render checks with synthetic DI signals only."""
import json
import os

import numpy as np
import pytest
import soundfile as sf

from nux_mg30_mcp import guitar
from nux_mg30_mcp.device import MG30
from nux_mg30_mcp.guitar import (
    calibrate_guitar,
    compare_guitars,
    inspect_guitar,
    match_guitar,
)

RATE = 48000


def sine(amp, hz=500, rate=RATE):
    return amp * np.sin(2 * np.pi * hz * np.arange(rate) / rate)


@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    monkeypatch.setattr(MG30, 'connect', lambda *_: pytest.fail('calibration attempted a connection'))
    monkeypatch.setenv('MG30_IR_LIBRARY', str(tmp_path / 'cabinets'))
    monkeypatch.delenv('MG30_CAPTURE_DIR', raising=False)


def profile(tmp_path, name, samples, guitar_name='Test DI', pickup='Bridge'):
    source = tmp_path / (name + '.wav')
    destination = tmp_path / (name + '.json')
    sf.write(source, samples, RATE, subtype='FLOAT')
    calibrate_guitar(source, 0, len(samples)/RATE, guitar_name, pickup, destination)
    return destination


def test_private_reusable_profile_noise_headroom_and_context(tmp_path):
    source, output = tmp_path / 'private-original.wav', tmp_path / 'profile.json'
    sf.write(source, np.r_[sine(.001), sine(.25)], RATE, subtype='FLOAT')
    before = source.read_bytes()
    result = calibrate_guitar(source, '00:01', '00:00:02', '  Café   Red ', ' Bridge ', output,
                              noise_start=0, noise_end=1)
    assert source.read_bytes() == before and not result['saved_to_pedal']
    assert output.stat().st_mode & 0o077 == 0
    assert 'private-original' not in output.read_text() and output.stat().st_size < 4096
    assert result.pop('output') == str(output)
    source.unlink()
    assert result == inspect_guitar(output)
    assert result['guitar'] == 'Café Red' and result['pickup'] == 'Bridge'
    assert result['headroom_db'] == 12.04 and result['active_rms_dbfs'] == -15.05
    assert result['noise_dbfs'] == -63.01 and result['snr_db'] == pytest.approx(47.96)
    assert result['active_fraction'] == 1 and result['noise_duration_seconds'] == 1
    assert result['attack_db'] == 0 and result['dynamic_range_db'] == 0
    assert result['crest_db'] == 3.01 and result['bands_db'][2] == 0
    assert result['centroid_hz'] == 500 and len(result['context']) <= 80
    again = inspect_guitar(profile(tmp_path, 'again', sine(.5), 'CAFE\u0301 RED', 'bridge'))
    assert again['profile_id'] == result['profile_id'] and again['context'] == result['context']
    assert again['sha256'] != result['sha256']
    assert again['noise_dbfs'] is None and again['snr_db'] is None
    neck = inspect_guitar(profile(tmp_path, 'neck', sine(.5), 'Café Red', 'Neck'))
    assert neck['profile_id'] != result['profile_id'] and neck['context'] != result['context']


def test_active_level_excludes_pauses_and_attack_detects_short_transients(tmp_path):
    samples = np.r_[sine(.2), np.zeros(RATE*2), sine(.2)]
    result = inspect_guitar(profile(tmp_path, 'pauses', samples))
    assert 0.45 < result['active_fraction'] < .55
    assert result['active_rms_dbfs'] == pytest.approx(-16.99, abs=.2)
    assert result['rms_dbfs'] == pytest.approx(-20, abs=.01)
    burst = sine(.2)
    burst.reshape(10, -1)[:, 960:] = 0
    attack = inspect_guitar(profile(tmp_path, 'transients', burst))
    assert 6.9 < attack['attack_db'] <= 7
    dynamics = inspect_guitar(profile(tmp_path, 'dynamics', np.r_[sine(.2), sine(.02)]))
    assert dynamics['dynamic_range_db'] == pytest.approx(20, abs=.02)


def test_quiet_floor_and_clipping_are_reported(tmp_path):
    source = tmp_path / 'source.wav'
    sf.write(source, np.r_[sine(1), np.zeros(RATE)], RATE, subtype='FLOAT')
    result = calibrate_guitar(source, 0, 1, 'Test', 'Neck', tmp_path / 'out.json',
                              noise_start='00:01', noise_end='00:02')
    assert result['noise_dbfs'] == -150 and result['headroom_db'] == 0
    assert 'clipping' in ' '.join(result['advice']) and 'silent' in ' '.join(result['advice'])
    json.dumps(result, allow_nan=False)


def test_target_minus_source_level_shape_and_conservative_gain(tmp_path):
    dark = profile(tmp_path, 'dark', sine(.2) + sine(.1, 3000))
    bright = profile(tmp_path, 'bright', sine(.2) + sine(.4, 3000), pickup='Neck')
    result = compare_guitars(dark, bright)
    assert result['gain_db'] == pytest.approx(6.02, abs=.01)
    assert result['band_delta_db'][2] == pytest.approx(-6.02, abs=.01)
    assert result['band_delta_db'][5] == pytest.approx(6.02, abs=.01)
    assert any('Hz' in line for line in result['advice'])
    assert compare_guitars(bright, dark)['gain_db'] == -result['gain_db']
    assert compare_guitars(dark, dark)['gain_db'] == 0
    quiet = profile(tmp_path, 'quiet', sine(.001))
    assert compare_guitars(quiet, bright)['level_delta_db'] > 40
    assert compare_guitars(quiet, bright)['gain_db'] == 12
    assert compare_guitars(bright, quiet)['gain_db'] == -12


@pytest.mark.parametrize('rate', [44100, RATE, 96000])
def test_match_preserves_originals_and_verifies_new_mono_pcm24(tmp_path, rate):
    first = profile(tmp_path, 'low', sine(.1))
    target = profile(tmp_path, 'high', sine(.2))
    source, output = tmp_path / 'untouched.flac', tmp_path / 'new.wav'
    mono = sine(.1, rate=rate)
    sf.write(source, np.c_[mono, 2 * mono], rate, subtype='PCM_24')
    originals = {p: p.read_bytes() for p in (first, target, source)}
    report = match_guitar(source, '0.25', '.75', first, target, output)
    assert report['verified'] and not report['peak_limited'] and not report['saved_to_pedal']
    assert report['gain_db'] == pytest.approx(6.02, abs=.01)
    assert output.stat().st_mode & 0o077 == 0
    rendered, output_rate = sf.read(output)
    assert output_rate == 48000 and rendered.shape == (24000,) and sf.info(output).subtype == 'PCM_24'
    assert np.max(np.abs(rendered)) == pytest.approx(.3, abs=.002)
    assert all(p.read_bytes() == before for p, before in originals.items())
    before = output.read_bytes()
    with pytest.raises(FileExistsError):
        match_guitar(source, 0, 1, first, target, output)
    assert output.read_bytes() == before


def test_peak_cap_uses_the_exported_window_and_constant_gain(tmp_path):
    first = profile(tmp_path, 'low', sine(.05))
    target = profile(tmp_path, 'high', sine(.5))
    source = tmp_path / 'dynamic.wav'
    raw = np.r_[sine(.9), sine(.09)]
    sf.write(source, raw, RATE, subtype='FLOAT')
    output = tmp_path / 'safe.wav'
    result = match_guitar(source, 0, 2, first, target, output)
    assert result['requested_gain_db'] == 12 and result['peak_limited']
    assert result['gain_db'] < 0 and result['peak_dbfs'] == -3
    rendered, _ = sf.read(output)
    assert max(abs(rendered)) <= 10**(-3/20)
    np.testing.assert_allclose(rendered, raw * 10**(result['gain_db']/20), atol=5e-6)


def test_invalid_noise_ranges_and_bad_recordings_create_no_file(tmp_path):
    source, dest = tmp_path / 'source.wav', tmp_path / 'out.json'
    sf.write(source, np.r_[sine(.2), sine(.2)], RATE)
    for start, end in [(None, 2), (1, None), (.5, 1.5), (1, 2), (1, 3), (2, 1)]:
        with pytest.raises(ValueError):
            calibrate_guitar(source, 0, 1, 'Test', 'B', dest, noise_start=start, noise_end=end)
    for samples in (sine(1.1), np.zeros(RATE), np.full(RATE, np.nan),
                    np.column_stack((sine(.5), -sine(.5)))):
        sf.write(source, samples, RATE, subtype='FLOAT')
        with pytest.raises(ValueError):
            calibrate_guitar(source, 0, 1, 'Test', 'B', dest)
    with pytest.raises(ValueError, match='local'):
        calibrate_guitar('https://example.test/recording.wav', 0, 1, 'Test', 'B', dest)
    assert not dest.exists()


@pytest.mark.parametrize('value', ['', '  ', 'bad\nname', '\x00', True, 7, 'x'*81])
def test_validate_identifiers_before_io(tmp_path, value):
    with pytest.raises(ValueError, match='printable'):
        calibrate_guitar('missing', 0, 1, value, 'neck', tmp_path / 'x.json')


def test_malformed_profiles_rejected_even_with_a_recomputed_checksum(tmp_path):
    path = profile(tmp_path, 'input', sine(.2))
    body = json.loads(path.read_text())
    body.pop('sha256')
    for change in (
        {'extra': []}, {'format': 'other'}, {'profile_id': 'a'*64}, {'guitar': 'Other'},
        {'active_rms_dbfs': True}, {'sample_rate': 0}, {'peak_dbfs': -90}, {'crest_db': 99},
        {'attack_db': -2}, {'active_fraction': 0}, {'noise_dbfs': -50},
        {'noise_dbfs': -5, 'noise_duration_seconds': 1}, {'band_edges_hz': []},
        {'bands_db': [0]*7}, {'bands_db': [-90]*7}, {'bands_db': [False]*7},
    ):
        changed = {**body, **change}
        path.write_text(json.dumps({**changed, 'sha256': guitar._checksum(changed)}))
        with pytest.raises(ValueError):
            inspect_guitar(path)
    path.write_text(json.dumps({**body, 'sha256': 'x'*64}))
    with pytest.raises(ValueError, match='checksum'):
        match_guitar('missing', 0, 1, path, path, tmp_path / 'failed.wav')
    assert not (tmp_path / 'failed.wav').exists()
    for chunk in ('[1]', '{"x":1,"x":2}', '{}' + ' ' * 16384, '{"x":NaN}'):
        path.write_text(chunk)
        with pytest.raises(ValueError):
            inspect_guitar(path)


def test_exclusive_outputs_protected_locations_and_special_files(tmp_path, monkeypatch):
    source = tmp_path / 'input.wav'
    sf.write(source, sine(.1), RATE)
    original = source.read_bytes()
    with pytest.raises(FileExistsError):
        match_guitar(source, 0, 1, 'missing', 'missing', source)
    assert source.read_bytes() == original
    profile_path = tmp_path / 'test.json'
    profile_path.symlink_to(tmp_path / 'missing')
    with pytest.raises(FileExistsError):
        calibrate_guitar(source, 0, 1, 'Test', 'B', profile_path)
    assert not profile_path.exists()
    os.mkfifo(tmp_path / 'pipe.json')
    with pytest.raises(ValueError):
        inspect_guitar(tmp_path / 'pipe.json')
    monkeypatch.setenv('MG30_CAPTURE_DIR', str(tmp_path / 'capture'))
    for dest in (tmp_path / 'bad.wav', tmp_path / 'cabinets' / 'bad.json', tmp_path / 'capture' / 'bad.json'):
        with pytest.raises(ValueError):
            calibrate_guitar(source, 0, 1, 'Test', 'B', dest)
        assert not dest.exists()
