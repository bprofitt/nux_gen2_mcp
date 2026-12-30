"""Render one private, self-contained performance profile editor from a current export."""
from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

from . import performance
from . import protocol as P
from .device import MG30, load_device_map
from .storage import guard_private_output

_LABELS = {
    'wah': 'Wah', 'comp': 'Comp', 'efx': 'Drive', 'amp': 'Amp', 'eq': 'EQ',
    'ng': 'Gate', 'mod': 'Mod', 'dly': 'Delay', 'rvb': 'Reverb', 'ir': 'Cab',
    'sendreturn': 'Loop', 'vol': 'Volume',
}


def _board(source):
    path = Path(source).expanduser()
    if not path.is_file() or path.is_symlink():
        raise ValueError('Expected a local current-buffer export')
    parts, field = performance._current_export(path, None)
    part = parts[field]
    device = MG30(load_device_map())
    live = device.decode(part)
    preset = P.preset_name(part[5])

    def allowed(key, number, change):
        # Qualify the exact control against the same rules as performance-apply.
        config = {'preset': preset, 'scene': field, 'models': {key: number},
                  'profiles': {'draft': {key: change}}}
        try:
            performance._compile(device, config)
        except ValueError:
            return False
        return True

    blocks = {}
    for key in live['chain']:
        if key == 'vol':
            blocks[key] = {'title': _LABELS[key], 'model': 'Patch level', 'on': None,
                           'editable': False, 'knobs': []}
            continue
        block = live['blocks'][key]
        number, on = P.get_block_switch(part, key)
        editable = allowed(key, number, {'on': not on})
        knobs = [{'label': label, 'value': value, 'editable': editable and
                  allowed(key, number, {'knobs': {label: value}})}
                 for label, value in block['knobs'].items()]
        blocks[key] = {'title': _LABELS[key], 'model': block['model'], 'number': number, 'on': on,
                       'editable': editable, 'knobs': knobs}
    return {'preset': preset, 'scene': field, 'name': live['name'], 'chain': live['chain'], 'blocks': blocks}


def render_pedalboard(source, output):
    """Render a new standalone HTML file. Never open a MIDI port or web server."""
    path = Path(output).expanduser().absolute()
    if path.suffix.casefold() != '.html':
        raise ValueError('Use a new .html file for the pedalboard')
    guard_private_output(path)
    if path.exists() or path.is_symlink():
        raise FileExistsError(f'Pedalboard already exists: {path}')
    board = _board(source)
    payload = json.dumps(board, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
    payload = payload.replace('&', r'\u0026').replace('<', r'\u003c').replace('>', r'\u003e')
    html = _PAGE.replace('@@NONCE@@', secrets.token_urlsafe(24)).replace('@@DATA@@', payload)
    with open(path, 'x', encoding='utf-8', opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        stream.write(html)
        stream.flush()
        os.fsync(stream.fileno())
    blocks = list(board['blocks'].values())
    return {'output': str(path), 'preset': board['preset'], 'scene': board['scene'],
            'name': board['name'], 'blocks': len(blocks), 'offline': True, 'hardware_checked': False,
            'editable_blocks': sum(b['editable'] for b in blocks),
            'editable_knobs': sum(k['editable'] for b in blocks for k in b['knobs'])}


_PAGE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'nonce-@@NONCE@@'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; connect-src 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MG-30 · Pedalboard</title>
<style>
:root{color-scheme:dark;--ink:#f4f4ef;--muted:#a1a7ad;--line:#393e42;--lime:#d9fa86;--card:#202327;--mono:'SFMono-Regular',Consolas,'Liberation Mono',monospace}
*{box-sizing:border-box}
body{margin:0;color:var(--ink);background:#121416;font:15px/1.45 system-ui,sans-serif}
main{width:min(1240px,94%);margin:auto;padding:0 0 24px}
button,input{font:inherit}
button{color:inherit;cursor:pointer;border:1px solid var(--line);border-radius:8px;background:#282c30;font-weight:600;padding:9px 14px}
button:hover:enabled{filter:brightness(1.13)}
button:disabled{opacity:.5;cursor:default}
button:focus-visible,input:focus-visible{outline:3px solid white;outline-offset:3px}
.row{display:flex;align-items:center;gap:12px}
.apart{justify-content:space-between}
.small,small{font-size:13px;color:var(--muted)}
.mono{font:600 12px var(--mono);letter-spacing:.08em;text-transform:uppercase}
header{height:74px;border-bottom:1px solid var(--line)}
.brand{font-size:20px;letter-spacing:-.7px;font-weight:740}
.logo{color:var(--lime);width:38px;height:34px}
.badge{font:600 12px var(--mono);color:#cbd1d7;padding:4px 7px;border:1px solid #495057;border-radius:4px}
#download{background:var(--lime);color:#1f280e;border-color:transparent}
h1,h2,p{margin:0}
h1{font-size:clamp(23px,3vw,34px);line-height:1.15;letter-spacing:-.04em;overflow-wrap:anywhere}
h2{font-size:19px;letter-spacing:-.02em}
#identity{margin:23px 0}
#identity .mono{margin-bottom:5px;color:var(--muted)}
.compare{display:flex;padding:4px;background:#24282b;border-radius:10px;gap:4px;border:1px solid var(--line)}
.compare button{padding:9px 16px;border:0;background:transparent;color:#bec4cb;white-space:nowrap;font-size:14px}
.compare b{font:700 13px var(--mono);margin-right:7px}
.compare button[aria-pressed=true]{background:var(--ink);color:#1e2125}
.workspace{display:grid;grid-template-columns:1.72fr 1fr;gap:18px}
.panel{padding:19px;border-radius:16px;border:1px solid var(--line);background:var(--card);min-width:0}
.paneltop{margin-bottom:16px}
#board{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px 18px;position:relative}
.pedal{--accent:#b4bdc6;position:relative;display:flex;flex-direction:column;align-items:center;height:145px;min-width:0;padding:9px 10px 10px;border:1px solid #ffffff50;border-radius:10px;color:#0f1519;box-shadow:0 5px 0 #111416,0 6px 6px #0006,inset 0 2px 2px #ffffff38,inset 0 -3px 4px #0002;background:linear-gradient(145deg,#fff1,transparent 58%,#0002),var(--accent);touch-action:manipulation}
.pedal:before{content:'';position:absolute;top:50%;height:8px;width:10px;left:-11px;background:linear-gradient(#595e60,#191b1d);box-shadow:inset -4px 0 #8e9294}
.pedal:after{content:'';position:absolute;top:50%;height:8px;width:10px;right:-11px;background:linear-gradient(#595e60,#191b1d);box-shadow:inset 4px 0 #8e9294}
.pedal[data-key=wah]{--accent:#a7aaaa}.pedal[data-key=comp]{--accent:#ecd17b}.pedal[data-key=efx]{--accent:#f2945d}
.pedal[data-key=amp]{--accent:#ef8c81}.pedal[data-key=eq]{--accent:#afd09c}.pedal[data-key=ng]{--accent:#bbacd4}
.pedal[data-key=mod]{--accent:#a3b8f1}.pedal[data-key=dly]{--accent:#74c9ca}.pedal[data-key=rvb]{--accent:#c6a9ec}
.pedal[data-key=ir]{--accent:#dcb591}.pedal[data-key=sendreturn]{--accent:#95aebe}
.pedal[data-off=true]{background:linear-gradient(#42484e,#383d42);color:#d8dce0;border-color:#565b5f}
.pedal[aria-pressed=true]{outline:2px solid var(--lime);outline-offset:3px;z-index:2}
.pedal:focus-visible{outline:3px solid white;outline-offset:3px}
.pedal.over{outline:3px dashed white;outline-offset:2px}
.pedal .topline{font:700 11px var(--mono);letter-spacing:.06em;display:flex;justify-content:space-between;width:100%;opacity:.8}
.pedal .name{font-size:19px;font-weight:800;letter-spacing:-.04em;line-height:1.25}
.pedal .model{max-width:100%;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;font-size:12px;font-weight:550}
.dials{height:32px;display:flex;gap:8px;align-items:center;justify-content:center;margin:3px 0}
.dial{width:20px;height:20px;border:2px solid #16191c;border-radius:50%;background:radial-gradient(ellipse at 42% 25%,#454c53,#1a1e22 77%);box-shadow:0 2px 2px #0006;transform:rotate(var(--angle))}
.dial:before{content:'';display:block;width:2px;height:7px;margin:0 auto;background:#ddd}
.hardware{display:flex;align-items:center;justify-content:center;position:relative;min-height:27px}
.footswitch{border:3px solid #66696b;width:27px;height:27px;border-radius:50%;background:linear-gradient(125deg,#949a9e,#f0f2f2 50%,#71797d);box-shadow:0 2px 4px #0008,inset 0 0 0 2px #bfc6ca}
.led{position:absolute;left:40px;width:8px;height:8px;border-radius:50%;background:#c3ff8c;box-shadow:0 0 6px #daffa5;border:1px solid #243b20}
[data-off=true] .led,.pedal[data-key=vol] .led{background:#24282c;border:1px solid #121416;box-shadow:none}
.move{margin-top:19px;gap:8px}
.move button{font-size:13px;padding:7px 10px}
#inspector{display:flex;flex-direction:column;gap:15px}
#inspector .mono{color:var(--muted)}
#model{font-size:24px;line-height:1.35;overflow-wrap:anywhere}
#power[aria-pressed=true]{color:var(--lime);background:#2b3624;border-color:#506342}
#power{padding:7px 12px;font-size:14px;white-space:nowrap}
#controls{display:grid;gap:12px}
.control{display:grid;grid-template-columns:minmax(74px,28%) minmax(0,1fr) 36px;gap:9px;align-items:center;min-height:29px;font-size:14px}
.control label{overflow-wrap:anywhere;text-transform:capitalize}
.control output{text-align:right;font:600 14px var(--mono)}
.control.changed output{color:var(--lime)}
.control.locked small{font-size:12px}
input[type=range]{width:100%;margin:0;accent-color:var(--lime);cursor:pointer}
input:disabled{opacity:.5;cursor:default}
#resetBlock{margin-top:auto;align-self:start;padding:7px 10px;font-size:13px}
#status{border-top:1px solid var(--line);margin-top:18px;padding-top:15px;display:flex;align-items:center;gap:12px}
#status strong{font:600 13px var(--mono);color:var(--lime);white-space:nowrap}
#status span{color:#c4cbd0;font-size:14px}
details{margin-top:12px;color:var(--muted);font-size:13px}
summary{cursor:pointer}
details p{max-width:82ch;margin-top:8px}
#serial{font:13px/1.6 var(--mono);color:#ced5dc;overflow-wrap:anywhere}
@media(max-width:1050px){.workspace{grid-template-columns:1.45fr 1fr}.panel{padding:15px}#board{gap:14px}.move{flex-wrap:wrap}.pedal .name{font-size:17px}.pedal{padding:8px 6px}.dials{gap:4px}}
@media(max-width:850px){.workspace{grid-template-columns:1fr}.pedal{height:138px}#controls{grid-template-columns:1fr 1fr;column-gap:24px}.row{flex-wrap:wrap}.panel{padding:17px}}
@media(max-width:600px){header{height:auto;padding:15px 0}.brand{font-size:18px}.badge{display:none}header button{font-size:13px;padding:8px 10px}.logo{width:29px}.row{gap:8px}#identity{margin:16px 0}.compare button{font-size:13px;padding:8px 12px}#board{grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}.pedal{height:121px;padding:6px 4px}.pedal .model{font-size:10px}.dial{width:16px;height:16px}.pedal .name{font-size:15px}.pedal .topline{font-size:10px}.dials{height:26px;margin:0}.footswitch{width:23px;height:23px}.led{left:32px}.panel{padding:14px}.move{margin-top:17px}#controls{grid-template-columns:1fr}#status{align-items:flex-start;flex-direction:column;gap:5px}.move .small{width:100%}#identity .small{font-size:12px}}
#back{display:none}
@media(max-width:850px){
  header{position:sticky;top:0;background:#121416;z-index:5}
  #inspector,#chainPanel{scroll-margin-top:84px}
  #back{display:block;font-size:13px;padding:7px 10px;margin-top:8px}
}
@media(max-width:600px){
  header{gap:4px;padding:11px 0}
  header .wide{display:none}
  header button{font-size:13px;padding:7px 9px}
  #inspector,#chainPanel{scroll-margin-top:70px}
}
</style></head>
<body><main>
<header class="row apart"><div class="brand row">
<svg class="logo" viewBox="0 0 40 36" fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round" aria-hidden="true">
<path d="M4 16v4m8-11v18m8-23v28m8-21v14m8-10v6"/></svg>
Pedalboard <span class="badge">MG-30</span></div>
<div class="row"><button id="reset" aria-label="Reset draft" disabled>Reset<span class="wide"> draft</span></button><button id="download" aria-label="Download profile" disabled>↓ Download<span class="wide"> profile</span></button></div>
</header>
<section class="row apart" id="identity"><div><p class="mono" id="address"></p><h1 id="name"></h1></div>
<div class="compare" role="group" aria-label="Compare versions">
<button id="original" aria-pressed="false"><b>A</b>Original</button>
<button id="draft" aria-pressed="true"><b>B</b>Draft</button></div></section>
<div class="workspace">
<section class="panel" id="chainPanel"><div class="row apart paneltop"><h2>Signal chain</h2><span class="small">Serial preview only</span></div>
<div id="board" aria-label="Select a block, then use Alt and arrow keys to move it"></div>
<div class="row move"><button id="earlier">← Earlier</button><button id="later">Later →</button>
<span class="small">Drag or use Alt + ← / →. Order stays local.</span></div>
</section>
<section class="panel" id="inspector"><div class="row apart"><div>
<div class="mono" id="block"></div><h2 id="model"></h2></div>
<button id="power" aria-pressed="false"></button></div>
<div id="controls"></div><p class="small" id="hint"></p><button id="resetBlock">Reset block</button><button id="back">↑ Back to signal chain</button>
</section></div>
<div id="status" role="status"><strong id="count"></strong><span id="feedback"></span></div>
<details><summary>Serial order and profile instructions</summary>
<p id="serial"></p>
<p>This is a visual preview. There is no audio, MIDI, upload or save to the pedal.
A shows the export. B holds your local draft until you reload or close this page.
The serial preview ignores parallel routing and is excluded from downloads.</p>
<p>Keep the downloaded JSON private. Run <code>mg30 performance-preview FILE</code>.
To try it on the matching active preset and scene, run <code>mg30 performance-apply FILE draft</code>.
Only approved temporary controls can change. If anything differs, export again.</p></details>
<noscript>Enable local JavaScript to view this offline pedalboard.</noscript>
</main>
<script type="application/json" id="source">@@DATA@@</script>
<script nonce="@@NONCE@@">
'use strict';
const byId=id=>document.getElementById(id);
const make=(tag,cls,text)=>{
  const e=document.createElement(tag);
  if(cls) e.className=cls;
  if(text!==undefined) e.textContent=text;
  return e;
};
const base=JSON.parse(byId('source').textContent);
const clone=obj=>JSON.parse(JSON.stringify(obj));
let work=clone(base),selected='amp',original=false,drag=null;
const view=()=>original?base:work;
const indexOf=key=>view().chain.indexOf(key);
const position=i=>String(i+1).padStart(2,'0');
const pressed=(button,value)=>button.setAttribute('aria-pressed',String(value));
byId('address').textContent=base.preset+'   /   Scene field '+base.scene+'   /   Offline';
byId('name').textContent=base.name;

function changes(){
  const models={},blocks={};
  let count=0,conflict='';
  for(const key of base.chain){
    const was=base.blocks[key],now=work.blocks[key],spec={},knobs={};
    if(!was.editable) continue;
    if(now.on!==was.on){spec.on=now.on;count++}
    now.knobs.forEach((k,i)=>{
      if(k.editable && k.value!==was.knobs[i].value){
        if(!now.on) conflict='Enable '+now.title+' or reset its edited knobs before downloading.';
        knobs[k.label]=k.value;
        count++;
      }
    });
    if(Object.keys(knobs).length) spec.knobs=knobs;
    if(Object.keys(spec).length){models[key]=was.number;blocks[key]=spec}
  }
  return {count,conflict,profile:{preset:base.preset,scene:base.scene,models,profiles:{draft:blocks}}};
}

function status(){
  const {count,conflict,profile}=changes();
  const reordered=base.chain.some((key,i)=>work.chain[i]!==key);
  byId('count').textContent=count+' / 8 edits';
  byId('download').disabled=original || !count || !!conflict || count>8;
  byId('reset').disabled=original || (!count && !reordered);
  byId('resetBlock').disabled=original || !profile.profiles.draft[selected];
  byId('feedback').textContent=original?'Showing the original. Choose B to continue editing.':
    conflict || (count>8?'Reduce the draft to eight edits or fewer.':
    count?'Ready to download. The profile includes temporary controls only.':
    reordered?'Order changes are for preview only. Edit a control to download a profile.':
    'Select a pedal to edit its controls. Nothing is sent to the MG-30.');
  byId('serial').textContent=view().chain.map(k=>k.toUpperCase()).join(' → ');
}

function move(key,index,focus=true){
  if(original || index<0 || index>=work.chain.length) return;
  work.chain.splice(work.chain.indexOf(key),1);
  work.chain.splice(index,0,key);
  selected=key;
  draw(focus);
}

function tile(key,i){
  const block=view().blocks[key];
  const btn=make('button','pedal');
  btn.id='pedal-'+key;
  btn.dataset.key=key;
  btn.dataset.off=String(block.on===false);
  btn.draggable=!original;
  btn.setAttribute('aria-label',position(i)+' '+block.title+' · '+block.model);
  pressed(btn,selected===key);
  const title=make('span','topline');
  title.append(make('span','',position(i)),make('span','',block.on===null?'LEVEL':block.on?'ON':'OFF'));
  const dials=make('span','dials');
  dials.setAttribute('aria-hidden','true');
  for(const knob of block.knobs.slice(0,3)){
    const dial=make('span','dial');
    dial.style.setProperty('--angle',(Math.min(knob.value,100)*2.6-130)+'deg');
    dials.append(dial);
  }
  const hw=make('span','hardware');
  hw.append(make('span','footswitch'),make('span','led'));
  btn.append(title,make('span','name',block.title),make('span','model',block.model),dials,hw);
  btn.addEventListener('click',event=>{
    selected=key;
    draw(true);
    if(event && event.detail && matchMedia('(max-width:850px)').matches) byId('inspector').scrollIntoView();
  });
  btn.addEventListener('keydown',e=>{
    if(!e.altKey || !['ArrowLeft','ArrowRight'].includes(e.key)) return;
    e.preventDefault();
    move(key,i+(e.key==='ArrowLeft'?-1:1));
  });
  btn.addEventListener('dragstart',e=>{
    if(original){e.preventDefault();return}
    drag=key;
    e.dataTransfer.effectAllowed='move';
    e.dataTransfer.setData('text/plain',key);
  });
  btn.addEventListener('dragover',e=>{
    if(drag && !original){e.preventDefault();btn.classList.add('over')}
  });
  btn.addEventListener('dragleave',()=>btn.classList.remove('over'));
  btn.addEventListener('dragend',()=>{drag=null;btn.classList.remove('over')});
  btn.addEventListener('drop',e=>{
    e.preventDefault();
    if(drag && !original) move(drag,i);
    drag=null;
  });
  return btn;
}

function control(key,k,i){
  const block=view().blocks[key];
  const row=make('div','control'),label=make('label','',k.label),value=make('output','',k.value);
  const changed=()=>row.classList.toggle('changed',k.value!==base.blocks[key].knobs[i].value);
  if(!k.editable){
    row.classList.add('locked');
    row.append(label,make('small','','View only'),value);
  }else{
    const slider=make('input');
    slider.type='range';slider.id='knob-'+i;
    slider.min=0;slider.max=100;slider.step=1;slider.value=k.value;
    slider.disabled=original||!block.on;
    label.htmlFor=slider.id;
    slider.addEventListener('input',()=>{
      if(original || !block.on) return;
      k.value=slider.valueAsNumber;
      value.textContent=k.value;
      changed();
      byId('pedal-'+key).replaceWith(tile(key,indexOf(key)));
      status();
    });
    row.append(label,slider,value);
  }
  changed();
  return row;
}

function draw(focus=false){
  const state=view(),block=state.blocks[selected],i=indexOf(selected);
  pressed(byId('original'),original);
  pressed(byId('draft'),!original);
  byId('board').replaceChildren(...state.chain.map(tile));
  byId('earlier').disabled=original||i===0;
  byId('later').disabled=original||i===state.chain.length-1;
  byId('block').textContent=position(i)+' / '+block.title;
  byId('model').textContent=block.model;
  const power=byId('power');
  power.disabled=original||!block.editable;
  pressed(power,block.on===true);
  power.textContent=block.on===null?'Fixed':block.on?'● Enabled':'○ Bypassed';
  const controls=byId('controls');
  controls.replaceChildren(...block.knobs.map((k,n)=>control(selected,k,n)));
  byId('hint').textContent=original?'Original settings are read only.':
    !block.editable?'This block is view only. You can move it in the local preview.':
    !block.on?'Enable this block to change its knobs.':
    'Values run from 0 to 100. Use arrow keys for fine adjustment.';
  status();
  if(focus) byId('pedal-'+selected).focus({preventScroll:true});
}

byId('original').onclick=()=>{original=true;draw()};
byId('draft').onclick=()=>{original=false;draw()};
byId('power').onclick=()=>{
  const b=work.blocks[selected];
  if(!original && b.editable){b.on=!b.on;draw()}
};
byId('back').onclick=()=>{byId('chainPanel').scrollIntoView();byId('pedal-'+selected).focus({preventScroll:true})};
byId('earlier').onclick=()=>move(selected,indexOf(selected)-1,false);
byId('later').onclick=()=>move(selected,indexOf(selected)+1,false);
byId('resetBlock').onclick=()=>{work.blocks[selected]=clone(base.blocks[selected]);draw()};
byId('reset').onclick=()=>{work=clone(base);draw()};
byId('download').onclick=()=>{
  const {profile,count,conflict}=changes();
  if(original || count<1 || count>8 || conflict) return;
  const url=URL.createObjectURL(new Blob([JSON.stringify(profile,null,2)],{type:'application/json'}));
  const link=make('a');
  link.href=url;
  link.download='MG30-'+base.preset+'-draft.json';
  document.body.append(link);link.click();link.remove();
  setTimeout(()=>URL.revokeObjectURL(url),2000);
};
draw();
</script></body></html>
"""
