"""GEN2 NAM inspection and read-only slot metadata. Model loading is disabled."""
import json
import math
import struct

from .protocol import HEADER

LITE_KERNELS = [6]*14 + [15, 15] + [6]*7
LITE_DILATIONS = [1, 3, 7, 17, 41, 101, 239, 1, 3, 7, 17, 41,
                  101, 239, 1, 13, 1, 3, 7, 17, 41, 101, 239]
_FLOAT32_MAX = float.fromhex('0x1.fffffep+127')


def _require_model(value):
    if isinstance(value, dict):
        return value
    raise ValueError('NAM JSON must be an object')


def parse_nam(raw: bytes) -> dict:
    """Parse once with the same numeric and object rules for inspection and conversion."""
    def number(token):
        value = float(token)
        if not math.isfinite(value):
            raise ValueError('NAM numbers must be finite')
        return value

    def unique_fields(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError('Duplicate NAM JSON field')
        return obj

    try:
        model = json.loads(raw, parse_float=number, parse_constant=number,
                           object_pairs_hook=unique_fields)
    except RecursionError as exc:
        raise ValueError('NAM JSON nesting exceeds parser limit') from exc
    return _require_model(model)


def _object(value):
    return value if isinstance(value, dict) else {}


def _children(model):
    children = _object(model.get('config')).get('submodels')
    return children if isinstance(children, list) else []


def select_model(model, submodel):
    _require_model(model)
    if type(submodel) is not int or submodel < 0:
        raise ValueError('Submodel index must be a non-negative integer')
    if model.get('architecture') == 'SlimmableContainer':
        children = _children(model)
        if not children:
            raise ValueError('Expected a non-empty config.submodels array')
        if submodel >= len(children):
            raise ValueError('Submodel index out of range')
        model = _object(children[submodel]).get('model')
        if not isinstance(model, dict):
            raise ValueError('Expected a submodel with a model object')
    elif submodel:
        raise ValueError('Plain models only have submodel 0')
    return model


def _conversion_errors(model, layers, layer):
    """Additional checks for the one topology supported by the offline converter."""
    errors = []
    config = model['config']
    if len(layers) != 1 or layer['channels'] != 3:
        errors.append('GEN2 preparation requires one A2-Lite layer array, 3 channels')
    if model.get('sample_rate') != 48000:
        errors.append('GEN2 preparation requires a 48000 Hz model')
    if not isinstance(model.get('version'), str) or not model['version']:
        errors.append('A model version string is required')
    mono = (config.get('in_channels', 1), layer.get('input_size'), layer.get('condition_size'))
    if (config.get('head') is not None or 'condition_dsp' in config
            or any(type(n) is not int or n != 1 for n in mono)):
        errors.append('Expected mono input, condition size 1, no global head or condition DSP')
    groups = (layer.get('groups_input', 1), layer.get('groups_input_mixin', 1),
              layer['layer1x1'].get('groups'), layer['head1x1'].get('groups'))
    output = layer['head1x1'].get('out_channels')
    if (any(type(n) is not int or n != 1 for n in groups)
            or type(output) is not int or not 1 <= output <= 65535):
        errors.append('Expected ungrouped layers and a head1x1 channel count')
    gating = layer.get('gating_mode', 'none')
    if (layer.get('gated', False) is not False
            or gating not in ('none', ['none'] * len(LITE_DILATIONS))):
        errors.append('Gating is not supported')
    for key, film in layer.items():
        if not str(key).endswith('_film') or film is False:
            continue
        if not isinstance(film, dict) or film.get('active') is not False or film.get('groups', 1) != 1:
            errors.append('Active FiLM or unsupported grouping')
            break
    return errors


def _report(errors, expected=None, extra=()):
    return {'constraint_errors': errors, 'known_constraints_pass': not errors,
            'expected_weight_count': expected, 'upload_enabled': False,
            'offline_conversion_candidate': not errors and not extra,
            'offline_conversion_errors': [*errors, *extra],
            'device_compatibility': 'unqualified',
            'qualification': 'Static checks only. Offline conversion requires independent NAMB validation.'}


def inspect_model_constraints(model, submodel=0):
    """Separate necessary lite-family checks from offline A2-Lite preflight.

    VA b24470 selects config.layers[0]. VA b23840 validates its kernel/dilation
    pattern, head and activation. Additional device-side limits remain unknown.
    """
    try:
        model = select_model(model, submodel)
    except ValueError as exc:
        return _report([str(exc)])
    errors = []
    if model.get('architecture') != 'WaveNet':
        errors.append('QuickTone lite parser requires WaveNet or a WaveNet submodel')
    layers = _object(model.get('config')).get('layers')
    if not isinstance(layers, list) or not layers or not isinstance(layers[0], dict):
        return _report([*errors, 'Expected config.layers with a layer object'])
    layer = layers[0]
    # The required kernel sequence is nonuniform, so scalar kernel_size cannot match.
    for field, pattern in (('kernel_sizes', LITE_KERNELS), ('dilations', LITE_DILATIONS)):
        values = layer.get(field)
        if values != pattern or any(type(value) is not int for value in values):
            errors.append(f'{field} pattern differs from QuickTone lite family')
    head = _object(layer.get('head'))
    if (type(head.get('kernel_size')) is not int or head['kernel_size'] != 16
            or type(head.get('out_channels')) is not int
            or head['out_channels'] != 1 or head.get('bias') is not True):
        errors.append('Head requires kernel_size=16, out_channels=1, bias=true')
    if _object(layer.get('layer1x1')).get('active') is not True:
        errors.append('layer1x1.active must be true')
    if _object(layer.get('head1x1')).get('active') is not False:
        errors.append('head1x1.active must be false')
    activations = layer.get('activation')
    if isinstance(activations, list):
        if len(activations) != len(LITE_DILATIONS):
            errors.append('Expected one activation per dilation')
    else:
        activations = [activations]
    if any(not isinstance(a, dict) or a.get('type') != 'LeakyReLU'
           or a.get('negative_slope') != 0.01 for a in activations):
        errors.append('Activation must be qualified LeakyReLU(0.01) object(s)')
    channels = layer.get('channels')
    if type(channels) is not int or not 1 <= channels <= 128:
        errors.append('Channels outside recovered parser range 1..128')
        expected = None
    else:
        expected = 179*channels*channels + 86*channels + 2
    bottleneck = layer.get('bottleneck', channels)
    if type(bottleneck) is not int or bottleneck != channels:
        errors.append('bottleneck must equal channels')
    weights = model.get('weights')
    if expected is not None and (not isinstance(weights, list) or len(weights) != expected):
        errors.append(f'Weight count must equal {expected}')
    elif expected is not None and any(type(w) not in (int, float)
                                      or not -_FLOAT32_MAX <= w <= _FLOAT32_MAX for w in weights):
        errors.append('Weights must be finite numbers in float32 range')
    return _report(errors, expected, _conversion_errors(model, layers, layer) if not errors else ())


def inspect_nam(raw: bytes) -> dict:
    """Summarize each container child without returning its weight arrays."""
    model = parse_nam(raw)
    weights = model.get('weights')
    result = {'kind': 'nam', 'architecture': model.get('architecture'),
              'version': model.get('version'), 'sample_rate': model.get('sample_rate'),
              'weight_count': len(weights) if isinstance(weights, list) else None,
              'gen2_constraints': inspect_model_constraints(model)}
    if model.get('architecture') != 'SlimmableContainer':
        result['config'] = model.get('config')
        return result

    summaries, candidates = [], []
    for index, entry in enumerate(_children(model)):
        child = _object(_object(entry).get('model'))
        weights = child.get('weights')
        layers = _object(child.get('config')).get('layers')
        layer = _object(layers[0]) if isinstance(layers, list) and layers else {}
        checks = inspect_model_constraints(model, index) if index else result['gen2_constraints']
        if checks['offline_conversion_candidate']:
            candidates.append(index)
        summaries.append({
            'index': index, 'max_value': _object(entry).get('max_value'),
            'name': _object(child.get('metadata')).get('name'),
            'architecture': child.get('architecture'), 'channels': layer.get('channels'),
            'sample_rate': child.get('sample_rate'),
            'weight_count': len(weights) if isinstance(weights, list) else None,
            'offline_conversion_candidate': checks['offline_conversion_candidate'],
            'offline_conversion_errors': checks['offline_conversion_errors'],
            'upload_enabled': False,
        })
    result.update(submodel_count=len(summaries), submodels=summaries,
                  offline_conversion_candidates=candidates)
    return result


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
    prefix = HEADER + [0x58, 2] + address
    reply = transport.query(HEADER + [0x58, 0] + pack_bits(request), lambda d: d[:8] == prefix)
    if reply[:8] != prefix:
        raise ValueError('Unexpected NAM metadata reply')
    raw = unpack_bits(reply[5:], 140)
    if raw[:3] != request[:3] or struct.unpack_from('<I', raw, 8)[0] != 128:
        raise ValueError('Unexpected NAM metadata header')
    return {'slot': slot, 'name': raw[12:44].split(b'\0', 1)[0].decode('utf-8', errors='replace'),
            'raw_hex': raw.hex(), 'upload_enabled': False}


def inspect_namb(raw):
    """Inspect recovered header fields without declaring device compatibility.

    VA b250c0 accepts version 1 and infers channels from a lite-family weight
    count. Full offline A2-Lite validation is a separate check.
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
            'qualification': 'Header fields only. Full offline checks are reported separately.'}
