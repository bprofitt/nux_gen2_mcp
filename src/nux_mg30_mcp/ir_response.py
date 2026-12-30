"""Offline transfer function of the native 2048-tap IR, independent of the UI graph."""
import math
import os
from pathlib import Path

from .ir import decode_ir_backup, read_ir_json
from .ir_conversion import _convert_wav, decode_prepared

_RATE = 48000
_FLOOR_DB = -180


def _read_samples(path: Path, preset=None):
    import numpy as np

    if preset is not None and path.suffix.casefold() != '.mg30patch':
        raise ValueError('The preset filter only applies to QuickTone .mg30patch files')
    if path.suffix.casefold() == '.mg30patch':
        from .quicktone_patch import read_quicktone_audio
        main = read_quicktone_audio(path, preset)
        kind, normalization = 'quicktone', 'unknown'
    elif path.suffix.casefold() == '.wav':
        main, _, _ = _convert_wav(path, 'none')
        kind, normalization = 'wav', 'none'
    else:
        record = read_ir_json(path)
        if record.get('format') == 'mg30-gen2-tone-v1':
            from .tone_archive import read_tone_audio
            main = read_tone_audio(record)
            kind, normalization = 'tone', 'unknown'
        elif record.get('format') == 'mg30-gen2-collection-audio-v1':
            from .collection import decode_collection
            main = decode_collection(record)
            kind, normalization = 'collection', 'unknown'
        elif record.get('format') == 'mg30-gen2-ir-raw-v1':
            main, _, metadata = decode_ir_backup(record)
            if metadata['status'] != 1:
                raise ValueError('Cannot analyze an empty IR slot')
            kind, normalization = 'backup', 'unknown'
        else:
            main, _ = decode_prepared(record)
            kind, normalization = 'prepared', record['normalization']

    # Undo the wire reversal and promote to double before evaluating the FIR.
    samples = np.frombuffer(main, '<f4')[::-1].astype(float)
    if not np.isfinite(samples).all() or not samples.any():
        raise ValueError('IR response requires finite, non-silent samples')
    return samples, kind, normalization


def _response(samples, count):
    import numpy as np
    from scipy.signal import freqz

    hz = np.geomspace(20, 20000, count)
    _, response = freqz(samples, worN=hz, fs=_RATE)
    db = 20 * np.log10(np.maximum(np.abs(response), 10 ** (_FLOOR_DB / 20)))
    return hz, db


def _svg(hz, db, kind):
    """Render a self-contained logarithmic plot without sending paths to the SVG."""
    # Pad the scale so even a flat impulse is visible between the plot borders.
    step = max(5, math.ceil((db.max() - db.min()) / 30) * 5)
    low = math.floor((db.min() - 2) / step) * step
    high = math.ceil((db.max() + 2) / step) * step

    def x(freq):
        return 84 + 272 * math.log10(freq / 20)

    def y(level):
        return 100 + 312 * (high - level) / (high - low)

    lines = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="494" viewBox="0 0 960 494">',
        '<title>IR frequency response</title>',
        '<desc>Magnitude in dB relative to a unit impulse, from 20 Hz to 20 kHz.</desc>',
        '<rect width="960" height="494" fill="#101d2b"/>',
        '<g font-family="sans-serif" fill="#c6d7e5" font-size="14">',
        '<text x="46" y="44" font-size="25" fill="#ffffff">IR frequency response</text>',
        f'<text x="46" y="72">{kind.upper()}  ·  2048 taps at 48 kHz  ·  dB relative to a unit impulse</text>',
    ]
    for freq in (20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000):
        label = f'{freq // 1000}k' if freq >= 1000 else str(freq)
        lines.append(f'<path d="M{x(freq):.2f},100v312" stroke="#30455b"/>')
        lines.append(f'<text x="{x(freq):.2f}" y="438" text-anchor="middle">{label}</text>')
    for level in range(low, high + 1, step):
        color = '#829bb3' if level == 0 else '#30455b'
        lines.append(f'<path d="M84,{y(level):.2f}h816" stroke="{color}"/>')
        lines.append(f'<text x="70" y="{y(level)+5:.2f}" text-anchor="end">{level}</text>')
    coords = ' '.join(f'{x(freq):.2f},{y(level):.2f}' for freq, level in zip(hz, db))
    lines.extend([
        '<text x="492" y="474" text-anchor="middle">Frequency (Hz)</text>',
        ('<polyline fill="none" stroke="#50e5ba" stroke-width="2" stroke-linejoin="round"'
        f' points="{coords}"/>'),
        '</g></svg>',
    ])
    return '\n'.join(lines)


def analyze_ir(path, output=None, points=120, preset=None) -> dict:
    """Analyze the native FIR in a WAV, prepared file, backup or occupied patch cabinet.

    WAV input uses the conversion pipeline without normalization. A prepared
    file reports the actual gain baked into its samples. No MIDI is accessed.
    """
    if type(points) is not int or not 8 <= points <= 2048:
        raise ValueError('IR response points must be an integer from 8 to 2048')
    samples, kind, normalization = _read_samples(Path(path).expanduser(), preset)
    hz, db = _response(samples, points)
    peak = int(db.argmax())
    result = {
        'source_format': kind, 'normalization': normalization,
        'sample_rate': _RATE, 'samples': len(samples),
        'reference': 'unit impulse', 'floor_db': _FLOOR_DB,
        'frequencies_hz': hz.round(6).tolist(), 'magnitude_db': db.round(6).tolist(),
        'sampled_peak': {'hz': round(float(hz[peak]), 6), 'db': round(float(db[peak]), 6)},
    }
    if output:
        target = Path(output).expanduser()
        if target.suffix.casefold() != '.svg':
            raise ValueError('IR response output must be an SVG file')
        # Render a detailed trace even when the caller requests a compact JSON result.
        chart = _svg(*_response(samples, 2048), kind)
        with open(target, 'x', encoding='utf-8', opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
            stream.write(chart)
        result['output_svg'] = str(target)
    return result
