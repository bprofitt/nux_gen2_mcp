"""Private, offline cabinet auditions on a supplied pre-cab guitar take."""
from __future__ import annotations

import hashlib
import math
import os
import random
from pathlib import Path

from .ir_catalogue import library_path
from .ir_conversion import _convert_wav
from .ir_library import library_root
from .reference import read_window
from .storage import guard_private_output, read_json, write_json

_FORMAT = 'mg30-ir-audition-v1'


def _digest(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 10 * 1024**2:
        raise ValueError('Missing or invalid audition WAV')
    with path.open('rb') as stream:
        return hashlib.sha256(stream.read(10 * 1024**2 + 1)).hexdigest()


def audition_irs(take, start, end, cabinets, output, *, expected_ids=None):
    """Shuffle 2..5 different responses and export level-matched audio labeled A..E."""
    import numpy as np
    import soundfile as sf
    from scipy.signal import oaconvolve, resample_poly

    if not isinstance(cabinets, list) or not 2 <= len(cabinets) <= 5:
        raise ValueError('Choose two to five WAV cabinets')
    directory = Path(output).expanduser().absolute()
    guard_private_output(directory)
    if directory.exists() or directory.is_symlink():
        raise FileExistsError('Audition output must be a new directory')
    if directory.resolve().is_relative_to(library_root().resolve()):
        raise ValueError('Choose an output outside the IR library so renders cannot be indexed as cabinets')
    recordings = {}
    for index, source in enumerate(cabinets):
        path = library_path(source)
        wire, _, _ = _convert_wav(path, 'peak')
        key = hashlib.sha256(wire).hexdigest()
        if expected_ids is not None and key != expected_ids[index]:
            raise ValueError('A cabinet changed after ranking. Measure again before listening.')
        if key in recordings:
            raise ValueError('Choose different cabinet responses. Two are identical after normalization.')
        recordings[key] = (path, np.frombuffer(wire, '<f4')[::-1])
    samples, rate = read_window(take, start, end)
    if rate != 48000:
        factor = math.gcd(48000, rate)
        samples = resample_poly(samples, 48000 // factor, rate // factor)
    order = list(recordings)
    random.SystemRandom().shuffle(order)
    variants, mapping = [], {}
    max_ratio = 0.0
    for i, key in enumerate(order):
        label = chr(65+i)
        path, taps = recordings[key]
        filtered = oaconvolve(samples, taps, mode='full')
        rms = float(np.sqrt(np.mean(filtered ** 2)))
        if not math.isfinite(rms) or rms < 1e-10:
            raise ValueError('Insufficient signal to compare all cabinets')
        normalized = (filtered / rms).astype(np.float32)
        max_ratio = max(max_ratio, float(np.max(np.abs(normalized))))
        variants.append((label, normalized))
        mapping[label] = {'path': str(path), 'audio_id': key}
    # All variants get the same RMS, limited by the largest individual peak.
    gain = min(10 ** (-20 / 20), 10 ** (-3 / 20) / max_ratio)
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    for label, signal in variants:
        path = directory / (label + '.wav')
        with open(path, 'xb', opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
            sf.write(stream, signal * gain, 48000, format='WAV', subtype='PCM_24')
        mapping[label]['render_sha256'] = _digest(path)
    write_json(directory / 'key.json', {'format': _FORMAT, 'cabinets': mapping})
    return {'output': str(directory), 'files': [label + '.wav' for label in mapping],
            'sample_rate': 48000, 'rms_dbfs': round(20 * math.log10(gain), 3),
            'peak_ceiling_dbfs': -3, 'blind': True, 'saved_to_pedal': False,
            'next': 'Listen at a comfortable level. Pick a letter before revealing the key.'}


def reveal_irs(directory):
    """Show the local key after listening. No rating is inferred from a choice."""
    directory = Path(directory).expanduser()
    data = read_json(directory / 'key.json', limit=64 * 1024, label='audition key')
    choices = data.get('cabinets')
    if (data.get('format') != _FORMAT or not isinstance(choices, dict)
            or not 2 <= len(choices) <= 5 or set(choices) != set('ABCDE'[:len(choices)])):
        raise ValueError('Invalid cabinet audition key')
    result, seen = {}, set()
    for label, row in choices.items():
        if not isinstance(row, dict) or not isinstance(row.get('path'), str):
            raise ValueError('Invalid cabinet entry in audition key')
        if row.get('render_sha256') != _digest(directory / (label + '.wav')):
            raise ValueError(f'Audition render {label} has changed')
        path = library_path(row['path'])
        wire, _, _ = _convert_wav(path, 'peak')
        digest = hashlib.sha256(wire).hexdigest()
        if digest != row.get('audio_id'):
            raise ValueError(f'Cabinet {label} has changed since the audition')
        if digest in seen:
            raise ValueError('Duplicate cabinet in audition key')
        seen.add(digest)
        result[label] = {'path': str(path), 'audio_id': digest}
    return result
