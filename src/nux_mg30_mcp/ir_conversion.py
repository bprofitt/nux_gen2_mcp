"""Native WAV preparation; explicit conversion policy, no original-file changes.

The sample layout and normalization band derive from QuickTone. Resampling and
mono averaging are native policies, not claimed bit-identical to JUCE. The graph
is currently neutral: QuickTone's visual curve generation remains unqualified.
"""
import hashlib
import json
import math
from pathlib import Path


def prepare_ir(source, output, normalization='spectral'):
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    from scipy.fft import rfft
    source, output = Path(source).expanduser(), Path(output).expanduser()
    if source.resolve() == output.resolve():
        raise ValueError('Output must differ from the original asset')
    if normalization not in ('spectral', 'peak', 'none'):
        raise ValueError('Unknown normalization policy')
    if source.suffix.lower() != '.wav' or source.stat().st_size > 64*1024**2:
        raise ValueError('Expected WAV no larger than 64 MiB')
    with sf.SoundFile(source) as stream:
        if stream.format not in ('WAV', 'WAVEX') or stream.channels not in (1, 2):
            raise ValueError('Expected mono or stereo WAV')
        if stream.subtype not in ('PCM_U8', 'PCM_16', 'PCM_24', 'PCM_32', 'FLOAT', 'DOUBLE'):
            raise ValueError('Unsupported WAV encoding')
        rate = stream.samplerate
        if not 8000 <= rate <= 384000:
            raise ValueError('Unsupported source sample rate')
        frames, channels, subtype = len(stream), stream.channels, stream.subtype
        # A bounded prefix includes filter support without loading a long WAV.
        audio = stream.read(min(frames, math.ceil(2048*rate/48000)+512), dtype='float64', always_2d=True)
    if not len(audio) or not np.isfinite(audio).all():
        raise ValueError('Empty or non-finite IR')
    samples = audio.mean(axis=1)
    if rate != 48000:
        gcd = math.gcd(rate, 48000)
        samples = resample_poly(samples, 48000//gcd, rate//gcd)
    samples = np.pad(samples[:2048], (0, max(0, 2048-len(samples))))
    peak = float(np.max(np.abs(samples)))
    if peak == 0:
        raise ValueError('Silent IR cannot be normalized')
    gain = 1.0
    if normalization == 'peak':
        gain = 1/peak
    elif normalization == 'spectral':
        # QuickTone constructs a 2048-tap / 16384-point transform, and examines
        # bins 136..1023 (~398..2997 Hz at 48 kHz).
        magnitudes = np.abs(rfft(samples, n=16384))[136:1024]
        low, high = float(magnitudes.min()), float(magnitudes.max())
        if low <= 1e-12:
            raise ValueError('Spectral null prevents stable normalization; choose peak')
        gain = 1/math.sqrt(low*high)
    samples *= gain
    if not np.isfinite(samples).all() or np.max(np.abs(samples)) > 16:
        raise ValueError('Normalization produced excessive gain; choose peak')
    main = samples[::-1].astype('<f4').tobytes()
    auxiliary = np.full(600, 152, dtype='<u2').tobytes()
    result = {'format': 'mg30-gen2-ir-prepared-v1', 'sample_rate': 48000,
              'samples': 2048, 'encoding': 'reversed-float32-le',
              'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
              'source': {'frames': frames, 'sample_rate': rate, 'channels': channels, 'subtype': subtype},
              'normalization': normalization, 'gain': gain, 'graph': 'neutral-placeholder',
              'conversion_equivalence': 'native-policy; not bit-identical to QuickTone',
              'main_hex': main.hex(), 'auxiliary_hex': auxiliary.hex(),
              'sha256': hashlib.sha256(main+auxiliary).hexdigest()}
    with output.open('x') as stream:
        json.dump(result, stream, indent=2)
    return {k: v for k, v in result.items() if not k.endswith('_hex')}


def load_prepared(path):
    path = Path(path).expanduser()
    if path.stat().st_size > 128*1024:
        raise ValueError('Prepared IR exceeds size limit')
    result = json.loads(path.read_text())
    if result.get('format') != 'mg30-gen2-ir-prepared-v1':
        raise ValueError('Expected native prepared IR')
    main, auxiliary = bytes.fromhex(result['main_hex']), bytes.fromhex(result['auxiliary_hex'])
    if hashlib.sha256(main+auxiliary).hexdigest() != result['sha256']:
        raise ValueError('Prepared IR checksum mismatch')
    return main, auxiliary
