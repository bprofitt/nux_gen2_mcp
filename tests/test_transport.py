"""Offline port and clock tests for bounded foreground transactions."""
import json
from collections import deque

import mido
import pytest

from nux_mg30_mcp import transport
from nux_mg30_mcp.transport import MidiTransport


class Clock:
    def __init__(self):
        self.elapsed = 0

    def monotonic(self):
        return self.elapsed

    def time(self):
        return 1234567890 + self.elapsed

    def sleep(self, seconds):
        self.elapsed += seconds


class Port:
    def __init__(self):
        self.inbox = deque()
        self.sent = []
        self.after_send = []
        self.closed = False

    def send(self, msg):
        self.sent.append(msg)
        self.inbox.extend(self.after_send)

    def poll(self):
        return self.inbox.popleft() if self.inbox else None

    def close(self):
        self.closed = True


@pytest.fixture
def port(monkeypatch):
    device = Port()
    monkeypatch.setattr(transport, 'time', Clock())
    monkeypatch.setattr(mido, 'get_output_names', lambda: ['MG-30 fixture'])
    monkeypatch.setattr(mido, 'get_input_names', lambda: ['MG-30 fixture'])
    monkeypatch.setattr(mido, 'open_output', lambda name: device)
    monkeypatch.setattr(mido, 'open_input', lambda name: device)
    return device


def sysex(*data):
    return mido.Message('sysex', data=data)


def test_matching_reply_must_follow_current_request(port):
    port.inbox.append(sysex(42, 0))
    port.after_send.extend([mido.Message('clock'), sysex(3, 0), sysex(42, 1)])
    with MidiTransport() as midi:
        assert midi.query([1], lambda data: data[0] == 42) == [42, 1]
        assert [e['direction'] for e in midi.events] == ['rx-stale', 'tx', 'rx', 'rx', 'rx']
    assert port.sent == [sysex(1)] and port.closed


def test_timeout_counts_replies_and_keeps_payloads_private(port):
    port.after_send = [sysex(0x33, 0x44), mido.Message('clock')]
    with MidiTransport() as midi, pytest.raises(TimeoutError) as error:
        midi.query([0x11, 0x22], lambda _: False, timeout=.2, retries=2)
    assert len(port.sent) == 3
    assert transport.time.elapsed == pytest.approx(3 * (.04 + .2))
    text = str(error.value)
    assert '3 attempt' in text and '6 unrelated' in text
    assert '11 22' not in text and '33 44' not in text


def test_continuous_stale_stream_never_sends(port, monkeypatch):
    monkeypatch.setattr(transport, '_STALE_LIMIT', 3)
    port.poll = lambda: mido.Message('clock')
    with MidiTransport() as midi, pytest.raises(TimeoutError, match='drain'):
        midi.query([1], lambda _: True)
    assert not port.sent and len(midi.events) == 3


def test_foreground_collect_is_passive_and_bounded(port, monkeypatch):
    messages = [mido.Message('control_change', control=1, value=2), sysex(3)]
    port.inbox.extend(messages)
    with MidiTransport() as midi:
        start = transport.time.time()
        assert midi.collect(.05) == [(start, m) for m in messages]
        assert transport.time.elapsed == pytest.approx(.05)
        assert not port.sent and all(e['direction'] == 'rx' for e in midi.events)
        for duration in (-1, 0, float('nan'), 55.01, True):
            with pytest.raises(ValueError):
                midi.collect(duration)
        monkeypatch.setattr(transport, '_COLLECT_LIMIT', 2)
        port.poll = lambda: mido.Message('clock')
        with pytest.raises(RuntimeError, match='exceeded'):
            midi.collect(55)


def test_bounded_history_retains_each_private_capture(port, monkeypatch, tmp_path):
    monkeypatch.setattr(transport, '_HISTORY_LIMIT', 2)
    with MidiTransport(capture=tmp_path) as midi:
        for i in range(5):
            midi.record('rx', sysex(i))
        assert len(midi.events) == 2
        events = [json.loads(line) for line in (tmp_path / 'traffic.jsonl').read_text().splitlines()]
        assert list(midi.events) == events[-2:]
        for i in range(5):
            path = tmp_path / f'{i+1:05d}-rx.syx'
            assert path.read_bytes() == bytes(sysex(i).bytes())
        assert all(path.stat().st_mode & 0o077 == 0 for path in tmp_path.iterdir())
    with MidiTransport(capture=tmp_path) as midi:
        assert midi.capture.parent == tmp_path
        midi.record('rx', sysex(6))
    assert (tmp_path / '00001-rx.syx').read_bytes() == bytes(sysex(0).bytes())
