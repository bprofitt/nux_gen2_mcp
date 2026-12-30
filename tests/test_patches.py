"""Existing recipes must be reviewable without sending unqualified selectors."""
import json
from pathlib import Path

import pytest

from nux_mg30_mcp import patches
from nux_mg30_mcp.device import MG30

EXAMPLES = Path(__file__).parents[1] / 'examples' / 'patches'


@pytest.mark.parametrize('path', sorted(EXAMPLES.glob('*.json')), ids=lambda p: p.stem)
def test_review_only_then_explicit_apply(path, tmp_path, monkeypatch):
    device = MG30()
    original = path.read_bytes()
    proposal = tmp_path / 'proposal.json'
    recipe = patches.read_patch(path)
    report = patches.preview_patch(device, recipe, proposal)
    assert not report['applicable']
    omitted = {f"{entry['block']}.{entry['knob']}" for entry in report['omitted']}
    assert {'ir.mic', 'ir.position'} <= omitted <= {'ir.mic', 'ir.position', 'dly.subd'}
    assert proposal.stat().st_mode & 0o077 == 0
    assert path.read_bytes() == original and device.port is None
    with pytest.raises(FileExistsError):
        patches.preview_patch(device, recipe, proposal)

    monkeypatch.setattr(device, 'ensure', lambda: None)
    monkeypatch.setattr(device, 'sync_from_device', lambda: None)
    sent = []
    def send(cc, value):
        sent.append((cc, value))
        device.live[cc] = value

    monkeypatch.setattr(device, 'cc', send)
    with pytest.raises(ValueError, match='selectors'):
        device.apply_patch(recipe)
    assert not sent
    reviewed = json.loads(proposal.read_text())
    assert reviewed == report['proposed_patch']
    assert patches.preview_patch(device, reviewed)['applicable']
    assert len(device.apply_patch(reviewed)) == len(sent) == report['action_count']
    assert not {66, 67, 61}.intersection(cc for cc, value in sent)


@pytest.mark.parametrize('blocks', [
    {'amp': {'knobs': {'gain': 14}}},
    {'amp': {'model': 'Vivo', 'knobs': {'gain': True}}},
    {'amp': {'model': 'Vivo', 'knobs': {'gain': 100.1}}},
    {'amp': {'model': 'Vivo', 'knobs': {'gain': float('nan')}}},
    {'amp': {'model': 'Vivo', 'knobs': {'gain': 44, '1': 40}}},
    {'ir': {'model': 'Third-party', 'knobs': {'1': 1}}},
    {'dly': {'model': 'Analog Delay', 'knobs': {'7': 1}}},
    {'dly': {'on': True}, 'delay': {'on': False}},
])
def test_bad_proposals_preserve_output(tmp_path, blocks):
    output = tmp_path / 'out.json'
    with pytest.raises(ValueError):
        patches.preview_patch(MG30(), {'blocks': blocks}, output)
    assert not output.exists()


def test_numeric_selectors_and_eq_labels_are_disambiguated():
    report = patches.preview_patch(MG30(), {'blocks': {
        'cab': {'model': '1960', 'knobs': {'1': 1, '3': 50}},
        'eq': {'model': '6-Band EQ', 'knobs': {'100': 48}},
    }})
    assert report['omitted'][0]['knob'] == 'mic'
    assert report['proposed_patch']['blocks'] == {
        'ir': {'model': '1960', 'on': True, 'knobs': {'level': 50}},
        'eq': {'model': '6-Band EQ', 'on': True, 'knobs': {'100': 48}},
    }
    models = patches.catalogue(MG30(), 'cabinet', '1960')['models']
    assert len(models) == 1
    assert models[0]['disabled_selectors'] == ['mic', 'position']
    assert models[0]['knobs'] == ['level', 'lowcut', 'highcut']


def test_repeated_patch_fields_rejected(tmp_path):
    path = tmp_path / 'duplicate.json'
    path.write_text('{"blocks": {}, "blocks": {}}')
    with pytest.raises(ValueError, match='Duplicate'):
        patches.read_patch(path)
