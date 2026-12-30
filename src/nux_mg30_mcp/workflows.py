"""Single-destination operations shared by CLI and MCP."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from . import __version__
from . import protocol as P
from .ir import IRReader, validate_slot
from .ir_conversion import load_prepared
from .ir_library import library_root
from .storage import data_dir, new_backup
from .write_policy import describe_policy, permit_ir, permit_preset


def controller_info():
    """Report the configuration of this process without connecting or creating files."""
    root = library_root().absolute()
    return {
        'version': __version__, 'python': sys.executable, 'write_policy': describe_policy(),
        'data_dir': str(data_dir(create=False)), 'ir_library': str(root),
        'ir_library_available': root.is_dir(),
        'nam2namb_available': bool(shutil.which(os.environ.get('MG30_NAM2NAMB', 'nam2namb'))),
        'nam_upload_enabled': False,
        'local_video_decoder_available': bool(shutil.which('ffmpeg')),
        'ir_index_available': (data_dir(create=False) / 'ir-catalogue-v1.sqlite3').is_file(),
    }


def ir_reader(device):
    device.ensure_gen2()
    return IRReader(device.transport)


def upload_ir(device, slot, prepared_file, name, backup_file=None, *, replace=False):
    permit_ir(slot)
    main, graph = load_prepared(prepared_file)
    return ir_reader(device).upload(slot, main, graph, name, backup_file or new_backup(f'ir_{slot}'),
                                    replace=replace)


def restore_ir(device, slot, source, backup_file=None, *, replace=False):
    permit_ir(slot)
    return ir_reader(device).restore(slot, Path(source).expanduser(),
                                     backup_file or new_backup(f'ir_before_restore_{slot}'), replace=replace)


def save_current(device, preset, name='', ir_slot=None):
    """Save just the requested target. Optional IR association is strictly paired."""
    program = P.preset_program(preset)
    permit_preset(program)
    edits = P.name_slots(name) if name else {}
    if ir_slot is not None:
        validate_slot(ir_slot)
        if program != ir_slot:
            raise ValueError('Per-preset IR slot must equal destination program number')
        device.select_custom_ir(ir_slot)
    parts = device.read_current()
    if ir_slot is not None:
        if any(part[5] != program for part in parts):
            raise RuntimeError('Active preset changed after IR selection. Save cancelled')
        # Qualify the active edit buffer only. Other parts may legitimately differ.
        if P.get_block_switch(parts[device.scene], 'ir') != (20, True):
            raise RuntimeError('Paired custom IR is no longer active. Save cancelled')
    if edits:
        parts = [P.set_slots(part, edits) for part in parts]
    result = device.write_preset(program, parts)
    if ir_slot is not None:
        result['ir_slot'] = ir_slot
    return result


def rename_preset(device, preset, name):
    program = P.preset_program(preset)
    permit_preset(program)
    edits = P.name_slots(name)
    device.ensure()
    parts = device.read_preset(P.CMD_PRESET, program)
    return device.write_preset(program, [P.set_slots(d, edits) for d in parts])
