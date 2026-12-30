"""One stored GEN2 preset and its paired cabinet in a private JSON archive.

The preset payloads and raw IR retain their individual backup formats. Verification
covers both. Recovery deliberately writes exactly one explicitly selected component.
"""
from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import dataclass
from pathlib import Path

from . import protocol as P
from .ir import IRReader, decode_ir_backup
from .storage import new_backup, read_json, write_json
from .write_policy import permit_ir, permit_preset

_FORMAT = 'mg30-gen2-tone-v1'
_IDENTITY = {'model': 'MG-30', 'firmware': 'v6.0.5'}


def _checksum(body):
    encoded = json.dumps(body, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(encoded.encode('ascii')).hexdigest()


@dataclass(frozen=True)
class _Tone:
    parts: list[list[int]]
    ir: dict
    audio: bytes
    graph: bytes
    metadata: dict

    @property
    def label(self):
        return P.preset_name(self.metadata['slot'])

    @property
    def custom_parts(self):
        return [i for i, part in enumerate(self.parts) if P.get_block_switch(part, 'ir') == (20, True)]

    @property
    def ir_blocker(self):
        # Raw backups preserve even empty or damaged data. The transfer layer
        # independently enforces the same audio limits before any write.
        if self.metadata['status'] != 1:
            return 'Cannot clear an IR slot from an empty backup'
        values = struct.unpack('<2048f', self.audio)
        if not any(values) or not all(abs(v) <= 16 for v in values):
            return 'Archived IR contains unsafe or silent samples'
        return None

    def summary(self):
        return {'preset': self.label, 'name': P.get_name(self.parts[0]),
                'custom_ir_parts': self.custom_parts, 'ir_slot': self.metadata['slot'],
                'ir_name': self.metadata['name'], 'ir_occupied': bool(self.metadata['status']),
                'ir_restore_blocker': self.ir_blocker}

    def record(self):
        body = {'format': _FORMAT, 'identity': _IDENTITY,
                'preset': {self.label: self.parts}, 'ir': self.ir}
        return {**body, 'sha256': _checksum(body)}


def _validated(presets, ir):
    if not isinstance(ir, dict) or 'backup_sha256' not in ir:
        raise ValueError('Expected a complete IR backup including its metadata checksum')
    audio, graph, metadata = decode_ir_backup(ir)
    label = P.preset_name(metadata['slot'])
    if not isinstance(presets, dict) or list(presets) != [label]:
        raise ValueError('Expected exactly one preset matching the paired IR slot')
    parts = presets[label]
    P.validate_preset(parts, P.CMD_PRESET, metadata['slot'])
    return _Tone(parts, ir, audio, graph, metadata)


def _load(archive):
    body = read_json(archive, limit=256 * 1024, label='tone archive')
    return _validate_record(body)


def read_tone_parts(record):
    """Return the preset only after checking the whole archive."""
    return _validate_record(dict(record)).parts


def read_tone_audio(record):
    """Extract the cabinet for offline analysis from an intact archive."""
    tone = _validate_record(dict(record))
    if tone.metadata['status'] != 1:
        raise ValueError('Cannot analyze an empty paired IR slot')
    return tone.audio


def _validate_record(body):
    digest = body.pop('sha256', None)
    if set(body) != {'format', 'identity', 'preset', 'ir'} or body['format'] != _FORMAT:
        raise ValueError('Expected an MG-30 GEN2 tone archive')
    if body['identity'] != _IDENTITY:
        raise ValueError('Tone archive requires original MG-30 firmware v6.0.5')
    if digest != _checksum(body):
        raise ValueError('Tone archive checksum mismatch')
    return _validated(body['preset'], body['ir'])


def _snapshot(device, program):
    """Check that the preset and IR directory stay stable during the block reads."""
    device.ensure_gen2()
    reader = IRReader(device.transport)
    parts = device.read_preset(P.CMD_PRESET, program)
    tone = _validated({P.preset_name(program): parts}, reader.backup(program))
    if (reader.metadata(program) != tone.metadata
            or device.read_preset(P.CMD_PRESET, program) != parts):
        raise RuntimeError('Stored preset or IR metadata changed during the tone read. Try again.')
    return tone


def backup_tone(device, preset, output=None):
    """Read one stored preset and the entire paired IR, including an unused slot."""
    program = P.preset_program(preset)
    path = (Path(output).expanduser() if output else new_backup(f'tone_{P.preset_name(program)}')).absolute()
    if path.exists() or path.is_symlink():
        raise FileExistsError(f'Tone archive already exists: {path}')
    with device.lock:
        tone = _snapshot(device, program)
    record = tone.record()
    write_json(path, record)
    return {'backup': str(path), 'sha256': record['sha256'], **tone.summary()}


def inspect_tone(archive):
    """Validate both components offline. Do not echo preset or IR payloads."""
    tone = _load(archive)
    return {'format': _FORMAT, 'identity': dict(_IDENTITY), 'sha256': tone.record()['sha256'],
            'checksum_verified': True, **tone.summary()}


def _preset_blocker(saved, current):
    if not saved.custom_parts:
        return None
    if saved.ir_blocker:
        return 'Archived preset enables a custom IR with no usable archived audio'
    if current.metadata['status'] != 1 or current.audio != saved.audio:
        return 'Restore the paired IR first. The preset enables different custom IR audio.'
    return None


def _step(component, target, blocker, replace=False):
    try:
        (permit_ir if component == 'ir' else permit_preset)(target)
    except (RuntimeError, ValueError) as exc:
        blocker = str(exc)
    return {'component': component, 'action': 'blocked' if blocker else 'restore',
            'reason': blocker, 'replace_required': replace}


def compare_tone(device, archive, target=None):
    """Read-only byte comparison plus a recovery plan, including scratch restrictions."""
    saved = _load(archive)
    program = saved.metadata['slot'] if target is None else P.preset_program(target)
    with device.lock:
        current = _snapshot(device, program)
    # A copy to another slot must preserve payloads, not source addresses.
    parts = [i for i in range(P.PARTS) if saved.parts[i][7:] != current.parts[i][7:]]
    checks = {'audio': current.audio == saved.audio, 'graph': current.graph == saved.graph,
              'metadata': current.metadata['raw_hex'] == saved.metadata['raw_hex']}
    ir_mismatches = [key for key, passed in checks.items() if not passed]
    plan = []
    if ir_mismatches:
        plan.append(_step('ir', program, saved.ir_blocker,
                          replace=not saved.ir_blocker and current.metadata['status'] == 1))
    if parts:
        plan.append(_step('preset', program, _preset_blocker(saved, current)))
    return {'source': saved.summary(), 'target': current.summary(), 'verified': not plan,
            'mismatched_parts': parts, 'ir_mismatches': ir_mismatches, 'plan': plan}


def restore_tone_component(device, archive, target, component, *, replace=False):
    """Restore one component with the existing exclusive backups and full readback."""
    program = P.preset_program(target)
    if component not in ('ir', 'preset'):
        raise ValueError('Choose exactly one component: ir or preset')
    if type(replace) is not bool or (replace and component != 'ir'):
        raise ValueError('replace is an IR-only boolean flag')
    (permit_ir if component == 'ir' else permit_preset)(program)
    saved = _load(archive)
    with device.lock:
        if component == 'ir':
            if saved.ir_blocker:
                raise ValueError(saved.ir_blocker)
            device.ensure_gen2()
            result = IRReader(device.transport).restore_record(
                program, saved.ir, new_backup(f'ir_before_restore_{program}'), replace=replace)
        else:
            device.ensure_gen2()
            if not device._mismatched_parts(program, saved.parts):
                result = {'unchanged': True, 'verified': True, 'backup': None}
            else:
                if saved.custom_parts:
                    blocker = _preset_blocker(saved, _snapshot(device, program))
                    if blocker:
                        raise ValueError(blocker)
                result = device.write_preset(program, saved.parts)
    return {'source': saved.label, 'target': P.preset_name(program), 'component': component, **result}
