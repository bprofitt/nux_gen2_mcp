"""Bounded MIDI transactions and private, timestamped wire captures."""
from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

_HISTORY_LIMIT = 2048
_STALE_LIMIT = 256
_COLLECT_LIMIT = 20_000


def _private_file(name, flags):
    return os.open(name, flags | getattr(os, 'O_NOFOLLOW', 0), 0o600)


class MidiTransport:
    def __init__(self, hint=None, capture=None):
        import mido
        self.lock = threading.RLock()
        self.events = deque(maxlen=_HISTORY_LIMIT)
        self._event_count = 0
        self.capture = Path(capture).expanduser() if capture else None
        if self.capture:
            if (self.capture / 'traffic.jsonl').exists() or any(self.capture.glob('*.syx')):
                self.capture = self.capture / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')
            self.capture.mkdir(mode=0o700, parents=True, exist_ok=True)
        names = mido.get_output_names()
        matches = [n for n in names if (hint.lower() in n.lower() if hint else
                   any(h in n.lower() for h in ('mg-30', 'mg30')))]
        if len(matches) != 1:
            raise RuntimeError(f'Expected one MG-30 output, found {matches}; available: {names}')
        self.name = matches[0]
        if self.name not in mido.get_input_names():
            raise RuntimeError(f'No matching MIDI input for {self.name}')
        self.input = mido.open_input(self.name)
        try:
            self.output = mido.open_output(self.name)
        except Exception:
            self.input.close()
            raise

    def record(self, direction, msg):
        raw = bytes(msg.bytes())
        event = {'utc': datetime.now(timezone.utc).isoformat(),
                 'monotonic': time.monotonic(), 'direction': direction,
                 'hex': raw.hex(' ')}
        with self.lock:
            self.events.append(event)
            # Capture filenames must not wrap when old in-memory events expire.
            self._event_count += 1
            if self.capture:
                mode = 'x' if self._event_count == 1 else 'a'
                with open(self.capture / 'traffic.jsonl', mode, encoding='utf-8', opener=_private_file) as f:
                    f.write(json.dumps(event) + '\n')
                if msg.type == 'sysex':
                    path = self.capture / f'{self._event_count:05d}-{direction}.syx'
                    with open(path, 'xb', opener=_private_file) as f:
                        f.write(raw)

    def send(self, msg):
        with self.lock:
            self.output.send(msg)
            self.record('tx', msg)
            time.sleep(.04)

    def _discard_stale(self):
        # A continuous stream must neither hang this transaction nor allow
        # a queued reply to be mistaken for the response to a new request.
        deadline = time.monotonic() + 0.1
        for _ in range(_STALE_LIMIT):
            msg = self.input.poll()
            if msg is None:
                return
            self.record('rx-stale', msg)
            if time.monotonic() >= deadline:
                break
        raise TimeoutError('MIDI input did not drain. No request sent on this attempt')

    def _receive(self, seconds):
        deadline = time.monotonic() + seconds
        while (remaining := deadline - time.monotonic()) > 0:
            msg = self.input.poll()
            if msg is None:
                time.sleep(min(.005, remaining))
                continue
            self.record('rx', msg)
            yield msg

    def collect(self, seconds):
        """Passively poll incoming MIDI, returning (wall-clock timestamp, message) pairs."""
        if type(seconds) not in (int, float) or not 0 < seconds <= 55:
            raise ValueError('MIDI collection requires 0 < seconds <= 55')
        with self.lock:
            collected = []
            for msg in self._receive(seconds):
                if len(collected) >= _COLLECT_LIMIT:
                    raise RuntimeError(f'MIDI collection exceeded {_COLLECT_LIMIT} messages')
                collected.append((time.time(), msg))
            return collected

    def query(self, data, predicate, timeout=1.0, retries=1):
        import mido
        if (type(timeout) not in (int, float) or not 0 < timeout <= 10
                or type(retries) is not int or not 0 <= retries <= 3):
            raise ValueError('timeout must be (0,10], retries 0..3')
        with self.lock:
            received = 0
            for _ in range(retries + 1):
                self._discard_stale()
                self.send(mido.Message('sysex', data=data))
                for msg in self._receive(timeout):
                    received += 1
                    if msg.type == 'sysex' and predicate(list(msg.data)):
                        return list(msg.data)
            # Never include raw payloads (including user IRs) in MCP/CLI errors.
            raise TimeoutError(f'No matching response after {retries + 1} attempt(s). '
                               f'Received {received} unrelated message(s)')

    def close(self):
        with self.lock:
            try:
                self.input.close()
            finally:
                self.output.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
