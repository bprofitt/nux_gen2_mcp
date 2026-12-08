"""Bounded MIDI transactions and private, timestamped wire captures."""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path


class MidiTransport:
    def __init__(self, hint=None, capture=None):
        import mido
        self.lock = threading.RLock()
        self.events = []
        self.capture = Path(capture) if capture else None
        if self.capture:
            if (self.capture / 'traffic.jsonl').exists():
                self.capture = self.capture / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')
            self.capture.mkdir(parents=True, exist_ok=True)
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
        self.events.append(event)
        if self.capture:
            with (self.capture / 'traffic.jsonl').open('a') as f:
                f.write(json.dumps(event) + '\n')
            if msg.type == 'sysex':
                (self.capture / f'{len(self.events):05d}-{direction}.syx').write_bytes(raw)

    def send(self, msg):
        with self.lock:
            self.output.send(msg)
            self.record('tx', msg)
            time.sleep(.04)

    def query(self, data, predicate, timeout=1.0, retries=1):
        import mido
        if not 0 < timeout <= 10 or not 0 <= retries <= 3:
            raise ValueError('timeout must be (0,10], retries 0..3')
        with self.lock:
            for attempt in range(retries + 1):
                for msg in self.input.iter_pending():
                    self.record('rx-stale', msg)
                self.send(mido.Message('sysex', data=data))
                deadline = time.monotonic() + timeout
                received = []
                while time.monotonic() < deadline:
                    msg = self.input.poll()
                    if msg is None:
                        time.sleep(.005)
                        continue
                    self.record('rx', msg)
                    received.append(msg.hex())
                    if msg.type == 'sysex' and predicate(list(msg.data)):
                        return list(msg.data)
            raise TimeoutError(f'No matching response after {retries + 1} attempt(s); '
                               f'TX={bytes(data).hex(" ")}; RX={received}')

    def close(self):
        self.input.close()
        self.output.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
