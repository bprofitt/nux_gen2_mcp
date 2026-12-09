"""Offline A2-Lite preparation using the upstream nam2namb converter.

Container layout: tone-3000/nam-binary-loader, format version 1 (MIT).
Conversion does not qualify MG-30 model loading and never opens MIDI.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import zlib

from .nam import LITE_DILATIONS, LITE_KERNELS, inspect_model_constraints


def validate_a2lite_namb(raw):
    """Validate the container, CRC and complete supported A2-Lite shape."""
    if len(raw) < 88:
        raise ValueError('Truncated NAMB container')
    magic, version, flags, size, offset, count, block_size, crc, reserved = struct.unpack_from('<IHH6I', raw)
    if magic != 0x4E414D42 or version != 1 or flags or reserved:
        raise ValueError('Unsupported NAMB header')
    if size != len(raw) or offset % 4 or offset < 80+block_size or offset+count*4 != size:
        raise ValueError('Invalid NAMB section bounds')
    if zlib.crc32(raw[:24]+raw[28:]) != crc:
        raise ValueError('NAMB CRC mismatch')
    if count != 1871:
        raise ValueError('GEN2 preparation requires A2-Lite with 1871 weights')
    rate = struct.unpack_from('<d', raw, 36)[0]
    if rate != 48000:
        raise ValueError('GEN2 preparation requires a 48000 Hz model')
    arch, unused, config_size = struct.unpack_from('<BBH', raw, 80)
    if arch != 3 or unused or config_size+4 != block_size:
        raise ValueError('Invalid WaveNet model block')
    config = raw[84:80+block_size]
    # One input, no global head, one layer array, no condition DSP.
    if config[:4] != bytes([1, 0, 1, 0]):
        raise ValueError('Unsupported WaveNet topology')
    pos = 4

    def take(fmt):
        nonlocal pos
        length = struct.calcsize(fmt)
        if pos+length > len(config):
            raise ValueError('Truncated WaveNet configuration')
        result = struct.unpack_from(fmt, config, pos)
        pos += length
        return result

    if take('<6H2B2H') != (1, 1, 1, 3, 3, 16, 1, 23, 1, 1):
        raise ValueError('Unsupported A2-Lite layer shape')
    if take('<BHB') != (1, 1, 0):
        raise ValueError('Unsupported layer1x1')
    active, out_channels, groups, pad = take('<BHHB')
    if active or groups != 1 or pad:
        raise ValueError('Unsupported head1x1')
    for _ in range(8):
        active_shift, groups = take('<HH')
        if active_shift & 1 or active_shift & ~3 or groups != 1:
            raise ValueError('Active FiLM or unsupported grouping')
    if list(take('<23i')) != LITE_DILATIONS or list(take('<23H')) != LITE_KERNELS:
        raise ValueError('Unsupported dilation/kernel pattern')
    for _ in range(23):
        if take('<BB') != (4, 1) or not math.isclose(take('<f')[0], .01, rel_tol=1e-6):
            raise ValueError('Expected LeakyReLU(0.01)')
    if any(take('<23B')):
        raise ValueError('Gating is not supported')
    for _ in range(23):
        if take('<BB') != (0, 0):
            raise ValueError('Unsupported secondary activation')
    if pos != len(config):
        raise ValueError('Unexpected trailing model configuration')
    if not all(math.isfinite(v[0]) for v in struct.iter_unpack('<f', raw[offset:])):
        raise ValueError('Non-finite model weights')
    return {'format': 'namb-v1', 'architecture': 'A2-Lite', 'channels': 3,
            'sample_rate': rate, 'weight_count': count, 'weights_offset': offset,
            'crc_verified': True, 'upload_enabled': False,
            'device_compatibility': 'hardware loading unqualified'}


def convert_nam(source, output, submodel=0):
    """Convert via installed nam2namb, verify independently, create output only.

    Set MG30_NAM2NAMB to the trusted upstream executable, or install it on PATH.
    The selected model is copied to a temporary file; originals remain intact.
    """
    path = Path(source).expanduser()
    if path.stat().st_size > 64*1024*1024:
        raise ValueError('NAM exceeds 64 MiB limit')
    raw_source = path.read_bytes()
    model = json.loads(raw_source)
    checks = inspect_model_constraints(model, submodel)
    if checks['constraint_errors']:
        raise ValueError('; '.join(checks['constraint_errors']))
    if model['architecture'] == 'SlimmableContainer':
        model = model['config']['submodels'][submodel]['model']
    if len(model['config']['layers']) != 1 or model['config']['layers'][0]['channels'] != 3:
        raise ValueError('GEN2 preparation requires one A2-Lite layer array, 3 channels')
    if model.get('sample_rate') != 48000:
        raise ValueError('GEN2 preparation requires a 48000 Hz model')
    destination = Path(output).expanduser()
    if destination.exists():
        raise FileExistsError(destination)
    converter = shutil.which(os.environ.get('MG30_NAM2NAMB', 'nam2namb'))
    if not converter:
        raise RuntimeError('Install upstream nam2namb or set MG30_NAM2NAMB; see docs/ASSETS.md')
    with tempfile.TemporaryDirectory(prefix='mg30-nam-') as directory:
        selected = Path(directory)/'selected.nam'
        converted = Path(directory)/'converted.namb'
        selected.write_text(json.dumps(model))
        run = subprocess.run([converter, str(selected), str(converted)],
                             capture_output=True, text=True, timeout=60)
        if run.returncode:
            raise ValueError('nam2namb failed: '+run.stderr[-2000:])
        raw = converted.read_bytes()
    result = validate_a2lite_namb(raw)
    expected = struct.pack('<1871f', *model['weights'])
    if raw[result['weights_offset']:] != expected:
        raise ValueError('Converter changed selected model weights')
    with destination.open('xb') as stream:
        stream.write(raw)
    return {**result, 'output': str(destination), 'sha256': hashlib.sha256(raw).hexdigest(),
            'source_sha256': hashlib.sha256(raw_source).hexdigest()}
