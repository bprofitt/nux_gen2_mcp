"""Audio comparisons and deterministic local renders for stock MG-30 sessions."""
from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path

from .ir_library import library_root
from .reference import BAND_EDGES_HZ, _measure, analyze_reference, read_window
from .storage import guard_private_output, write_json

RATE = 48000
_EQ = {'body': 180, 'low_mid': 480, 'mid': 1000, 'bite': 2200, 'air': 4500}
_BANDS = (0.35, 0.9, 1, 1, 1, 0.9, 0.45)


def destination(output):
    path = Path(output).expanduser().absolute()
    guard_private_output(path)
    if path.resolve().is_relative_to(library_root().resolve()):
        raise ValueError('Session recordings must stay outside the IR library')
    if path.is_symlink() or path.exists():
        raise FileExistsError('Use a new private session directory')
    return path.resolve()


def take48(source, start, end):
    import numpy as np
    from scipy.signal import resample_poly

    samples, rate = read_window(source, start, end)
    if not .5 <= len(samples) / rate <= 30:
        raise ValueError('Choose a take of 0.5 to 30 seconds')
    if rate != RATE:
        factor = math.gcd(rate, RATE)
        samples = resample_poly(samples, RATE // factor, rate // factor)
    if not np.isfinite(samples).all() or np.max(np.abs(samples)) >= .999:
        raise ValueError('Take is at risk of clipping. Capture at a lower level.')
    features(samples)
    return samples


def features(samples):
    return _measure(samples[:, None], RATE)


def write_take(path, samples):
    import numpy as np
    import soundfile as sf

    if samples.ndim != 1 or not np.isfinite(samples).all() or np.max(np.abs(samples)) >= 1:
        raise ValueError('Invalid or clipped session recording')
    with open(path, 'xb', opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        sf.write(stream, samples, RATE, format='WAV', subtype='PCM_24')
    return hashlib.sha256(path.read_bytes()).hexdigest()


def level_match(*takes):
    """Match RMS across finite takes with a common ceiling. Preserve their original dynamics."""
    import numpy as np
    normalized = []
    for take in takes:
        rms = float(np.sqrt(np.mean(np.square(take, dtype=float))))
        if not math.isfinite(rms) or rms < 1e-6:
            raise ValueError('Insufficient signal for a level-matched comparison')
        normalized.append(take / rms)
    peak = max(float(np.max(np.abs(x))) for x in normalized)
    gain = min(.1, 10**(-3/20) / peak)
    return [x * gain for x in normalized]


def score(reference, actual):
    """A gain-invariant timbre distance. Missing candidate bands retain a penalty."""
    delta = [a-b for a, b in zip(reference['bands_db'], actual['bands_db'])]
    weights = [w * min(1., max(0., (v+54) / 22)) for w, v in zip(_BANDS, reference['bands_db'])]
    if sum(w > .12 for w in weights) < 3:
        raise ValueError('Use a broader guitar reference with energy in at least three bands')
    total = sum(weights)
    offset = sum(w*d for w, d in zip(weights, delta))/total
    shape = math.sqrt(sum(w*(d-offset)**2 for w, d in zip(weights, delta))/total)
    crest = abs(actual['crest_db']-reference['crest_db'])
    dynamics = abs(actual['dynamic_range_db']-reference['dynamic_range_db'])
    return {'distance': round(math.sqrt(shape**2 + (.16*crest)**2 + (.12*dynamics)**2), 5),
            'shape_error_db': round(shape, 4), 'crest_error_db': round(crest, 3),
            'dynamic_range_error_db': round(dynamics, 3),
            'band_delta_db': [round(d, 3) for d in delta]}


def search(initial, limits, step, rounds, evaluate):
    """Bounded coordinate search. Compare both directions from the same incumbent."""
    if type(rounds) is not int or rounds not in range(1, 4):
        raise ValueError('Choose one to three search rounds')
    rows, seen = [], {}

    def trial(settings):
        key = tuple(settings.items())
        if key not in seen:
            row = evaluate(dict(settings), len(rows))
            row.update(trial=len(rows), settings=dict(settings))
            rows.append(row)
            seen[key] = row
        return seen[key]

    best = trial(initial)
    for period in range(rounds):
        stride = max(1, round(step / (2**period)))
        for key in initial:
            center = best['settings']
            low, high = limits[key]
            for direction in (-1, 1):
                value = max(low, min(high, center[key] + direction * stride))
                candidate = trial({**center, key: value})
                if candidate['distance'] < best['distance'] - .01:
                    best = candidate
        if stride == 1:
            break
    return rows, best


def _equalize(samples, settings):
    """Cascade peaking EQ sections with Q=0.8. Each pass starts with the same take."""
    from scipy.signal import lfilter
    result = samples
    for name, gain in settings.items():
        if not gain:
            continue
        a = 10 ** (gain/40)
        w = 2*math.pi*_EQ[name]/RATE
        alpha = math.sin(w)/1.6
        middle = -2*math.cos(w)
        result = lfilter([1+alpha*a, middle, 1-alpha*a], [1+alpha/a, middle, 1-alpha/a], result)
    return result


def comparison(directory, baseline, best):
    a, b = level_match(baseline, best)
    return {name: write_take(directory / name, samples)
            for name, samples in [('before.wav', a), ('after.wav', b)]}


def save_session(directory, report):
    from .listening import write_report
    report.update(output=str(directory), sample_rate=RATE, band_edges_hz=list(BAND_EDGES_HZ),
                  saved_to_pedal=False)
    write_json(directory / 'session.json', report)
    write_report(directory, report)
    return {k: v for k, v in report.items() if k != 'trials'}


def refine_tone(reference, start, end, take, take_start, take_end, output, rounds=3):
    """Fit five local peaking filters to a supplied take. No physical control values inferred."""
    directory = destination(output)
    ref = analyze_reference(reference, start, end)
    samples = take48(take, take_start, take_end)

    def evaluate(settings, index):
        actual = features(_equalize(samples, settings))
        return {**score(ref, actual), 'measurements': actual}

    rows, best = search(dict.fromkeys(_EQ, 0), dict.fromkeys(_EQ, (-6, 6)), 4, rounds, evaluate)
    filtered = _equalize(samples, best['settings'])
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    return save_session(directory, {
        'mode': 'local_eq', 'reference': ref, 'baseline': rows[0], 'best': best,
        'trial_count': len(rows), 'trials': rows, 'eq_hz': _EQ, 'q': .8,
        'improvement': round(rows[0]['distance'] - best['distance'], 5),
        'renders': comparison(directory, samples, filtered),
        'notes': ['The gain values are local peaking EQ in dB. No mapping to MG-30 knob units is assumed.',
                  'Listen to the two level-matched files before keeping any settings.']})


def blend_amps(first, second, start, end, output, second_percent=50, align=True, invert_second=False):
    """Mix two mono amp returns from one performance. Refuse unreliable automatic alignment."""
    import numpy as np
    from scipy.signal import correlate, correlation_lags

    if (type(second_percent) not in (int, float) or not 0 < second_percent < 100
            or type(align) is not bool or type(invert_second) is not bool):
        raise ValueError('Use a second percentage between 0 and 100 and boolean alignment and polarity')
    directory = destination(output)
    a, b = take48(first, start, end), take48(second, start, end)
    n = min(len(a), len(b))
    a, b = level_match(a[:n], b[:n])
    lag = 0
    confidence = None
    if align:
        limit = RATE // 10
        corr = correlate(a - a.mean(), b - b.mean(), method='fft')
        span = slice(n-1-limit, n+limit)
        segment = corr[span]
        position = int(np.argmax(np.abs(segment)))
        confidence = float(segment[position] / max(1e-12, np.linalg.norm(a)*np.linalg.norm(b)))
        lag = int(correlation_lags(n, n)[span][position])
        if abs(confidence) < .25 or abs(lag) == limit:
            raise ValueError('Weak alignment. Use the same DI take or review timing manually.')
        if lag > 0:
            a, b = a[lag:], b[:-lag]
        elif lag < 0:
            a, b = a[:lag], b[-lag:]
    if invert_second:
        b = -b
    frac = second_percent/100
    mixed = a*(1-frac) + b*frac
    ratio = float(np.linalg.norm(mixed) / math.hypot((1-frac)*np.linalg.norm(a), frac*np.linalg.norm(b)))
    if ratio < .15:
        raise ValueError('Severe cancellation. Check polarity and source alignment.')
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    dry, wet, mix = level_match(a, b, mixed)
    files = {name: write_take(directory / name, data)
             for name, data in [('first.wav', dry), ('second.wav', wet), ('mix.wav', mix)]}
    result = {'mode': 'offline_dual_amp', 'output': str(directory), 'sample_rate': RATE,
              'second_percent': second_percent, 'invert_second': invert_second, 'renders': files,
              'first_minus_second_samples': lag, 'correlation': confidence,
              'interaction_db': round(20*math.log10(ratio), 3),
              'warning': 'Check for partial cancellation by ear.' if ratio < .55 else None,
              'saved_to_pedal': False}
    write_json(directory / 'mix.json', result)
    return result
