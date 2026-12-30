"""Synthetic current exports for offline renderer, script and optional Chromium tests."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from nux_mg30_mcp import protocol as P
from nux_mg30_mcp.device import MG30
from nux_mg30_mcp.pedalboard import render_pedalboard
from nux_mg30_mcp.performance import preview_performance

FIX = Path(__file__).parent / 'fixtures' / 'gen2'


@pytest.fixture
def export(tmp_path, monkeypatch):
    monkeypatch.setattr(MG30, 'connect', lambda *_: pytest.fail('Must not connect'))
    parts = [json.loads((FIX / f'current{i}.json').read_text()) for i in range(3)]
    for part in parts:
        part[5] = 24
    parts[2] = P.set_slots(parts[2], {**P.name_slots('</script><img>&'), 28: 55, 7: 65, 73: 112, 94: 1, 95: 0})
    path = tmp_path / 'current.json'
    path.write_text(json.dumps({'identity': {'model': 'MG-30', 'firmware': 'v6.0.5'}, 'parts': parts,
                                'scene_field': 2, 'decoded': [{'name': 'stale decoded text'}]}))
    return path


def _render(export):
    path = export.with_suffix('.html')
    summary = render_pedalboard(export, path)
    page = path.read_text()
    model, code = re.findall(r'<script [^>]+>(.*?)</script>', page, re.S)
    return path, summary, json.loads(model), code


def test_private_standalone_board_escapes_text_and_uses_actual_scene(export):
    raw = export.read_bytes()
    path, result, model, script = _render(export)
    assert export.read_bytes() == raw and not path.stat().st_mode & 0o077
    assert result['preset'] == '07A' and result['scene'] == 2 and result['blocks'] == 12
    assert result['editable_blocks'] == 8 and result['offline'] and not result['hardware_checked']
    assert model['name'] == '</script><img>&'
    assert model['chain'][:2] == ['comp', 'wah']
    assert model['blocks']['amp']['knobs'][0] == {'label': 'gain', 'value': 55, 'editable': True}
    assert not model['blocks']['dly']['on']
    assert model['blocks']['dly']['knobs'][-1] == {'label': 'subd', 'value': 2, 'editable': False}
    assert not model['blocks']['rvb']['knobs'][-1]['editable']
    for key in ('wah', 'sendreturn', 'ir', 'vol'):
        assert not model['blocks'][key]['editable']
        assert not any(k['editable'] for k in model['blocks'][key]['knobs'])
    page = path.read_text()
    assert '<img' not in page and 'stale decoded text' not in page and 'parts' not in model
    assert "default-src 'none'" in page and "connect-src 'none'" in page
    assert page.count('</script>') == 2 and 'innerHTML' not in script
    assert not any(name in script for name in ('fetch(', 'XMLHttpRequest', 'WebSocket', 'requestMIDIAccess'))
    assert str(export) not in page
    with pytest.raises(FileExistsError):
        render_pedalboard(export, path)
    assert path.read_text() == page


def test_unknown_models_are_read_only(export):
    data = json.loads(export.read_text())
    data['parts'][2] = P.set_slots(data['parts'][2], {3: 63})
    export.write_text(json.dumps(data))
    _, result, model, _ = _render(export)
    assert result['editable_blocks'] == 7
    amp = model['blocks']['amp']
    assert not amp['editable'] and not any(k['editable'] for k in amp['knobs'])


@pytest.mark.parametrize('bad', ['identity', 'scene', 'boolean', 'saved', 'missing', 'chain'])
def test_bad_exports_refused_before_output(export, bad):
    data = json.loads(export.read_text())
    if bad == 'identity':
        data['identity']['model'] = 'MG-30 MKII'
    elif bad == 'scene':
        del data['scene_field']
    elif bad == 'boolean':
        data['scene_field'] = True
    elif bad == 'saved':
        for part in data['parts']:
            part[3] = P.CMD_PRESET
    elif bad == 'missing':
        data['parts'].pop()
    else:
        data['parts'][0] = P.set_slots(data['parts'][0], {94: 1})
    export.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        _render(export)
    assert not export.with_suffix('.html').exists()


def test_no_private_output_in_checkout_or_through_links(export, tmp_path):
    checkout = tmp_path / 'repo'
    (checkout / 'src' / 'nux_mg30_mcp').mkdir(parents=True)
    (checkout / 'pyproject.toml').touch()
    with pytest.raises(ValueError, match='checkout'):
        render_pedalboard(export, checkout / 'preview.html')
    with pytest.raises(ValueError, match='.html'):
        render_pedalboard(export, tmp_path / 'board.txt')
    link = tmp_path / 'board.html'
    link.symlink_to(tmp_path / 'missing')
    with pytest.raises(FileExistsError):
        render_pedalboard(export, link)


# Exercise the exact page logic on CI images without a browser. The tiny DOM
# implements only the element/event APIs used by the board. No MIDI or network.
_DOM = """
const assert=require('node:assert/strict');
const ids=new Map();
class Element {
  constructor(tag){
    this.tag=tag;this.children=[];this.events={};this.dataset={};
    this.style={setProperty(){}};
    this.classList={add(){},remove(){},toggle(){}};
  }
  set id(value){this._id=value; ids.set(value,this)}
  get id(){return this._id}
  setAttribute(name,value){this[name]=value}
  append(...elements){this.children.push(...elements)}
  replaceChildren(...elements){this.children=elements}
  replaceWith(){}
  remove(){}
  focus(){}
  addEventListener(name,fn){this.events[name]=fn}
  click(){if(!this.disabled){if(this.onclick)this.onclick(); if(this.events.click)this.events.click()}}
}
const document={
  body:new Element('body'),
  getElementById(id){if(!ids.has(id))ids.set(id,new Element('div')); return ids.get(id)},
  createElement(tag){return new Element(tag)}
};
let saved;
const URL={createObjectURL(blob){saved=blob;return 'blob:test'},revokeObjectURL(){}};
const setTimeout=()=>{};
document.getElementById('source').textContent=JSON.stringify(INPUT);
"""

_EXERCISE = """
function slide(i,v){
  const element=byId('knob-'+i);
  assert(!element.disabled);
  element.valueAsNumber=v;
  element.events.input();
}
assert.equal(byId('board').children.length,12);
assert(byId('download').disabled);
byId('pedal-amp').events.keydown({altKey:true,key:'ArrowLeft',preventDefault(){}});
assert.equal(work.chain[2],'amp');
assert(byId('download').disabled);
byId('pedal-amp').events.dragstart({dataTransfer:{setData(){}}});
byId('pedal-vol').events.drop({preventDefault(){}});
assert.equal(work.chain[11],'amp');
slide(0,59);
assert(!byId('download').disabled);
byId('original').click();
assert.equal(byId('knob-0').value,55);
assert(byId('knob-0').disabled && byId('download').disabled && byId('power').disabled);
assert.equal(byId('board').children[3].id,'pedal-amp');
byId('draft').click();
assert.equal(byId('knob-0').value,59);
byId('power').click();
assert(byId('download').disabled);
byId('power').click();
byId('pedal-ir').click();
assert(byId('power').disabled);
byId('pedal-dly').click();
assert(byId('knob-0').disabled);
byId('power').click();
slide(1,38);
assert.equal(byId('controls').children[3].children[1].textContent,'View only');
byId('download').click();
byId('pedal-amp').click();
for(let i=1;i<8;i++)slide(i,71);
assert(byId('download').disabled);
byId('resetBlock').click();
assert(!byId('download').disabled);
byId('reset').click();
assert(byId('download').disabled);
assert.deepEqual(work,base);
saved.text().then(text=>process.stdout.write(text));
"""


def test_exact_script_edits_and_download_validate_against_controller(export, tmp_path):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is unavailable')
    _, _, model, code = _render(export)
    script = 'const INPUT=' + json.dumps(model) + ';' + _DOM + code + _EXERCISE
    process = subprocess.run([node, '-'], input=script, text=True, capture_output=True, timeout=20)
    assert not process.returncode, process.stderr
    result = tmp_path / 'draft.json'
    result.write_text(process.stdout)
    assert json.loads(result.read_text()) == {
        'preset': '07A', 'scene': 2, 'models': {'amp': 16, 'dly': 1},
        'profiles': {'draft': {'amp': {'knobs': {'gain': 59}}, 'dly': {'on': True, 'knobs': {'echo': 38}}}},
    }
    preview = preview_performance(MG30(), result)
    assert preview['profiles']['draft'] == {'amp.gain': 59, 'dly.on': True, 'dly.echo': 38}


def test_browser_keyboard_download_and_mobile_width(export, tmp_path):
    playwright = pytest.importorskip('playwright.sync_api')
    chromium = os.getenv('MG30_TEST_CHROMIUM') or shutil.which('chromium') or shutil.which('google-chrome')
    if not chromium or subprocess.run([chromium, '--version'], capture_output=True, timeout=15).returncode:
        pytest.skip('No working system Chromium binary')
    path, _, _, _ = _render(export)
    with playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(executable_path=chromium)
        try:
            page = browser.new_page(viewport={'width': 1280, 'height': 920})
            errors, requests = [], []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('request', lambda request: requests.append(request.url))
            page.goto(path.as_uri())
            assert page.locator('.pedal').count() == 12
            assert page.locator('h1').inner_text() == '</script><img>&'
            page.locator('#pedal-amp').press('Alt+ArrowLeft')
            assert page.locator('#board').locator('.pedal').nth(2).get_attribute('id') == 'pedal-amp'
            page.locator('#pedal-amp').drag_to(page.locator('#pedal-vol'))
            assert page.locator('#board').locator('.pedal').last.get_attribute('id') == 'pedal-amp'
            page.locator('#knob-0').press('ArrowRight')
            page.locator('#original').click()
            assert page.locator('#knob-0').input_value() == '55'
            page.locator('#draft').click()
            with page.expect_download() as downloaded:
                page.locator('#download').click()
            result = tmp_path / 'profile.json'
            downloaded.value.save_as(result)
            assert preview_performance(MG30(), result)['profiles']['draft'] == {'amp.gain': 56}
            for width in (1280, 390):
                page.set_viewport_size({'width': width, 'height': 920})
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
            assert not errors and all(url.startswith(('file:', 'blob:')) for url in requests)
        finally:
            browser.close()


def test_cli_mcp_render_same_export(export, capsys):
    from nux_mg30_mcp import cli, server

    html = export.with_suffix('.html')
    assert cli.main(['pedalboard', str(export), str(html)]) == 0
    summary = json.loads(capsys.readouterr().out)
    other = export.with_name('offline.html')
    assert json.loads(server.render_pedalboard(str(export), str(other))) == {**summary, 'output': str(other)}
    assert other.exists() and html.exists()
