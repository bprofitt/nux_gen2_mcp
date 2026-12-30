"""Optional qualification restrictions. Normal operations have one explicit target."""
import os

from . import protocol as P


def _mode():
    mode = os.environ.get('MG30_WRITE_MODE', 'normal')
    if mode not in ('normal', 'scratch'):
        raise ValueError('MG30_WRITE_MODE must be normal or scratch')
    return mode


def _allowed(legacy_key):
    # An explicitly empty shared list denies all. Never let a stale legacy
    # variable silently extend the configured set of scratch destinations.
    labels = os.environ.get('MG30_SCRATCH_SLOTS', os.environ.get(legacy_key, ''))
    return {P.preset_program(s.strip()) for s in labels.split(',') if s.strip()}


def describe_policy():
    mode = _mode()
    result = {'mode': mode, 'single_destination': True, 'occupied_ir_requires_replace': True}
    if mode == 'scratch':
        result['presets'] = [P.preset_name(p) for p in sorted(_allowed('MG30_SCRATCH_PRESET'))]
        result['ir_slots'] = sorted(_allowed('MG30_SCRATCH_IR'))
    return result


def permit_preset(program: int) -> None:
    P.preset_name(program)
    if _mode() == 'scratch' and program not in _allowed('MG30_SCRATCH_PRESET'):
        raise RuntimeError('Preset destination is outside MG30_SCRATCH_SLOTS')


def permit_ir(slot: int) -> None:
    from .ir import validate_slot
    validate_slot(slot)
    if _mode() == 'scratch' and slot not in _allowed('MG30_SCRATCH_IR'):
        raise RuntimeError('IR destination is outside MG30_SCRATCH_SLOTS / MG30_SCRATCH_IR')
