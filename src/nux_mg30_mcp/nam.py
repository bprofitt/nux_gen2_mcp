"""GEN2 NAM metadata reads. Model writes/conversion remain unqualified."""
import math
import struct
from .protocol import HEADER

LITE_KERNELS = [6]*14 + [15, 15] + [6]*7
LITE_DILATIONS = [1, 3, 7, 17, 41, 101, 239, 1, 3, 7, 17, 41,
                  101, 239, 1, 13, 1, 3, 7, 17, 41, 101, 239]


def inspect_model_constraints(model, submodel=0):
    """Report source-derived necessary constraints, never upload readiness.

    VA b24470 selects config.layers[0]; b23840 validates its kernel/dilation
    pattern, head and activation. Additional device-side limits remain unknown.
    """
    errors = []
    architecture = model.get('architecture')
    if architecture == 'SlimmableContainer':
        children = model.get('config', {}).get('submodels', [])
        if type(submodel) is not int or not 0 <= submodel < len(children):
            return {'constraint_errors': ['Submodel index out of range'], 'upload_enabled': False}
        model = children[submodel].get('model', {})
        architecture = model.get('architecture')
    elif submodel != 0:
        errors.append('Plain models only have submodel 0')
    if architecture != 'WaveNet':
        errors.append('QuickTone lite parser requires WaveNet or a WaveNet submodel')
    layers = model.get('config', {}).get('layers', [])
    if not isinstance(layers, list) or not layers or not isinstance(layers[0], dict):
        errors.append('Expected config.layers with a layer object')
        layer = {}
    else:
        layer = layers[0]
    kernels = layer.get('kernel_sizes')
    if kernels is None and 'kernel_size' in layer:
        kernels = [layer['kernel_size']] * len(layer.get('dilations', []))
    if kernels != LITE_KERNELS:
        errors.append('Kernel pattern differs from QuickTone lite family')
    if layer.get('dilations') != LITE_DILATIONS:
        errors.append('Dilation pattern differs from QuickTone lite family')
    head = layer.get('head', {})
    if head.get('kernel_size') != 16 or head.get('out_channels') != 1 or head.get('bias') is not True:
        errors.append('Head requires kernel_size=16, out_channels=1, bias=true')
    if layer.get('layer1x1', {}).get('active') is not True:
        errors.append('layer1x1.active must be true')
    if layer.get('head1x1', {}).get('active') is not False:
        errors.append('head1x1.active must be false')
    activations = layer.get('activation')
    activations = activations if isinstance(activations, list) else [activations]
    if not activations or any(not isinstance(a, dict) or a.get('type') != 'LeakyReLU'
                             or a.get('negative_slope') != 0.01 for a in activations):
        errors.append('Activation must be qualified LeakyReLU(0.01) object(s)')
    channels = layer.get('channels')
    if type(channels) is not int or not 1 <= channels <= 128:
        errors.append('Channels outside recovered parser range 1..128')
        expected = None
    else:
        expected = 179*channels*channels + 86*channels + 2
    if layer.get('bottleneck', channels) != channels:
        errors.append('bottleneck must equal channels')
    weights = model.get('weights')
    if not isinstance(weights, list) or len(weights) != expected:
        errors.append(f'Weight count must equal {expected}')
    elif any(type(w) not in (int, float) or not math.isfinite(w) for w in weights):
        errors.append('Weights must be finite numbers')
    return {'constraint_errors': errors, 'known_constraints_pass': not errors,
            'expected_weight_count': expected, 'upload_enabled': False,
            'device_compatibility': 'unqualified',
            'qualification': 'necessary static constraints; conversion and hardware loading unqualified'}


def pack_bits(raw):
    value = int.from_bytes(raw, 'little')
    return [(value >> (7*i)) & 127 for i in range((len(raw)*8+6)//7)]


def unpack_bits(data, size):
    if len(data) != (size*8+6)//7 or any(type(b) is not int or not 0 <= b < 128 for b in data):
        raise ValueError('Invalid packed asset length or byte')
    value = sum(b << (7*i) for i, b in enumerate(data))
    if value >> (size*8):
        raise ValueError('Nonzero asset padding')
    return value.to_bytes(size, 'little')


def slot_info(transport, slot):
    if type(slot) is not int or not 0 <= slot < 10:
        raise ValueError('NAM slot must be 0..9')
    # QuickTone VA 4ae920: zero-initialized 148-byte request, type 0,
    # slot in byte 1, subcommand 4. GEN2 replies with 140 decoded bytes.
    request = bytes([0, slot, 4]) + bytes(145)
    address = pack_bits(request)[:3]
    reply = transport.query(HEADER + [0x58, 0] + pack_bits(request),
                            lambda d: d[:8] == HEADER + [0x58, 2] + address)
    raw = unpack_bits(reply[5:], 140)
    if raw[:3] != request[:3] or struct.unpack_from('<I', raw, 8)[0] != 128:
        raise ValueError('Unexpected NAM metadata header')
    return {'slot': slot, 'name': raw[12:44].split(b'\0', 1)[0].decode('utf-8', errors='replace'),
            'raw_hex': raw.hex(), 'upload_enabled': False}


def inspect_namb(raw):
    """Inspect recovered header fields without declaring device compatibility.

    VA b250c0 accepts version 1 and infers channels from a lite-family weight
    count. Header magic and conversion semantics are not yet qualified.
    """
    if len(raw) < 32:
        raise ValueError('Truncated NAMB header')
    version = struct.unpack_from('<H', raw, 4)[0]
    offset, count = struct.unpack_from('<II', raw, 12)
    if version != 1:
        raise ValueError(f'Unsupported NAMB header version {version}')
    channels = next((c for c in range(1, 129) if 179*c*c+86*c+2 == count), None)
    if channels is None:
        raise ValueError('Weight count does not match QuickTone lite-family formula')
    if offset < 32 or offset+4*count > len(raw):
        raise ValueError('NAMB weights out of bounds')
    if not all(math.isfinite(x[0]) for x in struct.iter_unpack('<f', raw[offset:offset+4*count])):
        raise ValueError('Non-finite NAM weights')
    return {'kind': 'namb', 'version': version, 'weight_count': count,
            'channels_inferred': channels, 'weights_offset': offset,
            'device_compatibility': 'unqualified', 'upload_enabled': False,
            'qualification': 'header fields only; magic and conversion not qualified'}
