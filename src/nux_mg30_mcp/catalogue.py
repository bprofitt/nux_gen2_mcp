"""Read-only GEN2 panel evidence. Never used to resolve models or issue MIDI."""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from importlib import resources
from pathlib import Path

from .device import MG30, SELECTOR_LABELS

# Families come from the control keys. The ten panels without keys are
# grouped by name. NAM has AMP keys but is a separate, unqualified panel.
_PREFIX = {'AMP': 'amp', 'DLY': 'dly', 'MOD': 'mod', 'EFX': 'efx', 'RVB': 'rvb',
           'CMP': 'comp', 'GATE': 'ng', 'EQ': 'eq', 'WAH': 'wah'}
_PANEL_BLOCK = {'6-BAND EQ': 'eq', '10-BAND EQ': 'eq', 'PARA EQ': 'eq',
                'CLYDE': 'wah', 'CRY BB': 'wah', 'V847': 'wah', 'OCTAVE-SHIFT': 'wah',
                'KATANA': 'efx', 'NAM': 'nam', 'SR': 'sendreturn', 'VOL': 'vol'}
# Language-key expansions are only for display and text comparisons.
_EXPAND = {'THR': 'threshold', 'F.BACK': 'feedback', 'INTEN': 'intensity',
           'PRE.D': 'predelay', 'TREB': 'treble', 'PRES': 'presence', 'VOL': 'volume'}


def _facts():
    resource = resources.files(__package__).joinpath('data').joinpath('gen2_catalogue.json')
    if not resource.is_file():
        # An editable install keeps the original facts in the repository.
        src = Path(__file__).resolve().parent.parent
        if src.name != 'src':
            raise FileNotFoundError('GEN2 catalogue missing from the installed package')
        resource = src.parent / 'research' / 'GEN2-CATALOGUE-FACTS.json'
    return json.loads(resource.read_text(encoding='utf-8'))


def _key(text):
    return re.sub(r'[\W_]+', '', text.casefold())


def _family(name, controls):
    if name in _PANEL_BLOCK:
        return _PANEL_BLOCK[name]
    prefixes = {c['label_key'].partition('_')[0] for c in controls if c['label_key']}
    return _PREFIX.get(prefixes.pop(), 'unknown') if len(prefixes) == 1 else 'unknown'


def _control(fact):
    suffix = fact['label_key'].partition('_')[2]
    label = _EXPAND.get(suffix, suffix.casefold()) or None
    limited = (fact['ui_min'], fact['ui_max']) != (0, 100)
    return {
        'ui_index': fact['index'], 'label_key': fact['label_key'], 'label': label,
        'ui_min': fact['ui_min'], 'ui_max': fact['ui_max'], 'ui_default': fact['ui_default'],
        'units': fact['units'], 'control_type': fact.get('element_type'),
        'selector_candidate': limited or label in SELECTOR_LABELS,
        'wire_range_qualified': False,
    }


def _comparison(device, block, name, controls):
    # Only use a controller ID looked up from the existing map, never a UI
    # number. Differences are hints for testing, not corrections to the map.
    labels = device.labels_for(block, device.models(block)[name])
    mismatches = []
    for c in controls:
        i = c['ui_index']
        mapped = labels[i] if i < len(labels) else None
        if c['label'] and c['label'] != mapped:
            mismatches.append({'ui_index': i, 'ui_label': c['label'], 'controller_label': mapped})
    present = {c['ui_index'] for c in controls}
    return {'model': name, 'labels': labels, 'position_differences': mismatches,
            'disabled_selectors': [label for label in labels if label in SELECTOR_LABELS],
            'indices_missing_from_panel': [i for i in range(len(labels)) if i not in present]}


def gen2_catalogue(device: MG30, block: str = '', query: str = '', details: bool = False) -> dict:
    """Search UI model and control names and compare them to the configured map.

    Each term must match. Duplicate checks always consider the entire source,
    even for a query naming one panel. No hardware connection is needed.
    """
    if type(details) is not bool:
        raise ValueError('details must be a boolean')
    block = {'volume': 'vol'}.get(_key(block), _key(block))
    if block and block not in ('vol', 'nam'):
        block = device.block(block)[0]
    terms = [key for word in query.split() if (key := _key(word))]
    facts = _facts()
    by_name, by_number = defaultdict(list), defaultdict(list)
    panels = []
    for panel in facts['models']:
        resource = panel['resource_label']
        match = re.fullmatch(r'(\d+)\.\s*(.+)', resource)
        number, name = match.groups() if match else ('', resource)
        family = _family(name, panel['controls'])
        by_name[family, _key(name)].append(resource)
        if number:
            by_number[family, number].append(resource)
        panels.append((family, name, number, resource, panel['controls']))

    rows, counts = [], Counter()
    for family, name, number, resource, raw in panels:
        if block and family != block:
            continue
        controls = [_control(c) for c in raw]
        names = [n for n in device.models(family) if _key(n) == _key(name)]
        search = [_key(resource), _key(name), family]
        for c in controls:
            search.extend((_key(c['label_key']), _key(c['label'] or '')))
        if not all(any(term in value for value in search) for term in terms):
            continue
        same_name = [r for r in by_name[family, _key(name)] if r != resource]
        same_number = [r for r in by_number.get((family, number), []) if r != resource]
        row = {'block': family, 'resource_label': resource, 'control_count': len(raw),
               'controller_name_matches': names, 'wire_model_id': None}
        if same_name:
            row['same_panel_name'] = same_name
        if same_number:
            row['same_display_number'] = same_number
        ambiguous = bool(same_name or same_number or len(names) > 1)
        if ambiguous:
            row['ambiguous'] = True
        if details:
            row['controls'] = controls
            row['comparisons'] = [_comparison(device, family, n, controls) for n in names]
        rows.append(row)
        counts[family] += 1
        counts['controls'] += len(controls)
        counts['ambiguous'] += ambiguous
        counts['no_name_match'] += not names
        counts['selector_candidates'] += sum(c['selector_candidate'] for c in controls)
        counts['unlabelled'] += sum(c['label'] is None for c in controls)

    # Report the other direction too. In particular, IRs in the controller
    # have no panel in this evidence set. Absence does not imply removal.
    unmatched = {}
    for family, models in device.map['models'].items():
        if block and family != block:
            continue
        missing = [n for n in models if (family, _key(n)) not in by_name
                   and all(t in _key(n) or t in family for t in terms)]
        if missing:
            unmatched[family] = missing
    return {
        'source': facts['source'], 'qualification': facts['qualification'],
        'read_only': True,
        'comparison': 'Text matches only. UI positions, ranges and defaults do not authorize MIDI writes.',
        'summary': {'panels': len(rows), 'controls': counts['controls'],
                    'by_block': {b: counts[b] for b in sorted({r['block'] for r in rows})},
                    'ambiguous_panels': counts['ambiguous'], 'no_controller_name_match': counts['no_name_match'],
                    'selector_candidates': counts['selector_candidates'], 'unlabelled_controls': counts['unlabelled']},
        'panels': rows, 'controller_only_names': unmatched,
    }
