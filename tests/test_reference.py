"""Synthesized signals and local video only. No MIDI, URLs or recorded music."""
import json
import os
import shutil
import subprocess

import numpy as np
import pytest
import soundfile as sf

from nux_mg30_mcp import reference
from nux_mg30_mcp.reference import analyze_reference, compare_references, read_window

RATE = 48000


def signal(freq, rate=RATE):
    return 0.5 * np.sin(2 * np.pi * freq * np.arange(rate) / rate)


def test_timestamps_band_integration_and_level_invariance(tmp_path):
    source = tmp_path / 'local.wav'
    frequencies = [110, 220, 440, 880, 1760, 3520, 7040]
    samples = np.concatenate([signal(hz) for hz in frequencies])
    sf.write(source, samples, RATE, subtype='FLOAT')
    before = source.read_bytes()
    for i, hz in enumerate(frequencies):
        result = analyze_reference(source, f'00:00:0{i}.1', f'0:0{i}.9')
        bands = np.array(result['bands_db'])
        assert len(bands) == 7 and bands.argmax() == i
        assert np.sum(10**(bands/10)) == pytest.approx(1, abs=1e-5)
        assert abs(result['centroid_hz'] - hz) <= 25
        assert abs(result['rolloff_85_hz'] - hz) <= 35
        assert result['peak_dbfs'] == pytest.approx(-6.02, abs=.01)
        assert result['rms_dbfs'] == pytest.approx(-9.03, abs=.01)
        assert result['crest_db'] == pytest.approx(3.01, abs=.01)
        assert result['dynamic_range_db'] == pytest.approx(0, abs=.01)
        assert result['advice'] and result['caveats']
        assert len(json.dumps(result, allow_nan=False)) < 1800
    assert source.read_bytes() == before
    assert reference._seconds('1:02:03.5') == 3723.5
    assert len(read_window(source, '.1', '.35')[0]) == RATE // 4


def test_stereo_energy_no_cancellation_and_mono_audition(tmp_path):
    path = tmp_path / 'local.FLAC'
    left, right = signal(400, 44100), signal(3200, 44100) / 2
    sf.write(path, np.column_stack((left, right)), 44100, subtype='PCM_24')
    summary = analyze_reference(path, 0, '1')
    assert summary['channels'] == 2 and summary['source_format'] == 'flac'
    assert summary['bands_db'][2] == pytest.approx(-.97, abs=.01)
    assert summary['bands_db'][5] == pytest.approx(-6.99, abs=.01)
    samples, rate = read_window(path, '0.25', 0.75)
    assert rate == 44100 and samples.dtype == np.float64 and samples.shape == (22050,)
    np.testing.assert_allclose(samples, ((left + right) / 2)[11025:33075], atol=1e-7)
    stereo = tmp_path / 'opposite.wav'
    sf.write(stereo, np.c_[left, -left], 44100, subtype='FLOAT')
    assert analyze_reference(stereo, 0, 1)['bands_db'][2] == pytest.approx(0)
    with pytest.raises(ValueError, match='cancellation'):
        read_window(stereo, 0, 1)


def test_active_dynamics_comparison_direction_and_silence(tmp_path):
    ref, own = tmp_path / 'target.wav', tmp_path / 'take.wav'
    target = signal(500) + signal(3000)/2
    take = signal(500)/2 + signal(3000)
    sf.write(ref, np.r_[target, target/10, np.zeros(RATE)], RATE, subtype='FLOAT')
    sf.write(own, np.r_[target/2, take], RATE, subtype='FLOAT')
    results = compare_references(ref, 0, 1, own, 0, 1)
    assert results['rms_delta_db'] == pytest.approx(6.02, abs=.02)
    assert results['band_delta_db'] == [0] * 7
    changed = compare_references(ref, 0, 1, own, 1, 2)
    assert changed['band_delta_db'][2] == pytest.approx(6.02, abs=.02)
    assert changed['band_delta_db'][5] == pytest.approx(-6.02, abs=.02)
    assert len(changed['advice']) > 1
    assert analyze_reference(ref, 0, 3)['dynamic_range_db'] == pytest.approx(20, abs=.02)
    with pytest.raises(ValueError, match='silent'):
        analyze_reference(ref, 2, 3)
    with pytest.raises(ValueError, match='exceeds'):
        read_window(ref, 0, 4)


@pytest.mark.parametrize('bad', [
    False, -1, 1.5, None, float('nan'), float('inf'), '1:60', '0:60:00', '1:2', '1e-2',
    '0:00:00:00', '00:-1', '00:00.1.2', '0.99', '604801',
])
def test_bad_timestamps_fail_before_open(bad):
    with pytest.raises(ValueError, match='seconds|Timestamps'):
        analyze_reference('missing.wav', bad, 1)
    with pytest.raises(ValueError, match='seconds'):
        analyze_reference('missing.wav', 0, 60.01)


def test_no_urls_manifests_or_special_files(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('A decoder was invoked for a nonlocal or unsupported input')

    monkeypatch.setattr(subprocess, 'run', forbidden)
    monkeypatch.setattr(sf, 'SoundFile', forbidden)
    pipe = tmp_path / 'fifo.wav'
    os.mkfifo(pipe)
    for path in ('https://example.test/a.mp4', 'file:///tmp/clip.wav', 'pipe:clip.webm',
                 'concat:one.mov|two.mov', '//host/file.wav', 's3://bucket/clip.wav', pipe):
        with pytest.raises(ValueError, match='local'):
            analyze_reference(path, 0, 1)
    for ext in ('.m3u8', '.mpd', '.mp4', '.mkv', '.wav', '.flac'):
        path = tmp_path / ('list' + ext)
        path.write_text('#EXTM3U\nhttps://example.test/clip.mp4\n')
        with pytest.raises(ValueError):
            analyze_reference(path, 0, 1)


def test_reject_oversized_invalid_and_nonfinite_audio(tmp_path):
    path = tmp_path / 'input.wav'
    with path.open('wb') as stream:
        stream.truncate(8*1024**3 + 1)
    with pytest.raises(ValueError, match='8 GiB'):
        analyze_reference(path, 0, 1)
    path.write_bytes(b'RIFF1234WAVE')
    with pytest.raises(ValueError):
        analyze_reference(path, 0, 1)
    for samples, rate in ((signal(500, 16000), 16000), (np.ones((RATE, 3)), RATE),
                          (np.full(RATE, np.nan), RATE), (signal(14000), RATE)):
        sf.write(path, samples, rate, subtype='FLOAT')
        with pytest.raises(ValueError):
            analyze_reference(path, 0, 1)


def test_restrict_video_decoder_and_bound_failures(tmp_path, monkeypatch):
    path = tmp_path / 'input.MOV'
    path.write_bytes(b'0000ftyp0000')
    monkeypatch.setattr(shutil, 'which', lambda _: None)
    with pytest.raises(RuntimeError, match='ffmpeg'):
        analyze_reference(path, 0, 1)
    monkeypatch.setattr(shutil, 'which', lambda _: '/local/ffmpeg')
    for problem in ('timeout', 'failed', 'half', 'extra', 'odd', 'nan'):
        def fake(command, problem=problem, **kwargs):
            assert command[command.index('-protocol_whitelist') + 1] == 'file'
            assert command[command.index('-enable_drefs') + 1] == '0'
            assert command[command.index('-f') + 1] == 'mov'
            assert command[command.index('-i') + 1] == f"/proc/self/fd/{kwargs['pass_fds'][0]}"
            assert str(path) not in command and '-fs' in command
            assert kwargs['timeout'] == 30 and kwargs['stderr'] == subprocess.DEVNULL
            if problem == 'timeout':
                raise subprocess.TimeoutExpired(command, 30)
            output = {'failed': b'', 'half': bytes(4 * RATE), 'extra': bytes(10 * RATE),
                      'odd': b'?', 'nan': np.full(RATE * 2, np.nan, dtype='<f4').tobytes()}
            return subprocess.CompletedProcess(command, int(problem == 'failed'), output[problem])

        monkeypatch.setattr(subprocess, 'run', fake)
        with pytest.raises(TimeoutError if problem == 'timeout' else ValueError):
            analyze_reference(path, 0, 1)


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='optional local video decoder')
@pytest.mark.parametrize('suffix', ['mov', 'mkv'])
def test_local_video_at_timestamp(tmp_path, suffix):
    wave, movie = tmp_path / 'input.wav', tmp_path / ('clip.' + suffix)
    sf.write(wave, np.r_[signal(3000), signal(500)], RATE)
    subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', str(wave), '-f', 'lavfi',
                    '-i', 'color=black:s=16x16:d=2', '-c:v', 'mpeg4', '-c:a', 'pcm_s16le', str(movie)],
                   check=True, timeout=15)
    result = analyze_reference(movie, '0:01.1', '0:01.8')
    assert result['centroid_hz'] == 500 and result['channels'] == 2
    assert result['bands_db'][2] == pytest.approx(0, abs=.01)
    assert result['sample_rate'] == RATE and result['source_format'] == suffix
    with pytest.raises(ValueError):
        analyze_reference(movie, 0, 3)


def test_youtube_time_markers_are_parsed_offline_only(tmp_path, monkeypatch):
    source = tmp_path / 'recording.wav'
    sf.write(source, np.concatenate([signal(400), signal(1200)]), RATE)
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: pytest.fail('A URL reached an external program'))
    assert reference._seconds('https://www.youtube.com/watch?v=example&t=1h02m03s') == 3723
    assert reference._seconds('https://youtu.be/example?si=token&t=90') == 90
    assert reference._seconds('https://m.youtube.com/watch?v=example#t=1m4.5s') == 64.5
    marker = 'https://youtu.be/example?t=1s'
    result = analyze_reference(source, marker, '0:02')
    assert result['start_seconds'] == 1 and result['centroid_hz'] == 1200
    assert 'youtu' not in json.dumps(result)
    with pytest.raises(ValueError, match='local file'):
        analyze_reference(marker, 0, 1)
    for value in ('https://youtu.be.example.org/watch?t=3', 'https://youtube.com/watch?t=1&t=2',
                  'https://youtube.com/watch?x=3', 'https://youtu.be/example?t=',
                  'https://youtu.be/example?t=4h3q', 'https://example.com@youtu.be/?t=3'):
        with pytest.raises(ValueError):
            reference._seconds(value)


def test_analyze_includes_the_last_partial_hop(tmp_path):
    samples = np.zeros(round(RATE * .29))
    samples[-1440:] = signal(440)[:1440]
    path = tmp_path / 'late.wav'
    sf.write(path, samples, RATE)
    result = analyze_reference(path, 0, .29)
    assert result['centroid_hz'] == pytest.approx(450, abs=50)
