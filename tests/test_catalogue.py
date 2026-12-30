"""GEN2 panel evidence is searchable and remains separate from writable models."""
import copy
import json
import runpy
from pathlib import Path

import pytest

from nux_mg30_mcp import catalogue
from nux_mg30_mcp.device import MG30

FACTS = Path(__file__).parents[1] / 'research' / 'GEN2-CATALOGUE-FACTS.json'


@pytest.fixture
def device(monkeypatch):
    monkeypatch.delenv('MG30_DEVICE_MAP', raising=False)
    monkeypatch.setattr(MG30, 'ensure', lambda *_: pytest.fail('A catalogue must not open MIDI'))
    return MG30()


def test_preserves_every_panel_and_control_without_authorizing_writes(device):
    data = json.loads(FACTS.read_text())
    original = copy.deepcopy(device.map)
    result = catalogue.gen2_catalogue(device, details=True)
    assert result['read_only'] and result['source'] == data['source']
    summary = result['summary']
    assert summary['panels'] == len(data['models']) == 109
    assert summary['controls'] == 466
    assert summary['ambiguous_panels'] == 18
    assert summary['selector_candidates'] == 4
    assert summary['unlabelled_controls'] == 26
    assert summary['no_controller_name_match'] == 18
    assert 'unknown' not in summary['by_block']
    assert len(result['panels']) == summary['panels']
    for panel, source in zip(result['panels'], data['models']):
        assert panel['resource_label'] == source['resource_label']
        assert panel['wire_model_id'] is None
        assert len(panel['controls']) == panel['control_count'] == len(source['controls'])
        for control, fact in zip(panel['controls'], source['controls']):
            assert control['ui_index'] == fact['index']
            for key in ('label_key', 'ui_min', 'ui_max', 'ui_default', 'units'):
                assert control[key] == fact[key]
            assert control['control_type'] == fact.get('element_type')
            assert not control['wire_range_qualified']
    assert device.map == original and device.live == {}
    with pytest.raises(ValueError, match='unknown model'):
        device.resolve_model('efx', 'FULL-OD HP')
    assert device.resolve_model('efx', 15) == device.resolve_model('efx', 'Touch Wah')


def test_extractor_preserves_ui_element_types_without_assigning_semantics(device, monkeypatch):
    extract = runpy.run_path(str(FACTS.parents[1] / 'scripts' / 'extract_catalogue_facts.py'))['extract']
    raw = [{'elementType': kind, 'midiCC': index, 'languageKey': 'AMP_VOL',
            'parameter1': 0, 'parameter2': 100, 'parameter3': 60}
           for index, kind in [(3, 3), (2, 1), (0, 2)]]
    facts = extract({'1. Synthetic': {'array': raw}})
    monkeypatch.setattr(catalogue, '_facts', lambda: facts)
    panel, = catalogue.gen2_catalogue(device, details=True)['panels']
    assert panel['wire_model_id'] is None
    assert [(c['ui_index'], c['control_type']) for c in panel['controls']] == [(0, 2), (3, 3)]
    assert all(c['units'] is None and not c['wire_range_qualified'] for c in panel['controls'])


def test_conflicting_panel_numbers_and_names_remain_visible_after_filtering(device):
    report = catalogue.gen2_catalogue(device, 'drive', '15. full od HP', True)
    row, = report['panels']
    assert row['ambiguous']
    assert row['same_panel_name'] == ['16. FULL-OD HP']
    assert row['same_display_number'] == ['15. TOUCH WAH']
    assert not row['controller_name_matches'] and not row['comparisons']
    report = catalogue.gen2_catalogue(device, 'amp', 'CLASS-A30', True)
    assert {row['control_count'] for row in report['panels']} == {4, 6}
    assert all(row['ambiguous'] for row in report['panels'])
    assert all(row['comparisons'][0]['position_differences'] for row in report['panels'])


def test_control_queries_preserve_gaps_blank_labels_and_ui_ranges(device):
    panel, = catalogue.gen2_catalogue(device, 'modulation', 'HARMO blend', True)['panels']
    assert [c['ui_index'] for c in panel['controls']] == [2, 3]
    assert panel['controls'][0]['selector_candidate'] and panel['controls'][0]['ui_max'] == 9
    assert panel['comparisons'][0]['disabled_selectors'] == ['key', 'minor', 'harmo']
    panel, = catalogue.gen2_catalogue(device, 'eq', '6-band', True)['panels']
    assert all(c['label'] is None for c in panel['controls'])
    assert panel['comparisons'][0]['labels'][0] == '100'
    panel, = catalogue.gen2_catalogue(device, 'delay', 'digital feedback', True)['panels']
    assert panel['controls'][1]['label_key'] == 'DLY_F.BACK'
    assert panel['controls'][1]['ui_default'] == 36
    assert panel['comparisons'][0]['indices_missing_from_panel'] == [3]


def test_empty_and_unmapped_panels_are_not_silently_removed(device):
    panel, = catalogue.gen2_catalogue(device, 'wah', 'clyde')['panels']
    assert panel['control_count'] == 0 and 'controls' not in panel
    assert catalogue.gen2_catalogue(device, 'volume')['panels'][0]['resource_label'] == 'VOL'
    panel, = catalogue.gen2_catalogue(device, 'NAM', details=True)['panels']
    assert panel['block'] == 'nam' and not panel['comparisons']
    result = catalogue.gen2_catalogue(device, 'cabinet', 'V412')
    assert result['summary']['panels'] == 0 and result['controller_only_names'] == {'ir': ['V412']}
    with pytest.raises(ValueError, match='unknown block'):
        catalogue.gen2_catalogue(device, 'nonsense')


def test_configured_map_matches_by_name_only(device):
    device.map['models']['amp'] = {'Dual-Rect': 57, 'DualRect': 58, 'Unrelated': 16}
    panel, = catalogue.gen2_catalogue(device, 'amp', 'dual rect', True)['panels']
    assert panel['ambiguous'] and panel['wire_model_id'] is None
    assert panel['controller_name_matches'] == ['Dual-Rect', 'DualRect']
    assert [c['model'] for c in panel['comparisons']] == ['Dual-Rect', 'DualRect']


def test_installed_resource_precedes_checkout(device, tmp_path, monkeypatch):
    alternate = json.loads(FACTS.read_text())
    alternate['source'] = 'packaged fixture'
    (tmp_path / 'data').mkdir()
    (tmp_path / 'data' / 'gen2_catalogue.json').write_text(json.dumps(alternate))
    monkeypatch.setattr(catalogue.resources, 'files', lambda _: tmp_path)
    assert catalogue.gen2_catalogue(device)['source'] == 'packaged fixture'
