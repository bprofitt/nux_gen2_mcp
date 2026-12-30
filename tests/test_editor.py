"""Offline screen, session and edit tests using one simulated stock MG-30."""
import curses
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nux_mg30_mcp import editor
from nux_mg30_mcp import protocol as P
from nux_mg30_mcp.device import MG30

PART = Path(__file__).parent / 'fixtures' / 'gen2' / 'current0.json'


class Pedal:
    """Only permit amp gain, EQ 100 Hz and amp bypass changes on this fixture."""

    def __init__(self):
        self.live = json.loads(PART.read_text())
        self.stored = self.live.copy()
        self.program = 24
        self.scene = 0
        self.writes = []
        self.after = None
        self.commands = []

    def query(self, data, predicate):
        command = data[3]
        self.commands.append(command)
        if command == 0x15:
            assert data == P.HEADER + [0x15, P.OP_READ]
            result = P.HEADER + [0x15, P.OP_DATA, self.program, 0, 0, self.scene, 0, 0, 0, 0]
        else:
            assert command in (P.CMD_CURRENT, P.CMD_PRESET)
            assert data == P.read_request(command, self.program, self.scene)
            result = (self.live if command == P.CMD_CURRENT else self.stored).copy()
            result[3], result[5], result[6] = command, self.program, self.scene
        assert predicate(result)
        return result

    def send(self, message):
        assert message.type == 'control_change'
        self.writes.append((message.control, message.value))
        slot = {24: 28, 32: 37, 3: 3}[message.control]
        self.live = P.set_slots(self.live, {slot: message.value})
        if self.after:
            self.after(self)


@pytest.fixture
def device(monkeypatch):
    monkeypatch.delenv('MG30_DEVICE_MAP', raising=False)
    monkeypatch.setattr(MG30, 'connect', lambda *_: pytest.fail('unexpected hardware access'))
    dev = MG30()
    dev.transport = dev.port = Pedal()
    dev.identity = {'model': 'MG-30', 'firmware': 'v6.0.5'}
    return dev


def test_screen_order_controls_compare_and_read_only_default(device):
    pedal = device.transport
    pedal.live = P.set_slots(pedal.live, {28: 44})
    view = editor._Editor(device)
    lines = editor._lines(view, 18, 76)
    assert len(lines) == 18 and all(len(line) < 76 for line in lines)
    assert '07A' in lines[0] and 'GEN2 fixture' in lines[0] and 'READ ONLY' in lines[0]
    assert 'AMP' in lines[5] and 'Dual Rect' in lines[5]
    assert 'Volume' in lines[13] and 'gain' in lines[2] and '44' in lines[2]
    assert 'c compare' in lines[16]
    assert len(editor._lines(view, 10, 200)) == 1
    assert len(editor._lines(view, 25, 30)) == 1
    for code in (ord('+'), ord(' '), ord('c'), ord(']')):
        view.handle(code)
    comparison = editor._lines(view, 24, 80)
    assert 'COMPARE' in comparison[0] and 'SAVED' in comparison[1]
    assert '42' in comparison[2] and '+2' in comparison[2] and '>*' in comparison[5]
    assert not pedal.writes and pedal.commands.count(P.CMD_PRESET) == 1
    view.handle(curses.KEY_LEFT)
    assert view.index == 7
    view.handle(curses.KEY_DOWN)
    assert view.key == 'eq' and view.index == 0
    view.handle(curses.KEY_RIGHT)
    assert view.index == 1
    view.handle(curses.KEY_UP)
    assert view.key == 'amp'


def test_named_verified_temporary_changes_and_no_edit_in_compare_mode(device):
    pedal = device.transport
    stored = pedal.stored.copy()
    view = editor._Editor(device, True)
    for code in '+] - +j[c+ ':
        view.handle(ord(code))
    assert pedal.writes == [(24, 43), (24, 48), (3, 80), (3, 16), (24, 49), (32, 45)]
    assert view.summary() == {'preset': '07A', 'scene': 0, 'read_only': False,
                              'verified_writes': 6, 'saved': False, 'refresh_required': False}
    assert view.live['blocks']['amp']['knobs']['gain'] == 49
    assert view.live['blocks']['eq']['knobs']['100'] == 45
    assert pedal.stored == stored and 'COMPARE' in view.mode


def test_selectors_ir_unknown_and_unmapped_are_view_only(device):
    pedal = device.transport
    pedal.live = P.set_slots(pedal.live, {3: 62, 9: 20})
    view = editor._Editor(device, True)
    for key in ('amp', 'ir', 'wah', 'sendreturn', 'vol'):
        view.key = key
        view.handle(ord(' '))
        view.handle(ord('+'))
    view.key = 'dly'
    view.handle(curses.KEY_LEFT)
    assert view.knobs[view.index][0] == 'subd'
    view.handle(ord('+'))
    assert not pedal.writes


@pytest.mark.parametrize('change', ['program', 'scene', 'model', 'bypass', 'knob', 'mapping'])
def test_guard_changes_before_sending(device, change):
    pedal = device.transport
    view = editor._Editor(device, True)
    if change == 'mapping':
        device.map['blocks']['amp']['knob_ccs'][0] = 77
    elif change == 'program':
        pedal.program += 1
    elif change == 'scene':
        pedal.scene = 1
    else:
        pedal.live = P.set_slots(pedal.live, {'model': {3: 1}, 'bypass': {3: 80}, 'knob': {28: 10}}[change])
    with pytest.raises((RuntimeError, ValueError)):
        view.handle(ord('+'))
    assert view.stale and not pedal.writes
    view.handle(ord(' '))
    assert not pedal.writes


@pytest.mark.parametrize('change', ['program', 'scene', 'model', 'gain'])
def test_uncertain_readback_blocks_follow_up_until_manual_refresh(device, change):
    pedal = device.transport
    view = editor._Editor(device, True)

    def external(pedal):
        if change == 'program':
            pedal.program = 1
        elif change == 'scene':
            pedal.scene = 2
        else:
            pedal.live = P.set_slots(pedal.live, {3: 1} if change == 'model' else {28: 99})

    pedal.after = external
    with pytest.raises(RuntimeError):
        view.handle(ord('+'))
    assert view.stale and view.verified == 0
    view.handle(ord('-'))
    assert pedal.writes == [(24, 43)]
    pedal.after = None
    view.handle(ord('r'))
    assert not view.stale
    view.handle(ord('-'))
    assert view.verified == 1


def test_limits_refresh_and_identification(device):
    pedal = device.transport
    pedal.live = P.set_slots(pedal.live, {28: 100})
    view = editor._Editor(device, True)
    view.handle(ord(']'))
    assert not pedal.writes
    pedal.live = P.set_slots(pedal.live, {28: 1})
    view.handle(ord('r'))
    view.handle(ord('['))
    assert pedal.writes == [(24, 0)]
    with pytest.raises(ValueError):
        editor._Editor(device, 'yes')
    device.identity['firmware'] = 'v5.0.2'
    with pytest.raises(RuntimeError):
        editor._Editor(device)


class Screen:
    def __init__(self, keys):
        self.keys = iter(keys)
        self.size = (12, 30)
        self.lines = {}

    def getmaxyx(self):
        return self.size

    def erase(self):
        self.lines.clear()

    def addstr(self, y, x, text, attr):
        assert y < self.size[0] and len(text) + x < self.size[1]
        self.lines[y] = text

    def chgat(self, y, x, length, attr):
        assert x + length <= len(self.lines[y])

    def refresh(self):
        assert self.lines

    def getch(self):
        code = next(self.keys)
        if code == curses.KEY_RESIZE:
            self.size = (24, 80)
        return code


def test_no_tty_resize_and_cleanup(device, monkeypatch):
    monkeypatch.setattr(editor.sys, 'stdin', SimpleNamespace(isatty=lambda: False))
    with pytest.raises(RuntimeError, match='interactive terminal'):
        editor.run_editor(device, True)
    assert not device.transport.commands
    monkeypatch.setattr(editor, 'require_terminal', lambda: None)
    screen = Screen([ord('+'), curses.KEY_RESIZE, ord('+'), ord('q')])
    closed = []

    def wrapper(callback, *args):
        try:
            return callback(screen, *args)
        finally:
            closed.append(True)

    monkeypatch.setattr(curses, 'wrapper', wrapper)
    monkeypatch.setattr(curses, 'curs_set', lambda *_: None)
    result = editor.run_editor(device, True)
    assert result['verified_writes'] == 1 and device.transport.writes == [(24, 43)]
    assert closed == [True]
    screen.keys = iter([ord('+'), ord('+'), ord('q')])
    device.transport.after = lambda _: (_ for _ in ()).throw(TimeoutError('No reply'))
    result = editor.run_editor(device, True)
    assert len(device.transport.writes) == 2 and result['refresh_required']
    assert 'STALE' in screen.lines[0] and 'No reply' in screen.lines[15]
    device.identity = {}
    with pytest.raises(RuntimeError):
        editor.run_editor(device)
    assert closed == [True] * 3
