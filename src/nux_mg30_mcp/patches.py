"""Plan tone edits without MIDI. The same validation precedes live execution."""
from __future__ import annotations

import math
from pathlib import Path

from . import protocol as P
from .device import MG30, SELECTOR_LABELS
from .storage import read_json, write_json


def read_patch(filename):
    return read_json(filename, limit=1024 * 1024, label='patch')


def catalogue(device, block='', query=''):
    """Only controller mappings belong here. Resource display IDs are not wire IDs."""
    keys = [device.block(block)[0]] if block else P.BLOCK_ORDER
    rows = []
    for key in keys:
        for name, number in device.models(key).items():
            if query.casefold() not in name.casefold():
                continue
            labels = device.labels_for(key, number)
            rows.append({'block': key, 'model': name, 'number': number,
                         'knobs': [s for s in labels if s not in SELECTOR_LABELS and s not in ('', '-')],
                         'disabled_selectors': [s for s in labels if s in SELECTOR_LABELS]})
    return {'source': 'Configured controller map (defaults to the V5 catalogue)',
            'gen2_hardware_coverage': 'partial', 'models': rows}


def knob_value(value):
    if (type(value) not in (int, float) or not 0 <= value <= 100
            or not math.isfinite(value)):
        raise ValueError('Knob value must be a finite number in 0..100')
    return round(value)


def plan_patch(device, patch, *, use_current=False):
    """Produce canonical edits and a list of explicitly unsupported selectors.

    A partial proposal is for review only. Never apply it implicitly.
    """
    if not isinstance(patch, dict) or set(patch) - {'blocks', '_note'}:
        raise ValueError('Expected blocks and optional _note only')
    if '_note' in patch and not isinstance(patch['_note'], str):
        raise ValueError('_note must be text')
    blocks = patch.get('blocks')
    if not isinstance(blocks, dict):
        raise ValueError('blocks must be an object')
    staged = MG30(device.map)
    if use_current:
        staged.live = dict(device.live)
    canonical, omitted, actions = {}, [], []
    for block, spec in blocks.items():
        key, mapping = staged.block(block)
        if key in canonical:
            raise ValueError(f'Duplicate block or alias: {key}')
        if not isinstance(spec, dict) or set(spec) - {'model', 'on', 'knobs'}:
            raise ValueError(f'Unsupported patch fields for {block}')
        if 'on' in spec and not isinstance(spec['on'], bool):
            raise ValueError('on must be a boolean')
        out = canonical[key] = {}
        if 'model' in spec:
            n = staged.resolve_model(key, spec['model'])
            staged.live[mapping['switch_cc']] = n
            out.update(model=staged.model_name(key, n), on=spec.get('on', True))
            actions.append(('set_model', (key, n, out['on'])))
        elif 'on' in spec:
            out['on'] = spec['on']
            actions.append(('set_block', (key, spec['on'])))
        knobs = spec.get('knobs', {})
        if not isinstance(knobs, dict):
            raise ValueError('knobs must be an object')
        switch = staged.live.get(mapping['switch_cc'])
        if knobs and (switch is None or switch & P.MODEL_MASK not in staged.models(key).values()):
            raise ValueError(f'Specify a known model for {key} to validate its knobs')
        seen = set()
        for knob, value in knobs.items():
            _, index, cc, label = staged.knob_cc(key, knob)
            if index > len(staged.labels_for(key)) or label in ('', '-'):
                raise ValueError(f'Unmapped control: {key}.{knob}')
            if cc in seen:
                raise ValueError(f'Duplicate knob or alias: {key}.{label}')
            seen.add(cc)
            v = knob_value(value)
            if label in SELECTOR_LABELS:
                omitted.append({'block': key, 'knob': label, 'value': value,
                                'reason': 'GEN2 selector write is unqualified'})
                continue
            out.setdefault('knobs', {})[label] = v
            actions.append(('set_knob', (key, label, v)))
    return {'applicable': not omitted, 'omitted': omitted, 'action_count': len(actions),
            'proposed_patch': {'blocks': canonical}}, actions


def preview_patch(device, patch, output=None):
    report, _ = plan_patch(device, patch)
    if output:
        path = Path(output).expanduser()
        write_json(path, report['proposed_patch'])
        report['proposal_file'] = str(path)
    return report


def apply_patch(device, patch):
    device.ensure()
    device.sync_from_device()
    report, actions = plan_patch(device, patch, use_current=True)
    if report['omitted']:
        selectors = ', '.join(f"{r['block']}.{r['knob']}" for r in report['omitted'])
        raise ValueError(f'Unqualified GEN2 selectors: {selectors}. Preview the patch to review omissions.')
    ir = report['proposed_patch']['blocks'].get('ir', {})
    if ir.get('on'):
        model = (device.resolve_model('ir', ir['model']) if 'model' in ir
                 else device.live[device.map['blocks']['ir']['switch_cc']] & P.MODEL_MASK)
        if model == 20:
            # Check before the first CC, even if the IR block comes last.
            device.paired_ir_metadata(device.current_program)
    return [getattr(device, method)(*args) for method, args in actions]
