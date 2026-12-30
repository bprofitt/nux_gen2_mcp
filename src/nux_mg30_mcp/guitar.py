"""Private, offline guitar DI calibration and single-gain comparison renders."""
from __future__ import annotations

import hashlib
import json
import math
import os
import unicodedata
from pathlib import Path

from . import reference
from .ir_library import library_root
from .storage import guard_private_output, read_json, write_json

_FORMAT = 'mg30-guitar-calibration-v1'
_RATE = 48000
_CEILING_DB = -3
_GAIN_LIMIT = 12
_NOISE_FLOOR = -150
_FIELDS = {'format', 'guitar', 'pickup', 'profile_id', 'sample_rate', 'duration_seconds',
           'active_fraction', 'active_rms_dbfs', 'noise_dbfs', 'noise_duration_seconds',
           'peak_dbfs', 'rms_dbfs', 'crest_db', 'attack_db', 'dynamic_range_db',
           'band_edges_hz', 'bands_db', 'centroid_hz', 'rolloff_85_hz'}


def _checksum(value):
    canonical = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(canonical.encode('ascii')).hexdigest()


def _label(text):
    if not isinstance(text, str) or not text.isprintable() or not text.strip() or len(text) > 80:
        raise ValueError('Guitar and pickup labels require 1 to 80 printable characters')
    return unicodedata.normalize('NFC', ' '.join(text.split()))


def _identity(guitar, pickup):
    return _checksum([guitar.casefold(), pickup.casefold()])


def _destination(output, extension):
    path = Path(output).expanduser().absolute()
    if path.suffix.casefold() != extension:
        raise ValueError(f'Choose a new {extension} file')
    guard_private_output(path, separate_capture=True)
    if path.exists() or path.is_symlink():
        raise FileExistsError(path)
    if path.resolve().is_relative_to(library_root().resolve()):
        raise ValueError('Keep guitar data outside the IR library')
    return path


def _number(value, low, high):
    return type(value) in (float, int) and low <= value <= high


def _validate(body):
    """Check shape and physical consistency independently of the checksum."""
    if set(body) != _FIELDS or body['format'] != _FORMAT:
        raise ValueError('Invalid guitar profile format')
    guitar, pickup = _label(body['guitar']), _label(body['pickup'])
    if (guitar != body['guitar'] or pickup != body['pickup']
            or _identity(guitar, pickup) != body['profile_id']):
        raise ValueError('Invalid guitar and pickup identity')
    rate = body['sample_rate']
    if type(rate) is not int or not 22050 <= rate <= 192000:
        raise ValueError('Invalid guitar sample rate')
    for field, low, high in (
        ('duration_seconds', .247, 60.001), ('active_fraction', 0.0001, 1),
        ('active_rms_dbfs', -130, 0), ('peak_dbfs', -100, 0), ('rms_dbfs', -100, 0),
        ('crest_db', 0, 100), ('attack_db', 0, 7), ('dynamic_range_db', 0, 200),
        ('centroid_hz', 80, 10000), ('rolloff_85_hz', 80, 10000),
    ):
        if not _number(body[field], low, high):
            raise ValueError(f'Invalid guitar measurement {field}')
    peak = body['peak_dbfs']
    if (max(body['rms_dbfs'], body['active_rms_dbfs']) > peak
            or abs(peak - body['rms_dbfs'] - body['crest_db']) > .02):
        raise ValueError('Inconsistent guitar levels')
    noise = body['noise_dbfs']
    seconds = body['noise_duration_seconds']
    if ((noise is None) != (seconds is None) or noise is not None and
            (not _number(noise, _NOISE_FLOOR, body['active_rms_dbfs'] - 9.98)
             or not _number(seconds, .247, 60.001))):
        raise ValueError('Invalid guitar noise measurement')
    bands = body['bands_db']
    if (body['band_edges_hz'] != list(reference.BAND_EDGES_HZ)
            or not isinstance(bands, list) or len(bands) != 7
            or not all(_number(v, -90, 0) for v in bands)
            or abs(sum(10**(v/10) for v in bands) - 1) > .002):
        raise ValueError('Invalid guitar band measurements')


def _summary(body, checksum):
    advice = []
    noise = body['noise_dbfs']
    snr = None if noise is None else round(body['active_rms_dbfs'] - noise, 2)
    if body['peak_dbfs'] >= -.1:
        advice.append('Possible clipping. Reduce interface gain and record again before matching.')
    if body['active_fraction'] < .35:
        advice.append('Use a more continuous passage for a more representative playing level.')
    if noise == _NOISE_FLOOR:
        advice.append('The noise window is effectively silent. Check for muting or a noise gate.')
    elif snr is not None and snr < 30:
        advice.append('Check pickup hum and interface noise before adding gain.')
    if noise is None:
        advice.append('Record a separate quiet interval in the same take to measure the noise floor.')
    return {**body, 'sha256': checksum, 'context': 'guitar-' + body['profile_id'][:20],
            'headroom_db': round(-body['peak_dbfs'], 2), 'snr_db': snr, 'advice': advice,
            'noise_floor_limited': noise == _NOISE_FLOOR, 'saved_to_pedal': False}


def inspect_guitar(profile):
    """Read a bounded JSON profile without needing the original recording."""
    path = Path(profile).expanduser()
    if not path.is_file():
        raise ValueError('Choose a local guitar profile file')
    try:
        body = read_json(path, limit=16 * 1024, label='guitar profile')
        checksum = body.pop('sha256', None)
        if _checksum(body) != checksum:
            raise ValueError('Guitar profile checksum mismatch')
    except RecursionError as exc:
        raise ValueError('Excessively nested guitar profile') from exc
    _validate(body)
    return _summary(body, checksum)


def _mono(source, start, end):
    import numpy as np

    samples, rate, _, _ = reference._window(source, start, end)
    mono = samples.mean(axis=1, dtype=float)
    if np.max(np.abs(mono)) > 1:
        raise ValueError('DI exceeds digital full scale. Check the recording level.')
    return mono, rate


def _playing(samples, rate, noise_power):
    import numpy as np

    # Split overlapping 100 ms frames into five equal chunks. The strongest
    # 20 ms relative to its whole frame indicates transient concentration.
    width = round(.020 * rate)
    hop = (5 * width) // 2
    frames = np.lib.stride_tricks.sliding_window_view(samples, 5*width)[::hop]
    chunks = frames.reshape(len(frames), 5, width)
    short_power = np.einsum('ijk,ijk->ij', chunks, chunks) / width
    if (len(samples) - 5 * width) % hop:
        final = samples[-5*width:].reshape(5, width)
        short_power = np.vstack((short_power, np.mean(final**2, axis=1)))
    power = short_power.mean(axis=1)
    gate = max(noise_power * 10, np.percentile(power, 95) * .001, power.max() * .0001)
    active = (power >= gate) & (power > 0)
    if not active.any():
        raise ValueError('No playing sufficiently above the measured noise. Check both intervals.')
    attack = short_power[active].max(axis=1) / power[active]
    return {'active_fraction': round(float(active.mean()), 5),
            'active_rms_dbfs': round(10 * math.log10(power[active].mean()), 2),
            'attack_db': round(10 * math.log10(np.percentile(attack, 95)), 2)}


def calibrate_guitar(source, start, end, guitar, pickup, output, *, noise_start=None, noise_end=None):
    """Measure a dry playing passage and optionally a disjoint quiet interval."""
    import numpy as np

    guitar, pickup = _label(guitar), _label(pickup)
    path = _destination(output, '.json')
    start, end = reference._seconds(start), reference._seconds(end)
    if (noise_start is None) != (noise_end is None):
        raise ValueError('Provide both noise timestamps or neither')
    noise_db = noise_seconds = None
    noise_power = 0.0
    if noise_start is not None:
        noise_start, noise_end = reference._seconds(noise_start), reference._seconds(noise_end)
        if noise_end > start and noise_start < end:
            raise ValueError('Playing and noise intervals must not overlap')
        quiet, quiet_rate = _mono(source, noise_start, noise_end)
        noise_power = float(np.mean(quiet**2))
        noise_db = round(10 * math.log10(max(noise_power, 10**(_NOISE_FLOOR / 10))), 2)
        noise_seconds = round(len(quiet) / quiet_rate, 6)
        del quiet
    samples, rate = _mono(source, start, end)
    body = {'format': _FORMAT, 'guitar': guitar, 'pickup': pickup,
            'profile_id': _identity(guitar, pickup), 'sample_rate': rate,
            'duration_seconds': round(len(samples)/rate, 6),
            'noise_dbfs': noise_db, 'noise_duration_seconds': noise_seconds,
            **reference._measure(samples[:, None], rate), **_playing(samples, rate, noise_power)}
    _validate(body)
    checksum = _checksum(body)
    write_json(path, {**body, 'sha256': checksum})
    return {**_summary(body, checksum), 'output': str(path)}


def compare_guitars(profile, target):
    """Compare two pickup measurements. Positive gain raises the first DI."""
    first, goal = inspect_guitar(profile), inspect_guitar(target)
    delta = round(goal['active_rms_dbfs'] - first['active_rms_dbfs'], 2)
    gain = max(-_GAIN_LIMIT, min(_GAIN_LIMIT, delta))
    pairs = list(zip(first['bands_db'], goal['bands_db']))
    differences = [round(b-a, 2) for a, b in pairs]
    reliable = [i for i, pair in enumerate(pairs) if min(pair) > -40 and abs(differences[i]) >= 2]
    advice = ['Keep the interface gain, volume controls and playing passage consistent across comparisons.']
    if reliable:
        i = max(reliable, key=lambda i: abs(differences[i]))
        direction = 'more' if differences[i] > 0 else 'less'
        low, high = reference.BAND_EDGES_HZ[i:i+2]
        advice.append(f'The target has {direction} energy at {low}–{high} Hz. '
                      'Listen for that difference at matched levels before adjusting EQ.')
    elif not any(min(pair) > -40 for pair in pairs):
        advice.append('Too little shared band energy for targeted EQ. Try a broader playing passage.')
    else:
        advice.append('No strong tonal difference in the shared bands. Compare a broader passage if needed.')
    if gain != delta:
        advice.append('Large level difference. Check interface settings before applying the capped gain.')
    if gain > first['headroom_db'] + _CEILING_DB:
        advice.append('The measured DI has limited headroom. The render may need less gain.')
    return {'profile_id': first['profile_id'], 'target_id': goal['profile_id'],
            'context': first['context'], 'target_context': goal['context'],
            'level_delta_db': delta, 'gain_db': gain,
            'band_edges_hz': list(reference.BAND_EDGES_HZ), 'band_delta_db': differences,
            'attack_delta_db': round(goal['attack_db'] - first['attack_db'], 2),
            'dynamic_range_delta_db': round(goal['dynamic_range_db'] - first['dynamic_range_db'], 2),
            'advice': advice, 'saved_to_pedal': False}


def match_guitar(source, start, end, profile, target, output):
    """Render a fresh mono 48 kHz WAV with a constant gain and peak headroom."""
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly

    path = _destination(output, '.wav')
    comparison = compare_guitars(profile, target)
    samples, rate = _mono(source, start, end)
    if rate != _RATE:
        factor = math.gcd(rate, _RATE)
        samples = resample_poly(samples, _RATE // factor, rate // factor)
    peak = float(np.max(np.abs(samples)))
    if not math.isfinite(peak) or peak < 1e-5:
        raise ValueError('Choose a non-silent DI recording')
    requested = comparison['gain_db']
    # Reserve one PCM24 quantization step as well as the requested headroom.
    ceiling = 10**(_CEILING_DB / 20) - 2**-23
    gain = min(requested, 20 * math.log10(ceiling / peak))
    samples *= 10**(gain / 20)
    with open(path, 'x+b', opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        sf.write(stream, samples, _RATE, format='WAV', subtype='PCM_24')
        stream.flush()
        os.fsync(stream.fileno())
        stream.seek(0)
        decoded, actual_rate = sf.read(stream)
    if (actual_rate != _RATE or decoded.shape != samples.shape
            or not np.allclose(samples, decoded, rtol=0, atol=2**-23)
            or np.max(np.abs(decoded)) > 10**(_CEILING_DB / 20)):
        raise RuntimeError('Guitar WAV verification failed. Discard the incomplete output.')
    return {'output': str(path), 'sample_rate': _RATE, 'channels': 1, 'frames': len(samples),
            'profile_id': comparison['profile_id'], 'target_id': comparison['target_id'],
            'requested_gain_db': requested, 'gain_db': round(gain, 4), 'peak_limited': gain < requested,
            'peak_dbfs': round(20 * math.log10(np.max(np.abs(decoded))), 3),
            'peak_ceiling_dbfs': _CEILING_DB, 'verified': True, 'saved_to_pedal': False}
