"""Read-only comparison of all GEN2 preset parts, including unmapped bits."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from . import protocol as P
from .storage import read_json


def _load(source, preset):
    path = Path(source).expanduser()
    if path.suffix.casefold() == '.mg30patch':
        from .quicktone_patch import read_quicktone_parts
        return read_quicktone_parts(path, preset)
    data = read_json(path, limit=4 * 1024 * 1024, label='preset')
    program = None if preset is None else P.preset_program(preset)
    if 'parts' in data:
        if data.get('identity') != {'model': 'MG-30', 'firmware': 'v6.0.5'}:
            raise ValueError('Expected an original GEN2 v6.0.5 export')
        parts = data['parts']
        P.validate_preset(parts, program=program)
        return parts
    if data.get('format') == 'mg30-gen2-tone-v1':
        from .tone_archive import read_tone_parts
        parts = read_tone_parts(data)
        P.validate_preset(parts, P.CMD_PRESET, program)
        return parts
    if program is None:
        if len(data) != 1:
            raise ValueError('Select a preset for a multi-slot backup')
        program = P.preset_program(next(iter(data)))
    label = P.preset_name(program)
    if label not in data:
        raise ValueError(f'{label} not found in preset backup')
    parts = data[label]
    P.validate_preset(parts, P.CMD_PRESET, program)
    return parts


def _setting(device, part, key):
    number, enabled = P.get_block_switch(part, key)
    return {'model': device.model_name(key, number), 'number': number, 'on': enabled}


def _part_changes(device, left, right):
    changed = {'part': left[6]}
    # Remove only the fields we report. High bits and unused bytes must still
    # appear as unmapped changes even if the visible labels are identical.
    covered = {}
    for field, read, slots in (('name', P.get_name, P.NAME_SLOTS), ('chain', P.get_chain, P.CHAIN_SLOTS)):
        a, b = read(left), read(right)
        if a != b:
            changed[field] = {'before': a, 'after': b}
            covered.update({slot: P.get_slot(right, slot) for slot in slots})
    blocks = {}
    for index, key in enumerate(P.BLOCK_ORDER):
        before, after = _setting(device, left, key), _setting(device, right, key)
        if before != after:
            covered[index] = P.get_slot(right, index)
        knobs = []
        labels_a = device.labels_for(key, before['number'])
        labels_b = device.labels_for(key, after['number'])
        for i, slot in enumerate(P.KNOB_SLOTS[key]):
            a, b = P.get_slot(left, slot), P.get_slot(right, slot)
            if a != b:
                knobs.append({'index': i+1, 'before': a, 'after': b,
                              'before_label': labels_a[i] if i < len(labels_a) else None,
                              'after_label': labels_b[i] if i < len(labels_b) else None})
                covered[slot] = b
        if before != after or knobs:
            blocks[key] = {'before': before, 'after': after, 'raw_controls': knobs}
    if blocks:
        changed['blocks'] = blocks
    remainder = P.set_slots(left, covered)[7:]
    changed['unmapped_payload_offsets'] = [i for i, (a, b) in enumerate(zip(remainder, right[7:])) if a != b]
    return changed


def compare_parts(device, before, after):
    """Compare payloads only. Different source addresses are reported separately."""
    P.validate_preset(before)
    P.validate_preset(after)
    changes = [_part_changes(device, a, b) for a, b in zip(before, after) if a[7:] != b[7:]]
    return {'before': P.preset_name(before[0][5]), 'after': P.preset_name(after[0][5]),
            'preset_payloads_equal': not changes, 'changes': changes,
            'scope': 'Three preset payloads only. Control values are raw. External IR and NAM audio excluded.'}


def diff_presets(device, before, after, before_preset=None, after_preset=None):
    """Compare validated local sources without opening the MIDI device."""
    return compare_parts(device, _load(before, before_preset), _load(after, after_preset))


def _position_and_parts(device):
    program = device.refresh_position()
    field = device.scene
    parts = device.read_preset(P.CMD_CURRENT, program)
    P.validate_preset(parts, P.CMD_CURRENT, program)
    if device.refresh_position() != program or device.scene != field:
        raise RuntimeError('Position changed during snapshot. Repeat with a stable pedal before and after.')
    return field, parts


def observe_scene(device, seconds=10, ready=None):
    """Bracket one manual action with stable position and edit-buffer reads."""
    if type(seconds) not in (int, float) or not 1 <= seconds <= 45:
        raise ValueError('Choose an observation window of 1..45 seconds')
    with device.lock:
        device.ensure_gen2()
        first, before = _position_and_parts(device)
        if ready:
            ready()
        events = device.transport.collect(seconds)
        last, after = _position_and_parts(device)
    kinds = Counter(message.type for _, message in events)
    controls = Counter(str(m.control) for _, m in events if m.type == 'control_change')
    cc80 = Counter(str(m.value) for _, m in events if m.type == 'control_change' and m.control == 80)
    same_program = before[0][5] == after[0][5] and kinds['program_change'] == 0
    return {'seconds': seconds, 'scene_field_before': first, 'scene_field_after': last,
            'program_change_observed': not same_program, 'messages': dict(kinds),
            'received_cc_counts': dict(controls), 'received_cc80_values': dict(cc80),
            'comparison': compare_parts(device, before, after),
            'interpretation': ('Program change confounds scene comparison.' if not same_program else
                               'Observation only. One transition cannot establish a scene-to-part mapping.')}
