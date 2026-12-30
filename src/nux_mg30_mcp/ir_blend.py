"""Combine two linear cabinet responses into one stock-length WAV offline."""
from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path

from .ir_catalogue import library_path, response_levels
from .ir_conversion import _convert_wav
from .ir_library import library_root


def blend_irs(first, second, filename, second_percent=50, align='peak', invert_second=False):
    """Use equal-energy source taps, optional peak alignment and explicit polarity."""
    import numpy as np
    import soundfile as sf

    if (type(second_percent) not in (int, float) or not 0 < second_percent < 100
            or not math.isfinite(second_percent)):
        raise ValueError('The second IR percentage must be between 0 and 100, exclusive')
    if align not in ('peak', 'original') or type(invert_second) is not bool:
        raise ValueError('Use peak or original alignment and a boolean polarity choice')
    if (not isinstance(filename, str) or Path(filename).name != filename
            or Path(filename).suffix.lower() != '.wav' or not filename.isprintable()
            or '\\' in filename):
        raise ValueError('Give a new plain WAV filename, without a directory')
    directory = library_root().resolve() / 'converted' / 'blends'
    if directory.resolve() != directory:
        raise ValueError('Blend output cannot use linked directories')
    target = directory / filename
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    signals = []
    fingerprints = []
    for source in (first, second):
        wire, _, _ = _convert_wav(library_path(source), 'peak')
        fingerprints.append(hashlib.sha256(wire).hexdigest())
        taps = np.frombuffer(wire, '<f4')[::-1].astype(float)
        signals.append(taps / np.linalg.norm(taps))
    if fingerprints[0] == fingerprints[1]:
        raise ValueError('Choose two different normalized responses')
    peaks = [int(np.abs(t).argmax()) for t in signals]
    delays = [max(peaks) - peak if align == 'peak' else 0 for peak in peaks]
    shifted = [np.pad(s, (delay, 0))[:2048] for s, delay in zip(signals, delays)]
    lost = [max(0., 1 - float(s @ s)) for s in shifted]
    if max(lost) > .05:
        raise ValueError('Peak alignment trims over 5% of the energy. Try original timing.')
    a, b = shifted
    if invert_second:
        b = -b
    fraction = second_percent / 100
    combined = a * (1-fraction) + b * fraction
    projected = math.hypot((1-fraction) * np.linalg.norm(a), fraction * np.linalg.norm(b))
    ratio = float(np.linalg.norm(combined)) / projected
    if ratio < .1:
        raise ValueError('Severe cancellation. Try another blend, polarity or alignment.')
    # The peak of this local WAV is 0.9. Pedal preparation has its own normalization.
    mixed = (combined * (0.9 / np.max(np.abs(combined)))).astype('<f4')
    levels = response_levels(mixed)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(target, 'xb', opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        sf.write(stream, mixed, 48000, format='WAV', subtype='FLOAT')
    return {'output': str(target), 'source_audio_ids': fingerprints, 'second_percent': second_percent,
            'alignment': align, 'delay_samples': delays, 'invert_second': invert_second,
            'trimmed_energy_percent': [round(100*x, 4) for x in lost],
            'interaction_db': round(20*math.log10(ratio), 3),
            'bands_db': levels, 'samples': len(mixed), 'sample_rate': 48000,
            'saved_to_pedal': False, 'warning': 'Check cancellation by ear.' if ratio < .5 else None}
