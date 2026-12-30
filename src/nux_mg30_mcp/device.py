"""MIDI connection to a NUX MG-30 and the high-level operations built on top of it."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable
from importlib import resources
from itertools import islice
from pathlib import Path
from typing import Any

from . import protocol as P
from .storage import data_dir as data_dir
from .storage import new_backup, read_json, write_json
from .write_policy import permit_preset

log = logging.getLogger("nux_mg30_mcp")

PORT_HINTS = ["MG-30", "MG30", "NUX"]
SEND_GAP_S = 0.04          # the device drops CC messages sent faster than this
REPLY_TIMEOUT_S = 1.0

BLOCK_ALIASES = {
    "compressor": "comp", "cmp": "comp",
    "effect": "efx", "drive": "efx", "dist": "efx", "boost": "efx",
    "equalizer": "eq",
    "noisegate": "ng", "noise_gate": "ng", "gate": "ng", "nr": "ng",
    "modulation": "mod",
    "delay": "dly",
    "reverb": "rvb", "rev": "rvb",
    "cab": "ir", "cabinet": "ir",
    "send_return": "sendreturn", "fxloop": "sendreturn", "sr": "sendreturn",
}
SELECTOR_LABELS = {"subd", "subd1", "subd2", "mic", "position", "updown", "mode", "range", "key",
                   "minor", "harmo", "chfl", "chvib", "boost", "hpf"}


def _norm(s: str) -> str:
    return re.sub(r"[\s\-_.]", "", str(s).lower())


def load_device_map(path: str | os.PathLike | None = None) -> dict[str, Any]:
    if path:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    return json.loads(resources.files(__package__).joinpath("data/device_map.json").read_text(encoding="utf-8"))


def _read_preset_file(path: str | os.PathLike) -> dict[str, Any]:
    # A full 128-slot bank contains 84,480 MIDI bytes before JSON formatting.
    return read_json(path, limit=4 * 1024 * 1024, label='preset')


def _backup_parts(backup_file: str | os.PathLike, program: int) -> list[list[int]]:
    data = _read_preset_file(backup_file)
    key = P.preset_name(program)
    if key not in data:
        raise ValueError(f'{key} not found in preset backup')
    P.validate_preset(data[key], P.CMD_PRESET, program)
    return data[key]


class BufferPositionChanged(RuntimeError):
    """The device changed program or scene field during a multipart read."""


class MG30:
    """Stateful connection. `live` mirrors the last known value of every CC (from the device or from us)."""

    def __init__(self, device_map: dict[str, Any] | None = None) -> None:
        self.map = device_map or load_device_map(os.environ.get("MG30_DEVICE_MAP"))
        if os.environ.get("MG30_CHANNEL"):
            self.map["channel"] = int(os.environ["MG30_CHANNEL"])
        self.lock = threading.RLock()
        self.transport = None
        self.identity = None
        self.qualification = {}
        self.port = None           # output port (anything with .send(mido.Message))
        self.inport = None
        self.port_name: str | None = None
        self.live: dict[int, int] = {}
        self.incoming: list[tuple[float, Any]] = []
        self.current_program: int | None = None

    # ------------------------------------------------------------------ MIDI
    @property
    def channel0(self) -> int:
        ch = int(self.map.get("channel", 1))
        if not 1 <= ch <= 16:
            raise ValueError(f"MIDI channel must be 1..16, got {ch}")
        return ch - 1

    @staticmethod
    def list_ports() -> list[str]:
        import mido
        return list(mido.get_output_names())

    def connect(self, hint: str | None = None) -> str:
        from .transport import MidiTransport
        self.close()
        self.identity = None
        try:
            self.transport = MidiTransport(hint or os.environ.get('MG30_PORT'), os.environ.get('MG30_CAPTURE_DIR'))
            self.port = self.transport.output
            self.inport = self.transport.input
            self.port_name = self.transport.name
            self.qualification = {'ports_open': True, 'device_responded': False,
                                  'firmware_identified': False, 'protocol_supported': False,
                                  'state_decoded': False}
            identity = self.transport.query([0x43, 0x58, 0], lambda d: d[:3] == [0x43, 0x58, 0x10])
            self.qualification['device_responded'] = True
            self.identity = P.decode_identity(identity)
            self.qualification['firmware_identified'] = True
            if self.identity['firmware'] not in ('v6.0.5', 'v5.0.2'):
                raise RuntimeError(f'Unsupported firmware: {self.identity}')
            ack = self.transport.query(P.editor_version_request(), lambda d: P.is_reply(d, 0x62, P.OP_ACK), retries=0)
            if len(ack) != 13 or ack[5] != 1:
                raise RuntimeError(f'Editor version was not accepted: {ack}')
            self.qualification['editor_negotiated'] = True
            self.refresh_position()
            self.sync_from_device()
            self.qualification['protocol_supported'] = True
            self.qualification['state_decoded'] = True
            return self.port_name
        except Exception:
            self.close()
            raise

    def refresh_position(self):
        if self.transport:
            d = self.transport.query(P.HEADER + [0x15, P.OP_READ],
                                     lambda d: P.is_reply(d, 0x15, P.OP_DATA))
            if len(d) != 13 or d[8] not in range(3):
                raise RuntimeError(f'Malformed current-preset response: {d}')
            self.current_program, self.scene = d[5], d[8]
        return self.current_program

    def close(self) -> None:
        for p in (self.port, self.inport):
            try:
                if p is not None:
                    p.close()
            except Exception:
                log.debug('Could not close MIDI port', exc_info=True)
        self.port = self.inport = None
        self.transport = None
        self.live.clear()
        self.current_program = None
        if self.qualification:
            self.qualification['ports_open'] = False
            self.qualification['state_decoded'] = False

    def ensure(self) -> None:
        if self.port is None:
            self.connect()

    def ensure_gen2(self) -> None:
        """Require the identified original MG-30 and the qualified GEN2 protocol."""
        self.ensure()
        if not self.identity or (self.identity.get('model'), self.identity.get('firmware')) != ('MG-30', 'v6.0.5'):
            raise RuntimeError('Operation requires an MG-30 with GEN2 firmware v6.0.5')

    def on_incoming(self, msg: Any) -> None:
        self.incoming.append((time.time(), msg))
        del self.incoming[:-20000]
        if msg.type == "control_change" and msg.channel == self.channel0:
            self.live[msg.control] = msg.value
        elif msg.type == "program_change" and msg.channel == self.channel0:
            self.current_program = msg.program
            # Refresh on the next operation. A background timer can race close()
            # or steal replies from a foreground transaction.

    def _send(self, msg: Any) -> None:
        with self.lock:
            self.ensure()
            if self.transport:
                self.transport.send(msg)
            else:
                self.port.send(msg)
                time.sleep(SEND_GAP_S)

    def cc(self, control: int, value: int) -> None:
        import mido
        if not (0 <= control <= 127 and 0 <= value <= 127):
            raise ValueError("CC number and value must be 0..127")
        self._send(mido.Message("control_change", channel=self.channel0, control=control, value=value))
        if self.transport:
            self.sync_from_device()
            if self.live.get(control) != value:
                raise RuntimeError(f'CC{control} readback mismatch: requested {value}, got {self.live.get(control)}')
        else:
            self.live[control] = value

    def program(self, program: int, sync: bool = True) -> None:
        import mido
        P.preset_name(program)
        self._send(mido.Message("program_change", channel=self.channel0, program=program))
        self.current_program = program
        if sync:
            time.sleep(0.15)
            self.refresh_position()
            if self.current_program != program:
                raise RuntimeError('Program change readback mismatch')
            self.sync_from_device()

    def sysex(self, data: list[int]) -> None:
        import mido
        if not all(0 <= b <= 127 for b in data):
            raise ValueError("SysEx bytes must be 0..127 (without F0/F7)")
        self._send(mido.Message("sysex", data=list(data)))

    def wait_for(self, since: float, pred: Callable[[list[int]], bool], timeout: float = REPLY_TIMEOUT_S) -> list[int] | None:
        """Wait for an incoming SysEx (received after `since`) matching pred; return its data."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.transport:
                for msg in islice(self.inport.iter_pending(), 256):
                    self.transport.record('rx', msg)
                    self.on_incoming(msg)
                    if time.monotonic() >= end:
                        break
            for t, m in reversed(self.incoming):
                if t < since:
                    break
                if m.type == "sysex" and pred(list(m.data)):
                    return list(m.data)
            time.sleep(0.01)
        return None

    # --------------------------------------------------------------- presets
    def read_part(self, cmd: int, program: int, part: int) -> list[int] | None:
        def matches(data):
            return P.is_reply(data, cmd, P.OP_DATA, program, part)

        request = P.read_request(cmd, program, part)
        if self.transport:
            d = self.transport.query(request, matches)
        else:
            t0 = time.time()
            self.sysex(request)
            d = self.wait_for(t0, matches)
            if d is None:
                return None
        P.validate_part(d)
        if not matches(d):
            raise ValueError('Unexpected preset reply for the requested program or part')
        return d

    def read_preset(self, cmd: int, program: int) -> list[list[int]]:
        parts = []
        for part in range(P.PARTS):
            d = self.read_part(cmd, program, part)
            if d is None:
                raise RuntimeError(f"no reply when reading part {part} of {P.preset_name(program)}")
            parts.append(d)
        return parts

    def read_current(self) -> list[list[int]]:
        self.ensure()
        self.refresh_position()
        program, field = self.current_program or 0, getattr(self, 'scene', None)
        parts = self.read_preset(P.CMD_CURRENT, program)
        P.validate_preset(parts, P.CMD_CURRENT, program)
        if self.transport and (self.refresh_position() != program or self.scene != field):
            raise BufferPositionChanged('Position changed during edit-buffer read. No save or export attempted.')
        return parts

    def export_preset(self, preset: int | str = 'current', output: str | os.PathLike | None = None) -> dict[str, Any]:
        """Decode and optionally export one edit buffer or stored preset, including all raw parts."""
        self.ensure()
        parts = (self.read_current() if preset == 'current'
                 else self.read_preset(P.CMD_PRESET, P.preset_program(preset)))
        result = {'identity': self.identity, 'parts': parts, 'decoded': [self.decode(d) for d in parts]}
        if preset == 'current' and self.transport:
            result['scene_field'] = self.scene
        if output is not None:
            write_json(output, result)
        return result

    def import_preset(self, file: str | os.PathLike, target: int | str) -> dict[str, Any]:
        """Import one exported preset. Only the validated raw parts are authoritative."""
        program = P.preset_program(target)
        permit_preset(program)
        data = _read_preset_file(file)
        parts = data.get('parts')
        P.validate_preset(parts)
        self.ensure()
        if not self.identity or data.get('identity') != self.identity:
            raise ValueError('Import model and firmware identity must match connected device')
        return self.write_preset(program, parts)

    def backup_presets(self, output: str | os.PathLike, first: int = 0, last: int = 127) -> dict[str, Any]:
        """Create a new slot-keyed backup of an inclusive range of stored presets."""
        P.preset_name(first)
        P.preset_name(last)
        if first > last:
            raise ValueError('first must be <= last')
        path = Path(output).expanduser()
        if path.exists():
            raise FileExistsError(f'Backup already exists: {path}')
        self.ensure()
        presets = {}
        for program in range(first, last + 1):
            parts = self.read_preset(P.CMD_PRESET, program)
            P.validate_preset(parts, P.CMD_PRESET, program)
            presets[P.preset_name(program)] = parts
        write_json(path, presets)
        return {'backup': str(path), 'presets': len(presets)}

    def restore_preset(self, backup_file: str | os.PathLike, source: int | str,
                       target: int | str | None = None) -> dict[str, Any]:
        """Validate one slot in an automatic or range backup, then restore just that slot."""
        src = P.preset_program(source)
        program = src if target in (None, '') else P.preset_program(target)
        permit_preset(program)
        return self.write_preset(program, _backup_parts(backup_file, src))

    def verify_preset(self, backup_file: str | os.PathLike, source: int | str,
                      target: int | str | None = None) -> dict[str, Any]:
        """Compare a stored slot with one backup entry without selecting or writing a preset."""
        src = P.preset_program(source)
        program = src if target in (None, '') else P.preset_program(target)
        parts = _backup_parts(backup_file, src)
        self.ensure()
        differences = self._mismatched_parts(program, parts)
        return {'source': P.preset_name(src), 'preset': P.preset_name(program),
                'verified': not differences, 'mismatched_parts': differences}

    def _mismatched_parts(self, program: int, parts: list[list[int]]) -> list[int]:
        actual = self.read_preset(P.CMD_PRESET, program)
        P.validate_preset(actual, P.CMD_PRESET, program)
        return [i for i in range(P.PARTS) if actual[i][7:] != parts[i][7:]]

    def _write_acked(self, data: list[int], matches: Callable[[list[int]], bool]) -> bool:
        if self.transport:
            # Drain stale replies. A timed-out persistent write must not be retried.
            try:
                reply = self.transport.query(data, matches, retries=0)
            except TimeoutError:
                return False
            return matches(reply)
        t0 = time.time()
        self.sysex(data)
        return self.wait_for(t0, matches) is not None

    def write_preset(self, program: int, parts: list[list[int]]) -> dict[str, Any]:
        """Back up one destination and write a consistent snapshot of all three parts."""
        permit_preset(program)
        P.validate_preset(parts)
        parts = [d.copy() for d in parts]
        with self.lock:
            label = P.preset_name(program)
            backup_path = new_backup(f'preset_{label}')
            self.backup_presets(backup_path, program, program)
            try:
                self._commit_preset(program, parts)
            except Exception as exc:
                raise RuntimeError(f'{exc}. Check {label} before retrying. Original backup: {backup_path}') from exc
            return {"preset": label, "backup": str(backup_path), "parts_acked": [True] * P.PARTS,
                    "committed": True, "verified": True, "name": P.get_name(parts[0])}

    def _commit_preset(self, program: int, parts: list[list[int]]) -> None:
        for part, d in enumerate(parts):
            if not self._write_acked(P.as_write(d, program),
                                     lambda r, p=part: P.is_reply(r, P.CMD_PRESET, P.OP_ACK, program, p)):
                raise RuntimeError(f'Write part {part} not acknowledged; stopped before commit')
        if not self._write_acked(P.commit_request(program), lambda r: P.is_reply(r, P.CMD_COMMIT, P.OP_ACK)):
            raise RuntimeError('Commit not acknowledged; persistence unknown')
        differences = self._mismatched_parts(program, parts)
        if differences:
            raise RuntimeError(f'Saved preset readback differs in part {differences[0]}; persistence not verified')

    def sync_from_device(self) -> None:
        """Read the edit buffer and refresh `live` (block models and knob values)."""
        if self.transport:
            self.refresh_position()
        d = self.read_part(P.CMD_CURRENT, self.current_program or 0, getattr(self, 'scene', 0))
        if d is None:
            raise RuntimeError('Device did not return an edit-buffer response')
        P.validate_part(d)
        self.current_program = d[5]
        for i, key in enumerate(P.BLOCK_ORDER):
            b = self.map["blocks"][key]
            self.live[b["switch_cc"]] = P.get_slot(d, i)
            for cc, slot in zip(b["knob_ccs"], P.KNOB_SLOTS[key]):
                self.live[cc] = P.get_slot(d, slot)

    def _safe_sync(self) -> None:
        try:
            self.sync_from_device()
        except Exception as e:  # noqa: BLE001
            log.debug("sync failed: %s", e)

    # ------------------------------------------------------------ semantics
    def block(self, name: str) -> tuple[str, dict[str, Any]]:
        key = BLOCK_ALIASES.get(_norm(name), _norm(name))
        if key not in self.map["blocks"]:
            raise ValueError(f"unknown block '{name}'. Blocks: {', '.join(self.map['blocks'])}")
        return key, self.map["blocks"][key]

    def models(self, key: str) -> dict[str, int]:
        return self.map["models"].get(key, {})

    def model_name(self, key: str, number: int) -> str:
        return next((n for n, i in self.models(key).items() if i == number), f"#{number}")

    def resolve_model(self, key: str, model: int | str) -> int:
        names = self.models(key)
        if type(model) is int:
            if model in names.values():
                return model
        elif isinstance(model, str):
            # "1960" is a cabinet name. Numeric IDs must match a mapped value.
            token = model.strip()
            lut = {_norm(n): i for n, i in names.items()}
            if token in names:
                return names[token]
            if token.isdecimal() and int(token) in names.values():
                return int(token)
            if not _norm(token).isdecimal() and _norm(token) in lut:
                return lut[_norm(token)]
        raise ValueError(f"unknown model '{model}' for {key}. Models: {', '.join(names)}")

    def labels_for(self, key: str, model_number: int | None = None) -> list[str]:
        by_model = self.map.get("knob_labels", {}).get(key, {})
        if model_number is None:
            sw = self.live.get(self.map["blocks"][key]["switch_cc"])
            model_number = None if sw is None else sw & P.MODEL_MASK
        if model_number is not None:
            name = self.model_name(key, model_number)
            for n, labels in by_model.items():
                if _norm(n) == _norm(name):
                    return [s.lower() for s in labels]
        return [s.lower() for s in by_model.get("_default", [])]

    def knob_cc(self, block: str, knob: int | str) -> tuple[str, int, int, str]:
        key, b = self.block(block)
        labels = self.labels_for(key)
        k = str(knob).strip().lower()
        if isinstance(knob, str) and k in labels:     # labels first: EQ bands are named "100", "1.2k"...
            idx = labels.index(k) + 1
        elif k.isdigit():
            idx = int(k)
        else:
            raise ValueError(f"{key} has no knob '{knob}'. Knobs for the current model: {labels or 'unknown'}")
        if not 1 <= idx <= len(b["knob_ccs"]):
            raise ValueError(f"{key} knobs are 1..{len(b['knob_ccs'])}, got {idx}")
        label = labels[idx - 1] if idx <= len(labels) else str(idx)
        return key, idx, b["knob_ccs"][idx - 1], label

    def set_model(self, block: str, model: int | str, on: bool = True) -> str:
        self.ensure()
        key, b = self.block(block)
        n = self.resolve_model(key, model)
        if key == 'ir' and n == 20 and on:
            self.select_custom_ir(self.refresh_position())
        else:
            self.cc(b["switch_cc"], n + (0 if on else P.BYPASS_FLAG))
        return f"{key}: {self.model_name(key, n)} (#{n}) {'ON' if on else 'OFF'}"

    def set_block(self, block: str, on: bool) -> str:
        self.ensure()
        if self.transport:
            self.sync_from_device()
        key, b = self.block(block)
        cur = self.live.get(b["switch_cc"])
        if cur is None:
            self._safe_sync()
            cur = self.live.get(b["switch_cc"])
        if cur is None:
            raise RuntimeError(f"current model of {key} is unknown; use set_model instead")
        n = cur & P.MODEL_MASK
        if key == 'ir' and n == 20 and on:
            self.select_custom_ir(self.refresh_position())
        else:
            self.cc(b["switch_cc"], n + (0 if on else P.BYPASS_FLAG))
        return f"{key}: {self.model_name(key, n)} {'ON' if on else 'OFF'}"

    def set_knob(self, block: str, knob: int | str, value: float) -> str:
        self.ensure()
        if self.transport:
            self.sync_from_device()
        key, idx, cc, label = self.knob_cc(block, knob)
        if self.transport and label in SELECTOR_LABELS:
            raise ValueError(f'Selector {key}.{label} range not yet qualified for GEN2; write disabled')
        if self.transport:
            model = self.live[self.map['blocks'][key]['switch_cc']] & P.MODEL_MASK
            if (model not in self.models(key).values() or idx > len(self.labels_for(key))
                    or label in ('', '-')):
                raise ValueError(f'Unmapped control: {key}.{knob}')
        from .patches import knob_value
        v = knob_value(value)
        self.cc(cc, v)
        return f"{key}.{label} = {v} (CC{cc})"

    def select_scene(self, scene: int) -> dict[str, Any]:
        raise NotImplementedError('GEN2 scene switching disabled: reference CC79 failed live readback qualification')

    def save_signal_chain(self, preset: int | str, order: list[str]) -> dict[str, Any]:
        """Set serial order in all three stored parts using qualified preset writes.

        This does not alter routing flags; parallel topology is not exposed.
        The persistent write policy applies before reads or writes.
        """
        program = P.preset_program(preset)
        if not isinstance(order, list) or len(order) != len(P.CHAIN_NAMES) or set(order) != set(P.CHAIN_NAMES):
            raise ValueError('Chain must contain each of the twelve block names exactly once')
        permit_preset(program)
        self.ensure()
        edits = {slot: P.CHAIN_NAMES.index(name) for slot, name in zip(P.CHAIN_SLOTS, order)}
        parts = [P.set_slots(part, edits) for part in self.read_preset(P.CMD_PRESET, program)]
        result = self.write_preset(program, parts)
        return {**result, 'chain': order, 'parts_updated': [0, 1, 2], 'parallel_routing': 'unqualified'}

    def paired_ir_metadata(self, slot: int) -> dict[str, Any]:
        """Validate firmware, current position, catalogue mapping and occupancy."""
        from .ir import IRReader, validate_slot
        validate_slot(slot)
        self.ensure_gen2()
        self.refresh_position()
        if self.current_program != slot:
            raise ValueError('Custom IR slot must match current preset; select its preset first')
        metadata = IRReader(self.transport).metadata(slot)
        if metadata['status'] != 1:
            raise ValueError('Custom IR slot is empty or has unknown status')
        if self.resolve_model('ir', 'Third-party') != 20:
            raise ValueError('Device map does not match the qualified custom IR model')
        if self.refresh_position() != slot:
            raise RuntimeError('Preset changed while checking the custom IR slot')
        return metadata

    def select_custom_ir(self, slot: int) -> dict[str, Any]:
        """Enable the current preset's paired IR without resetting an active cabinet."""
        metadata = self.paired_ir_metadata(slot)
        self.sync_from_device()
        if self.current_program != slot:
            raise RuntimeError('Preset changed while checking the custom IR slot')
        switch = self.map['blocks']['ir']['switch_cc']
        if self.live.get(switch) != 20:
            self.cc(switch, 20)
        if self.current_program != slot or self.live.get(switch) != 20:
            raise RuntimeError('Custom IR selection readback mismatch for the current preset')
        return {'preset': P.preset_name(slot), 'ir_slot': slot, 'name': metadata['name'],
                'model': 20, 'verified': True, 'saved': False}

    def apply_patch(self, patch: dict[str, Any]) -> list[str]:
        """Validate the entire patch before sending any changes."""
        from .patches import apply_patch
        return apply_patch(self, patch)

    def decode(self, part_data: list[int]) -> dict[str, Any]:
        blocks: dict[str, Any] = {}
        for key in P.BLOCK_ORDER:
            n, on = P.get_block_switch(part_data, key)
            labels = self.labels_for(key, n)
            values = P.get_knobs(part_data, key)
            if labels:
                knobs = {lab: (v & P.SWITCH_VALUE_MASK if lab in SELECTOR_LABELS else v)
                         for lab, v in zip(labels, values) if lab not in ("-", "")}
            else:
                knobs = {str(i + 1): v for i, v in enumerate(values)}
            blocks[key] = {"model": self.model_name(key, n), "on": on, "knobs": knobs}
        return {"name": P.get_name(part_data), "chain": P.get_chain(part_data), "blocks": blocks}

    def snapshot(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, b in self.map["blocks"].items():
            sw = self.live.get(b["switch_cc"])
            if sw is None:
                continue
            labels = self.labels_for(key)
            knobs = {}
            for i, cc in enumerate(b["knob_ccs"]):
                if cc in self.live and i < len(labels) and labels[i] not in ("-", ""):
                    v = self.live[cc]
                    knobs[labels[i]] = v & P.SWITCH_VALUE_MASK if labels[i] in SELECTOR_LABELS else v
            out[key] = {"model": self.model_name(key, sw & P.MODEL_MASK), "model_number": sw & P.MODEL_MASK,
                        "on": not bool(sw & P.BYPASS_FLAG),
                        "knobs": knobs}
        return out
