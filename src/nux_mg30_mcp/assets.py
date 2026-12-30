"""Read-only asset inspection. Transfer compatibility is deliberately explicit."""
import hashlib
import struct
from pathlib import Path


def inspect_asset(filename: str) -> dict:
    path = Path(filename).expanduser()
    limit = 64 * 1024 * 1024
    with path.open('rb') as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('Asset exceeds inspection limit of 64 MiB')
    result = {'file': str(path), 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest(),
              'device_compatibility': 'unqualified', 'upload_enabled': False}
    if path.suffix.lower() == '.wav':
        if len(raw) < 12 or raw[:4] != b'RIFF' or raw[8:12] != b'WAVE':
            raise ValueError('Expected RIFF/WAVE file')
        end = struct.unpack_from('<I', raw, 4)[0] + 8
        if end > len(raw):
            raise ValueError('Truncated WAV container')
        pos = 12
        fmt = None
        data_bytes = 0
        while pos + 8 <= end:
            tag = raw[pos:pos+4]
            size = struct.unpack_from('<I', raw, pos+4)[0]
            start = pos + 8
            if start + size > end:
                raise ValueError('Truncated WAV chunk')
            if tag == b'fmt ':
                if size < 16:
                    raise ValueError('Truncated WAV format')
                fmt = struct.unpack_from('<HHIIHH', raw, start)
            elif tag == b'data':
                data_bytes += size
            pos = start + size + (size & 1)
        if fmt is None or not data_bytes:
            raise ValueError('WAV has no format or audio data')
        encoding, channels, rate, _byte_rate, align, bits = fmt
        if not channels or not rate or not align or data_bytes % align:
            raise ValueError('Invalid WAV channel/rate/frame alignment')
        frames = data_bytes // align
        result.update(kind='ir', encoding=encoding, channels=channels, sample_rate=rate,
                      bits_per_sample=bits, frames=frames, duration_seconds=frames/rate)
    elif path.suffix.lower() == '.nam':
        from .nam import inspect_nam
        result.update(inspect_nam(raw))
    elif path.suffix.lower() == '.namb':
        from .nam import inspect_namb
        result.update(inspect_namb(raw))
        from .nam_conversion import validate_a2lite_namb
        try:
            result['gen2_container'] = {'valid': True, **validate_a2lite_namb(raw)}
        except ValueError as exc:
            result['gen2_container'] = {'valid': False, 'error': str(exc), 'upload_enabled': False}
    else:
        raise ValueError('Supported inspection formats: .wav, .nam (JSON), .namb')
    return result
