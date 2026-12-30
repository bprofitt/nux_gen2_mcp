"""Foreground MG-30 terminal editor for one live edit buffer. No saves."""
from __future__ import annotations

import curses
import os
import sys

from . import performance
from . import protocol as P
from .device import SELECTOR_LABELS

_MIN_ROWS, _MIN_COLS = 18, 76
_SPLIT = 34
_EDITABLE = {'amp', 'comp', 'ng', 'efx', 'eq', 'mod', 'dly', 'rvb'}
_STEP = {ord('+'): 1, ord('='): 1, ord('-'): -1, ord(']'): 5, ord('['): -5}


def require_terminal():
    tty = all(stream is not None and stream.isatty() for stream in (sys.stdin, sys.stdout))
    if not tty or os.getenv('TERM') in (None, '', 'dumb'):
        raise RuntimeError('The editor needs an interactive terminal on stdin and stdout')


def _tag(key):
    return 'S/R' if key == 'sendreturn' else key.upper()


def _read(device, compare):
    """Bracket the edit buffer and optional stored part with position reads."""
    with device.lock:
        device.ensure_gen2()
        if device.transport is None:
            raise RuntimeError('A live GEN2 connection with readback is required')
        program, scene = device.refresh_position(), device.scene

        def part(command):
            data = device.read_part(command, program, scene)
            P.validate_part(data)
            if not P.is_reply(data, command, P.OP_DATA, program, scene):
                raise RuntimeError('Unexpected preset or part')
            return device.decode(data)

        live = part(P.CMD_CURRENT)
        stored = part(P.CMD_PRESET) if compare else None
        if (device.refresh_position(), device.scene) != (program, scene):
            raise RuntimeError('Preset or scene field changed during refresh')
        return program, scene, live, stored


def _apply(device, program, scene, key, block, label, value):
    """Use the performance guard with an exact expected starting value."""
    if label is None:
        expected = {'on': block['on']}
        spec = {'on': value}
    else:
        expected = {'knobs': {label: block['knobs'][label]}}
        spec = {'knobs': {label: value}}
    result = performance.apply_guarded_edits(
        device, program, scene, {key: block['model']}, {key: spec}, expected={key: expected})
    if not result['verified'] or result['verified_writes'] != 1:
        raise RuntimeError('No verified change. Refresh the active preset.')


class _Editor:
    def __init__(self, device, edit=False):
        if type(edit) is not bool:
            raise ValueError('Editor edit flag must be boolean')
        self.device = device
        self.edit = edit
        self.key = 'amp'
        self.index = self.verified = 0
        self.refresh()

    def refresh(self, compare=False):
        self.stale = True
        self.program, self.scene, self.live, self.stored = _read(self.device, compare)
        self.index = min(self.index, max(0, len(self.knobs) - 1))
        self.stale = False
        self.message = 'Loaded pedal values. Press r after changing the pedal.'

    @property
    def knobs(self):
        return list(self.live['blocks'].get(self.key, {}).get('knobs', {}).items())

    @property
    def mode(self):
        if self.stale:
            return 'STALE  /  R TO REFRESH'
        if self.stored:
            return 'COMPARE  /  READ ONLY'
        return 'EDIT BUFFER  /  NO SAVE' if self.edit else 'READ ONLY'

    def change(self, step):
        if self.stale:
            return
        if not self.edit or self.stored:
            self.message = self.mode
            return
        block = self.live['blocks'].get(self.key)
        if self.key not in _EDITABLE or block['model'] not in self.device.models(self.key):
            self.message = 'This block or model is view only.'
            return
        if step is None:
            label, value = None, not block['on']
        else:
            if not block['on'] or not self.knobs:
                self.message = 'Select an active block with mapped controls.'
                return
            label, old = self.knobs[self.index]
            if label in SELECTOR_LABELS or not 0 <= old <= 100:
                self.message = 'This control is view only.'
                return
            value = max(0, min(100, old + step))
            if value == old:
                self.message = 'Control at limit.'
                return
        self.stale = True
        with self.device.lock:
            _apply(self.device, self.program, self.scene, self.key, block, label, value)
            program, scene, live, _ = _read(self.device, False)
            current = live['blocks'][self.key]
            actual = current['on'] if label is None else current['knobs'].get(label)
            if ((program, scene) != (self.program, self.scene) or current['model'] != block['model']
                    or actual != value or (label is not None and not current['on'])):
                raise RuntimeError('Edit verification failed. Check the pedal.')
            self.live = live
        self.stale = False
        self.verified += 1
        self.message = f"Verified {_tag(self.key)} {label or 'on'} = {value}. Unsaved."

    def handle(self, code):
        if code in (curses.KEY_UP, curses.KEY_DOWN, ord('j'), ord('k')):
            order = self.live['chain']
            step = 1 if code in (curses.KEY_DOWN, ord('j')) else -1
            self.key = order[(order.index(self.key) + step) % len(order)]
            self.index = 0
        elif code in (curses.KEY_LEFT, curses.KEY_RIGHT, ord('h'), ord('l')):
            step = 1 if code in (curses.KEY_RIGHT, ord('l')) else -1
            self.index = (self.index + step) % max(1, len(self.knobs))
        elif code == ord('r'):
            self.refresh(bool(self.stored))
        elif code == ord('c') and not self.stale:
            self.refresh(not self.stored)
        elif code in _STEP or code == ord(' '):
            self.change(_STEP.get(code))

    def summary(self):
        return {'preset': P.preset_name(self.program), 'scene': self.scene, 'read_only': not self.edit,
                'verified_writes': self.verified, 'refresh_required': self.stale, 'saved': False}


def _row(editor, i, width):
    key = editor.live['chain'][i]
    block = editor.live['blocks'].get(key)
    stored = editor.stored
    changed = stored and (key != stored['chain'][i] or block != stored['blocks'].get(key))
    state = ('ON' if block['on'] else 'off') if block else '-'
    model = block['model'] if block else 'Volume'
    marker = ('>' if editor.key == key else ' ') + ('*' if changed else ' ')
    left = f"{marker}{i+1:2}  {_tag(key):5} {state:3} {model}"
    right = ''
    knobs = editor.knobs
    if i < len(knobs):
        label, value = knobs[i]
        right = f"{'>' if editor.index == i else ' '} {label:12} {value:3}  "
        if stored:
            original = stored['blocks'][editor.key]
            previous = original['knobs'].get(label)
            if original['model'] != editor.live['blocks'][editor.key]['model'] or previous is None:
                right += 'n/a'
            else:
                right += f"{previous:3}  {value-previous:+4}"
        elif label in SELECTOR_LABELS or value > 100:
            right += 'view only'
        else:
            size = min(40, width - _SPLIT - 26)
            filled = round(size * value / 100)
            right += '[' + '=' * filled + ' ' * (size - filled) + ']'
    return f'{left[:_SPLIT-1]:<{_SPLIT}}| {right}'


def _lines(editor, height, width):
    if height < _MIN_ROWS or width < _MIN_COLS:
        return [f'Enlarge to {_MIN_COLS}x{_MIN_ROWS} or press q to quit.'[:max(0, width-1)]]
    address = f"{P.preset_name(editor.program)}  {editor.live['name']:<16}  Scene field {editor.scene}"
    heading = f" MG-30    {address}    {editor.mode}"
    detail = 'LIVE  SAVED  DIFF' if editor.stored else 'LIVE  LEVEL'
    controls = _tag(editor.key) + ' KNOBS'
    lines = [heading, f"      CHAIN     MODEL             |   {controls:12} {detail}"]
    lines.extend(_row(editor, i, width) for i in range(len(P.CHAIN_NAMES)))
    if editor.stored:
        original = editor.stored['blocks'].get(editor.key)
        model = f"{original['model']} ({'on' if original['on'] else 'off'})" if original else 'Volume'
        context = f" * changed   Stored {_tag(editor.key)}  {model}   {editor.stored['name']}"
    else:
        context = f" {_tag(editor.key)} controls    {editor.verified} verified changes    Changes stay in the edit buffer"
    lines += [context, ' ' + editor.message, ' Up/Down block   Left/Right control   r refresh   c compare   q quit',
              ' +/- step   [ ] step by 5   Space toggle' if editor.edit and not editor.stored and not editor.stale
              else ' Viewing only. No changes are sent.']
    return [''.join(c if ' ' <= c <= '~' else '?' for c in line[:width-1]) for line in lines]


def _display(screen, device, edit):
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    editor = _Editor(device, edit)
    while True:
        height, width = screen.getmaxyx()
        lines = _lines(editor, height, width)
        screen.erase()
        try:
            for i, line in enumerate(lines):
                screen.addstr(i, 0, line, curses.A_BOLD if i in (0, 1, 15) else curses.A_NORMAL)
                if line.startswith('>'):
                    screen.chgat(i, 0, _SPLIT, curses.A_REVERSE)
                if line[_SPLIT+2:].startswith('>'):
                    screen.chgat(i, _SPLIT+2, len(line)-_SPLIT-2, curses.A_REVERSE)
            screen.refresh()
        except curses.error:
            # A resize between measurement and draw must never enable a blind edit.
            if screen.getmaxyx() != (height, width):
                continue
            raise
        code = screen.getch()
        if code in (ord('q'), 27, -1):
            return editor.summary()
        if len(lines) == 1 or screen.getmaxyx() != (height, width):
            continue
        try:
            editor.handle(code)
        except (RuntimeError, ValueError, OSError) as exc:
            editor.stale = True
            editor.message = f'Check pedal, then r. {exc}'


def run_editor(device, edit=False) -> dict:
    """Open the terminal while the caller owns the MIDI connection."""
    require_terminal()
    try:
        return curses.wrapper(_display, device, edit)
    except curses.error as exc:
        raise RuntimeError('Terminal could not display the editor. Check TERM and window size.') from exc
    except KeyboardInterrupt as exc:
        raise RuntimeError('Editor interrupted. Check the edit buffer before continuing.') from exc
