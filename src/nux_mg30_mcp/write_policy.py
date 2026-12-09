"""Optional qualification restrictions; normal operation is slot-directed."""
import os

from . import protocol as P


def permit_preset(program: int) -> None:
    P.preset_name(program)
    mode = os.environ.get('MG30_WRITE_MODE', 'normal')
    if mode not in ('normal', 'scratch'):
        raise ValueError('MG30_WRITE_MODE must be normal or scratch')
    if mode == 'normal':
        return
    labels = os.environ.get('MG30_SCRATCH_SLOTS', os.environ.get('MG30_SCRATCH_PRESET', ''))
    allowed = {P.preset_program(s.strip()) for s in labels.split(',') if s.strip()}
    if program not in allowed:
        raise RuntimeError('Preset destination is outside MG30_SCRATCH_SLOTS')


def permit_ir(slot: int) -> None:
    from .ir import validate_slot
    validate_slot(slot)
    mode = os.environ.get('MG30_WRITE_MODE', 'normal')
    if mode not in ('normal', 'scratch'):
        raise ValueError('MG30_WRITE_MODE must be normal or scratch')
    if mode == 'normal':
        return
    labels = os.environ.get('MG30_SCRATCH_SLOTS', '')
    allowed = {P.preset_program(s.strip()) for s in labels.split(',') if s.strip()}
    legacy = os.environ.get('MG30_SCRATCH_IR', '')
    allowed.update(int(s.strip()) for s in legacy.split(',') if s.strip())
    if slot not in allowed:
        raise RuntimeError('IR destination is outside MG30_SCRATCH_SLOTS / MG30_SCRATCH_IR')
