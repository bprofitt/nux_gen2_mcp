"""Read-only inspection of original MG-30 GEN2 QuickTone .mg30patch files.

Record boundaries from P13r00/scissors tools/preset.py at 29be9dac.
The file does not establish a firmware identity or qualify a device write.
"""
from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from pathlib import Path

from . import protocol as P
from .ir import pack_pairs

# 44 bytes after the IR name are opaque. The two buffers start at 510 and 8702.
_RECORD = struct.Struct('<I142s142s142sI32s44x8192s1200s')
_MAX_BYTES = _RECORD.size * P.PRESET_COUNT


@dataclass(frozen=True)
class _Patch:
    parts: list[list[int]]
    ir_occupied: bool
    ir_name: str
    ir_sha256: str
    audio: bytes


def _part(program, index, raw):
    # The controller codec reads the low seven bits of each slot. Reject a
    # corrupt chain index or non-ASCII name before that could mask a high bit.
    if any(raw[i] >= len(P.CHAIN_NAMES) for i in P.CHAIN_SLOTS):
        raise ValueError('Invalid signal-chain index in QuickTone preset')
    if not bytes(raw[i] for i in P.NAME_SLOTS).split(b'\0', 1)[0].isascii():
        raise ValueError('QuickTone preset name must be ASCII')
    return P.HEADER + [P.CMD_PRESET, P.OP_DATA, program, index] + pack_pairs(raw)


def _read(source):
    path = Path(source).expanduser()
    if path.suffix.casefold() != '.mg30patch' or not path.is_file():
        raise ValueError('Expected a regular QuickTone .mg30patch file')
    with path.open('rb') as stream:
        data = stream.read(_MAX_BYTES + 1)
    if not data or len(data) > _MAX_BYTES or len(data) % _RECORD.size:
        raise ValueError(f'Expected 1..{P.PRESET_COUNT} complete QuickTone records of {_RECORD.size} bytes')

    patches = {}
    for program, *chunks, flag, name, audio, graph in _RECORD.iter_unpack(data):
        label = P.preset_name(program)
        if program in patches:
            raise ValueError(f'Duplicate QuickTone program {label}')
        if flag not in (0, 1):
            raise ValueError(f'Unknown QuickTone IR status {flag} in {label}')
        try:
            parts = [_part(program, i, raw) for i, raw in enumerate(chunks)]
            P.validate_preset(parts, P.CMD_PRESET, program)
        except ValueError as exc:
            raise ValueError(f'Invalid QuickTone preset {label}: {exc}') from exc
        ir_name = name.split(b'\0', 1)[0].decode('utf-8', errors='replace')
        patches[program] = _Patch(parts, bool(flag), ir_name, hashlib.sha256(audio + graph).hexdigest(), audio)
    return hashlib.sha256(data).hexdigest(), patches


def _select(patches, preset):
    if preset is None:
        if len(patches) != 1:
            raise ValueError('Choose a preset from the QuickTone bank')
        return next(iter(patches))
    program = P.preset_program(preset)
    if program not in patches:
        raise ValueError(f'{P.preset_name(program)} not found in QuickTone file')
    return program


def read_quicktone_parts(source, preset=None) -> list[list[int]]:
    """Provide one validated program to the offline preset diff codec."""
    _, patches = _read(source)
    return patches[_select(patches, preset)].parts


def read_quicktone_audio(source, preset=None) -> bytes:
    """Return the occupied cabinet payload for offline analysis only."""
    _, patches = _read(source)
    entry = patches[_select(patches, preset)]
    if not entry.ir_occupied:
        raise ValueError('Cannot analyze an empty QuickTone cabinet')
    return entry.audio


def inspect_quicktone_patch(device, source, preset=None) -> dict:
    """Summarize every program, or decode all parts of one program by its stored address."""
    digest, patches = _read(source)
    programs = patches if preset is None else [_select(patches, preset)]
    summaries = []
    for program in programs:
        patch = patches[program]
        custom = [i for i, part in enumerate(patch.parts) if P.get_block_switch(part, 'ir') == (20, True)]
        info = {'preset': P.preset_name(program), 'program': program, 'name': P.get_name(patch.parts[0]),
                'custom_ir_parts': custom, 'ir_occupied': patch.ir_occupied,
                'ir_name': patch.ir_name, 'ir_sha256': patch.ir_sha256}
        if preset is not None:
            info['decoded'] = [device.decode(part) for part in patch.parts]
        summaries.append(info)
    return {'format': 'mg30patch', 'count': len(patches), 'sha256': digest, 'presets': summaries}
