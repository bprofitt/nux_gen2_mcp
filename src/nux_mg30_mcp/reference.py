"""Offline tone measurements for one bounded segment of a local recording."""
from __future__ import annotations

import math
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

BAND_EDGES_HZ = (80, 160, 320, 640, 1250, 2500, 5000, 10000)
_VIDEO = {'.mp4': 'mov', '.mov': 'mov', '.m4a': 'mov', '.mkv': 'matroska', '.webm': 'matroska'}
_AUDIO = {'.wav': {'WAV', 'WAVEX', 'RF64'}, '.flac': {'FLAC'}}
_MIX = ('These measurements include every instrument, room sound and mastering effect. '
        'A full mix cannot identify an isolated guitar, amp or cabinet.')


def _time_marker(text):
    """Read only a timestamp from a shared link. Never pass the URL to a decoder."""
    if len(text) > 4096:
        raise ValueError('Time marker link is too long')
    link = urlsplit(text)
    if link.scheme != 'https' or link.netloc.lower() not in {
            'youtu.be', 'youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com'}:
        raise ValueError('Only a YouTube timestamp can be used as a link marker')
    fields = parse_qsl(link.query, keep_blank_values=True, max_num_fields=50)
    fields += parse_qsl(link.fragment, keep_blank_values=True, max_num_fields=10)
    markers = [v for k, v in fields if k in ('t', 'start', 'time_continue')]
    if len(markers) != 1 or not markers[0] or len(markers[0]) > 32:
        raise ValueError('Expected one unambiguous t or start time in the link')
    marker = markers[0]
    units = re.fullmatch(r'(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?', marker)
    if units:
        return str(sum(float(part or 0) * scale for part, scale in zip(units.groups(), (3600, 60, 1))))
    return marker


def _seconds(value):
    if isinstance(value, str):
        text = value.strip()
        if "://" in text:
            text = _time_marker(text)
        if text.startswith('.'):
            text = '0' + text
        if len(text) > 32 or not re.fullmatch(r'[0-9]+(?::[0-5][0-9]){0,2}(?:\.[0-9]+)?', text):
            raise ValueError('Use seconds, MM:SS or HH:MM:SS with optional fractional seconds')
        parts = text.split(':')
        value = sum(float(field) * 60**i for i, field in enumerate(reversed(parts)))
    if type(value) not in (int, float) or not 0 <= value <= 604800:
        raise ValueError('Timestamps must be finite nonnegative seconds within one week')
    return float(value)


def _audio(stream, suffix, start, end):
    import soundfile as sf

    try:
        with sf.SoundFile(stream) as audio:
            if audio.format not in _AUDIO[suffix]:
                raise ValueError('Container and filename do not match')
            rate = audio.samplerate
            if audio.channels not in (1, 2) or not 22050 <= rate <= 192000:
                raise ValueError('Use mono or stereo WAV/FLAC at 22050–192000 Hz')
            first, last = round(rate * start), round(rate * end)
            if last > audio.frames:
                raise ValueError('Selected range exceeds the recording')
            audio.seek(first)
            samples = audio.read(last - first, dtype='float32', always_2d=True)
    except sf.SoundFileError as exc:
        raise ValueError('Cannot decode local WAV/FLAC') from exc
    if len(samples) != last - first:
        raise ValueError('Incomplete WAV/FLAC segment')
    return samples, rate


def _video(stream, suffix, start, end):
    import numpy as np

    decoder = shutil.which('ffmpeg')
    if not decoder:
        raise RuntimeError('Install ffmpeg for video or provide a local WAV/FLAC')
    # Force one demuxer. No playlist autodetection, protocols other than file,
    # user-controlled FFmpeg input URLs, external MOV tracks or shell commands.
    descriptor = stream.fileno()
    demuxer = _VIDEO[suffix]
    command = [decoder, '-nostdin', '-v', 'error', '-xerror', '-threads', '1',
               '-protocol_whitelist', 'file', '-f', demuxer]
    if demuxer == 'mov':
        command += ['-enable_drefs', '0', '-use_absolute_path', '0']
    rate = 48000
    frames = round(rate * (end - start))
    command += ['-ss', f'{start:.9f}', '-i', f'/proc/self/fd/{descriptor}', '-map', '0:a:0',
                '-vn', '-sn', '-dn', '-t', f'{end - start:.9f}', '-ac', '2', '-ar', str(rate),
                '-f', 'f32le', '-fs', str(8 * frames), 'pipe:1']
    try:
        run = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, pass_fds=(descriptor,), timeout=30, check=False)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError('Local audio decoding exceeded 30 seconds') from exc
    if run.returncode or not run.stdout or len(run.stdout) % 8:
        raise ValueError('Cannot decode the requested local audio segment')
    # Container timestamps can round to milliseconds, especially in Matroska.
    if abs(len(run.stdout) // 8 - frames) > round(rate * 0.002):
        raise ValueError('Incomplete or oversized video audio segment')
    samples = np.frombuffer(run.stdout, '<f4').reshape(-1, 2)
    return samples[:frames], rate


def _window(source, start, end):
    import numpy as np

    start, end = _seconds(start), _seconds(end)
    if not 0.25 <= round(end - start, 9) <= 60:
        raise ValueError('Choose a clip lasting 0.25 to 60 seconds')
    raw = os.fspath(source)
    if (not isinstance(raw, str) or re.match(r'\s*(?:[a-zA-Z][\w+.-]*:|//|\\\\)', raw)
            or any(c in raw for c in '\0\n\r')):
        raise ValueError('Provide a local file, URLs are unsupported')
    path = Path(raw).expanduser()
    suffix = path.suffix.casefold()
    if suffix not in _AUDIO and suffix not in _VIDEO:
        raise ValueError('Use local WAV, FLAC, MP4, M4A, MOV, MKV or WebM')
    if not path.is_file():
        raise ValueError('Expected a regular local recording')
    # Check the opened file too. O_NONBLOCK prevents waiting on a FIFO swap.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 8 * 1024**3:
            raise ValueError('Expected a non-empty local recording up to 8 GiB')
        header = stream.read(12)
        stream.seek(0)
        valid = {
            '.wav': header[:4] in (b'RIFF', b'RF64', b'RIFX') and header[8:12] == b'WAVE',
            '.flac': header.startswith(b'fLaC'),
            'mov': header[4:8] in (b'ftyp', b'moov', b'mdat', b'wide'),
            'matroska': header.startswith(b'\x1aE\xdf\xa3'),
        }
        if not valid[_VIDEO.get(suffix, suffix)]:
            raise ValueError('File header does not match a supported local recording')
        read = _audio if suffix in _AUDIO else _video
        samples, rate = read(stream, suffix, start, end)
    if not np.isfinite(samples).all():
        raise ValueError('Non-finite audio samples')
    return samples, rate, start, suffix[1:]


def read_window(source, start, end):
    """Return mono float64 samples and rate for a local audition."""
    import numpy as np

    samples, rate, _, _ = _window(source, start, end)
    mono = samples.mean(axis=1, dtype=np.float64)
    if not np.any(mono):
        raise ValueError('Silent segment or complete stereo cancellation')
    return mono, rate


def _measure(samples, rate):
    import numpy as np

    # Welch-style 100 ms frames. Sum channel powers instead of waveforms so
    # polarity differences cannot cancel a stereo recording. Batch the FFTs
    # to limit working memory even for a minute at 192 kHz.
    width = round(0.1 * rate)
    hop = width // 2
    frames = np.lib.stride_tricks.sliding_window_view(samples, width, axis=0)
    starts = list(range(0, len(frames), hop))
    if starts[-1] != len(frames) - 1:
        starts.append(len(frames) - 1)
    window = np.hanning(width + 1)[:-1]
    freq = np.fft.rfftfreq(width, 1 / rate)
    selected = (freq >= BAND_EDGES_HZ[0]) & (freq < BAND_EDGES_HZ[-1])
    freq = freq[selected]
    energy = np.empty((len(starts), len(freq)))
    rms = np.empty(len(starts))
    for pos in range(0, len(starts), 16):
        batch = frames[starts[pos:pos+16]].astype(float)
        rms[pos:pos+16] = np.mean(batch**2, axis=(1, 2))
        batch -= batch.mean(axis=2, keepdims=True)
        fft = np.fft.rfft(batch * window, axis=2)
        energy[pos:pos+16] = (np.abs(fft[:, :, selected])**2).mean(axis=1)
    peak = float(np.max(np.abs(samples)))
    power = float(np.einsum('ij,ij->', samples, samples, dtype=float)) / samples.size
    if power < 1e-10 or not energy.any():
        raise ValueError('Segment is silent or too quiet to analyze')
    band_power = energy.sum(axis=1)
    if band_power.mean() < 1e-5 * power * width * (window @ window) / 2:
        raise ValueError('Too little signal from 80 Hz to 10 kHz')
    # Omit pauses and cap unusually loud frames at the active 95th percentile.
    # This preserves within-frame spectral balance, including sparse material.
    active = band_power >= band_power.max() * 1e-5
    totals = band_power[active]
    spectrum = np.minimum(1, np.percentile(totals, 95) / totals) @ energy[active]
    spectrum /= spectrum.sum()
    bands = np.histogram(freq, bins=BAND_EDGES_HZ, weights=spectrum)[0]
    levels = 10 * np.log10(np.maximum(bands, 1e-9))
    low, high = np.percentile(10 * np.log10(rms[active]), [10, 90])
    centroid = float(spectrum @ freq)
    rolloff = float(freq[np.searchsorted(np.cumsum(spectrum), .85)])
    return {
        'band_edges_hz': list(BAND_EDGES_HZ), 'bands_db': levels.round(2).tolist(),
        'centroid_hz': round(centroid / 50) * 50, 'rolloff_85_hz': round(rolloff / 50) * 50,
        'rms_dbfs': round(10 * math.log10(power), 2), 'peak_dbfs': round(20 * math.log10(peak), 2),
        'crest_db': round(10 * math.log10(peak**2 / power), 2),
        'dynamic_range_db': round(float(high - low), 2),
    }


def analyze_reference(source, start, end, *, mono=False) -> dict:
    """Summarize a local clip. Return only aggregate levels and tonal features."""
    samples, rate, first, kind = _window(source, start, end)
    if mono:
        samples = samples.mean(axis=1, keepdims=True, dtype=float)
    result = _measure(samples, rate)
    duration = len(samples) / rate
    caveats = [_MIX, 'Band levels are relative to total 80 Hz–10 kHz energy, with a −90 dB floor.',
               'Dynamic range is the 90th minus 10th percentile of active 100 ms frame levels.']
    if '.' + kind in _VIDEO:
        caveats.append('Measurements use the first audio stream decoded at 48 kHz.')
    if mono:
        caveats.append('The pre-cab take is folded to mono as in the audition renders.')
    advice = []
    if result['peak_dbfs'] >= -0.1:
        advice.append('Check for clipping before using this recording to set gain.')
    if result['bands_db'][0] > -6:
        advice.append('Check bass and kick bleed before increasing the guitar low end.')
    elif result['bands_db'][-1] > -10:
        advice.append('Check cymbals and room noise before matching the high end.')
    else:
        advice.append('Compare a level-matched guitar take with the same playing and pickup position.')
    return {'source_format': kind, 'start_seconds': first, 'end_seconds': round(first + duration, 6),
            'duration_seconds': round(duration, 6), 'sample_rate': rate, 'channels': samples.shape[1],
            **result, 'advice': advice, 'caveats': caveats}


def compare_references(source, start, end, take, take_start, take_end) -> dict:
    """Measure reference minus take. Relative differences are not EQ settings."""
    ref = analyze_reference(source, start, end)
    own = analyze_reference(take, take_start, take_end)
    pairs = list(zip(ref['bands_db'], own['bands_db']))
    delta = [round(a - b, 2) for a, b in pairs]
    reliable = [i for i, pair in enumerate(pairs) if min(pair) > -40 and abs(delta[i]) >= 2]
    advice = ['Match playback levels and compare the same phrase on the same pickup.']
    if reliable:
        i = max(reliable, key=lambda i: abs(delta[i]))
        action = 'boost' if delta[i] > 0 else 'cut'
        advice.append(f'Audition a small {action} around {BAND_EDGES_HZ[i]}–{BAND_EDGES_HZ[i+1]} Hz '
                      'and recheck at matched volume.')
    return {'reference': ref, 'take': own, 'band_edges_hz': list(BAND_EDGES_HZ), 'band_delta_db': delta,
            'rms_delta_db': round(ref['rms_dbfs'] - own['rms_dbfs'], 2),
            'crest_delta_db': round(ref['crest_db'] - own['crest_db'], 2),
            'advice': advice,
            'caveats': [_MIX, 'Deltas are reference minus take. Avoid copying relative differences directly into EQ gains.']}
