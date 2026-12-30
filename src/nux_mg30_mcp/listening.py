"""Write a local listening page with relative audio links, no external scripts or services."""
from __future__ import annotations

import html
import os

_HEAD = """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; media-src 'self' file:">
<title>MG-30 · Listening room</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#111719;color:#ecf0ed;font:16px/1.5 system-ui,sans-serif}
main{max-width:950px;margin:auto;padding:clamp(16px,4vw,48px)}
header{display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid #364344;
padding-bottom:14px;color:#b1c8c8;font-size:13px;letter-spacing:1.6px}
b{color:#c3ef77}h1{font-size:clamp(28px,5vw,44px);line-height:1.14;margin:30px 0 15px;letter-spacing:-.03em}
h2{font-size:19px;margin:22px 0 12px}p{color:#b6c4c6;margin:8px 0 16px}
section{padding:20px;margin-top:22px;border:1px solid #364344;border-radius:12px;background:#1a2225}
button{color:#ebf0ec;background:#263137;border:1px solid #415153;border-radius:7px;min-height:44px;
font:600 16px system-ui;padding:9px 16px;cursor:pointer;margin:0 6px 6px 0}
button[aria-pressed=true]{background:#c3ef77;color:#1b2911}button:focus-visible{outline:3px solid #fbb483}
audio{width:100%;margin-top:10px}svg{display:block;width:100%;max-height:335px}
.stats{display:flex;gap:12px;flex-wrap:wrap}.stats span{padding:9px 12px;background:#293638;
border-radius:8px;font-variant-numeric:tabular-nums}small{color:#b6c4c6}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;text-align:left}
th,td{padding:9px;border-bottom:1px solid #3b474a;white-space:nowrap}th{color:#b6c4c6}
.scroll{overflow-x:auto}details{margin-top:20px}summary{cursor:pointer;padding:14px 0}
</style><main><header><b>NUX &nbsp; / &nbsp; MG-30</b><span>LISTENING ROOM</span></header>"""
_PLAYER = """<audio controls preload="auto" id="player" src="before.wav"></audio>
<script>
const p=document.querySelector('#player'),choices=[...document.querySelectorAll('button')];
let offset=0,resume=false;
for (const button of choices) button.addEventListener('click',()=>{
 if(button.getAttribute('aria-pressed')==='true')return;
 if(p.readyState){offset=p.currentTime;resume=!p.paused}
 p.pause();
 choices.forEach(b=>b.setAttribute('aria-pressed',String(b===button)));
 p.onloadedmetadata=()=>{p.currentTime=Math.min(offset,p.duration);if(resume)p.play().catch(()=>{})};
 p.src=button.dataset.wav;
});
</script>"""


def _plot(report):
    labels = ['113', '226', '453', '895', '1.8k', '3.5k', '7.1k']
    parts = ['<svg viewBox="0 0 720 248" role="img" aria-label="Relative band levels from 80 Hz to 10 kHz">']
    for db in range(0, -41, -10):
        y = 16 - db*4.8
        parts.append(f'<path d="M56 {y}h636" stroke="#40504f"/>'
                     f'<text x="6" y="{y+5}" fill="#b5c3c4">{db}</text>')
    for i, label in enumerate(labels):
        parts.append(f'<text x="{68+i*100}" y="234" text-anchor="middle" fill="#c0cbcb">{label}</text>')
    for row, color in [(report['reference'], '#e5e9e9'), (report['baseline']['measurements'], '#f9a77d'),
                       (report['best']['measurements'], '#c3ef77')]:
        coords = [(68+i*100, 16-min(0, max(-40, db))*4.8) for i, db in enumerate(row['bands_db'])]
        points = ' '.join(f'{x},{y:.1f}' for x, y in coords)
        parts.append(f'<polyline points="{points}" stroke="{color}" stroke-width="3" fill="none"/>')
        for x, y in coords:
            parts.append(f'<circle cx="{x}" cy="{y:.1f}" r="4" fill="{color}"/>')
    return ''.join(parts) + '</svg>'


def write_report(directory, report):
    simple = report['mode'] == 'usb_reamp'
    title = {'usb_reamp': 'Processed return', 'usb_fit': 'Amp comparison', 'local_eq': 'EQ comparison'}[report['mode']]
    parts = [_HEAD, f'<h1>{title}</h1>', '<p>The original buffer is unchanged. No preset was saved.</p>'
             if report.get('original_verified') else '<p>Local processing only. No pedal connection.</p>']
    if simple:
        info = report['capture']['diagnostics']
        if info.get('possible_dry_return'):
            parts.append('<p><strong>Possible dry return. Check routing before continuing.</strong></p>')
        parts.append('<section><audio controls src="return.wav"></audio></section>')
    else:
        first, best = report['baseline'], report['best']
        if report['mode'] == 'usb_fit' and not report['repeat_improved']:
            parts.append('<p><strong>No repeatable improvement. No performance profile was exported.</strong></p>')
        parts += ['<section><button data-wav="before.wav" aria-pressed="true">A · Original</button>'
                  '<button data-wav="after.wav" aria-pressed="false">B · Candidate</button>',
                  _PLAYER, '<small>Switch during playback to compare at the same point and matched RMS level.</small></section>',
                  '<section><div class="stats">',
                  f'<span>Distance &nbsp; {first["distance"]:.2f} → <b>{best["distance"]:.2f}</b></span>',
                  f'<span>{report["trial_count"]} passes</span></div>',
                  '<h2>Relative band energy</h2><p>Reference &nbsp; '
                  '<span style="color:#f9a77d">Original</span> &nbsp; <b>Candidate</b></p>',
                  _plot(report), '<small>Frequency in Hz · Relative dB, displayed down to −40 dB</small></section>',
                  '<h2>Candidate settings</h2><div class="stats">']
        unit = ' dB' if 'eq_hz' in report else ''
        for key, value in best['settings'].items():
            label = f'{report["eq_hz"][key]} Hz' if unit else key
            parts.append(f'<span>{html.escape(label)} &nbsp; {first["settings"][key]} → <b>{value}{unit}</b></span>')
        parts.append('</div>')
        parts.extend(f'<p>{html.escape(note)}</p>' for note in report['notes'])
        parts.append('<details><summary>Search results · lower distance is closer</summary><div class="scroll"><table>')
        columns = list(best['settings'])
        parts.append('<tr><th>Pass</th><th>Distance</th>' + ''.join(f'<th>{html.escape(c)}</th>' for c in columns) + '</tr>')
        for row in report['trials'] + ([report['repeat']] if 'repeat' in report else []):
            index = row.get('trial', 'Repeat')
            parts.append(f'<tr><td>{index}</td><td>{row["distance"]:.3f}</td>' +
                         ''.join(f'<td>{row["settings"][key]}</td>' for key in columns) + '</tr>')
        parts.append('</table></div></details>')
    parts.append('</main></html>')
    with open(directory / 'listen.html', 'x', encoding='utf-8',
              opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        stream.write(''.join(parts))
