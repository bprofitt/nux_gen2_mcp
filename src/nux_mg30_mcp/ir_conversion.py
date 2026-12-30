"""Native WAV preparation with explicit conversion policies.

The sample layout and normalization band derive from QuickTone. Resampling,
mono averaging and optional display curves use independent approximations.
The default graph remains neutral pending display qualification on hardware.
"""
import hashlib
import math
import re
from pathlib import Path

from .ir import decode_ir_payload, read_ir_json
from .storage import write_json

_NORMALIZATIONS = ('spectral', 'peak', 'none')
_SUBTYPES = ('PCM_U8', 'PCM_16', 'PCM_24', 'PCM_32', 'FLOAT', 'DOUBLE')
_AUXILIARY = (152).to_bytes(2, 'little') * 600
_GRAPHS = {'neutral': 'neutral-placeholder', 'response': 'native-response-v1'}


def _convert_wav(source: Path, normalization: str):
    """Return wire samples, input details and applied gain without creating files."""
    import numpy as np
    import soundfile as sf
    from scipy.fft import rfft
    from scipy.signal import resample_poly
    if normalization not in _NORMALIZATIONS:
        raise ValueError('Unknown normalization policy')
    if source.suffix.lower() != '.wav' or source.stat().st_size > 64*1024**2:
        raise ValueError('Expected WAV no larger than 64 MiB')
    with sf.SoundFile(source) as stream:
        if stream.format not in ('WAV', 'WAVEX') or stream.channels not in (1, 2):
            raise ValueError('Expected mono or stereo WAV')
        if stream.subtype not in _SUBTYPES:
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
        if not math.isfinite(low*high):
            raise ValueError('Spectral normalization overflow; choose peak')
        gain = 1/math.sqrt(low*high)
    samples *= gain
    if not np.isfinite(samples).all() or np.max(np.abs(samples)) > 16:
        raise ValueError('Normalization produced excessive gain; choose peak')
    wire = samples[::-1].astype('<f4')
    if not wire.any():
        raise ValueError('IR is silent after float32 conversion')
    return wire.tobytes(), {'frames': frames, 'sample_rate': rate,
                            'channels': channels, 'subtype': subtype}, gain


def _response_graph(main: bytes) -> bytes:
    """Approximate the reported MG-30 display scale using the final wire taps."""
    import numpy as np

    # A 0.092 Hz bin width gives even the narrowest column (~0.235 Hz)
    # multiple bins. Assign each bin to one half-open log-frequency interval.
    n_fft = 1 << 19
    taps = np.frombuffer(main, '<f4')[::-1].astype(np.float64)
    magnitude = np.abs(np.fft.rfft(taps, n=n_fft))
    edges = np.ceil(np.geomspace(20, 22050, 601) * n_fft / 48000).astype(np.intp)
    peaks = np.maximum.reduceat(magnitude[:edges[-1]], edges[:-1])
    db = 20 * np.log10(np.maximum(peaks / peaks.max(), 1e-3))
    return np.rint((db + 60) * (305 / 60)).astype('<u2').tobytes()


def prepare_ir(source, output, normalization='spectral', graph='neutral'):
    if not isinstance(graph, str) or graph not in _GRAPHS:
        raise ValueError('Unknown IR graph policy')
    source, output = Path(source).expanduser(), Path(output).expanduser()
    if source.resolve() == output.resolve():
        raise ValueError('Output must differ from the original asset')
    main, details, gain = _convert_wav(source, normalization)
    auxiliary = _response_graph(main) if graph == 'response' else _AUXILIARY
    result = {'format': 'mg30-gen2-ir-prepared-v1', 'sample_rate': 48000,
              'samples': 2048, 'encoding': 'reversed-float32-le',
              'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
              'source': details,
              'normalization': normalization, 'gain': gain, 'graph': _GRAPHS[graph],
              'conversion_equivalence': 'native-policy; not bit-identical to QuickTone',
              'main_hex': main.hex(), 'auxiliary_hex': auxiliary.hex(),
              'sha256': hashlib.sha256(main+auxiliary).hexdigest()}
    write_json(output, result)
    return {k: v for k, v in result.items() if not k.endswith('_hex')}


def decode_prepared(result: dict) -> tuple[bytes, bytes]:
    import numpy as np

    if result.get('format') != 'mg30-gen2-ir-prepared-v1':
        raise ValueError('Expected native prepared IR')
    main, auxiliary = decode_ir_payload(result)
    if (result.get('sample_rate') != 48000 or result.get('samples') != 2048
            or result.get('encoding') != 'reversed-float32-le'
            or result.get('graph') not in _GRAPHS.values()):
        raise ValueError('Prepared IR layout or graph metadata mismatch')
    gain = result.get('gain')
    if (result.get('normalization') not in _NORMALIZATIONS or type(gain) not in (int, float)
            or not 0 < gain < math.inf or (result['normalization'] == 'none' and gain != 1)):
        raise ValueError('Invalid prepared IR normalization or gain')
    source = result.get('source')
    digest = result.get('source_sha256')
    if (not isinstance(digest, str) or not re.fullmatch('[a-fA-F0-9]{64}', digest)
            or not isinstance(source, dict) or source.get('subtype') not in _SUBTYPES
            or type(source.get('frames')) is not int or source['frames'] < 1
            or type(source.get('channels')) is not int or source['channels'] not in (1, 2)
            or type(source.get('sample_rate')) is not int or not 8000 <= source['sample_rate'] <= 384000):
        raise ValueError('Invalid prepared IR source metadata')
    samples = np.frombuffer(main, '<f4')
    if not np.isfinite(samples).all() or np.max(np.abs(samples)) > 16 or not samples.any():
        raise ValueError('Prepared IR requires non-silent, finite samples with magnitude <=16')
    expected = _AUXILIARY if result['graph'] == _GRAPHS['neutral'] else _response_graph(main)
    if auxiliary != expected:
        raise ValueError('Prepared IR graph does not match the audio and graph policy')
    return main, auxiliary


def load_prepared(path):
    return decode_prepared(read_ir_json(path))
