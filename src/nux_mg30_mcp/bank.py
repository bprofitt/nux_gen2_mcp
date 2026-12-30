"""Private, resumable GEN2 bank reads. No selection, editing or pedal writes."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import protocol as P
from . import tone_archive
from .storage import guard_private_output, read_json, write_json

_FORMAT = 'mg30-gen2-bank-v1'
_IDENTITY = {'model': 'MG-30', 'firmware': 'v6.0.5'}
_SCOPE = ('Stored preset parts and paired IR audio, graph and metadata. '
          'No NAM, COLLECTION or edit buffer. Checksums check file integrity. '
          'Matching contents cannot identify a physical unit.')


def _sealed(body):
    encoded = json.dumps(body, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return {**body, 'sha256': hashlib.sha256(encoded.encode('ascii')).hexdigest()}


def _plan(first, last):
    P.preset_name(first)
    P.preset_name(last)
    if first > last:
        raise ValueError('Bank first program must be <= last program')
    return _sealed({'format': 'mg30-gen2-bank-plan-v1', 'identity': _IDENTITY,
                    'first': first, 'last': last})


def _filename(program):
    return P.preset_name(program) + '.json'


def _entry(path, program):
    summary = tone_archive.inspect_tone(path)
    if (not summary['checksum_verified'] or summary['identity'] != _IDENTITY
            or summary['preset'] != P.preset_name(program) or summary['ir_slot'] != program):
        raise ValueError(f'Bank archive identity or slot mismatch for {path.name}')
    return {'file': path.name, **{key: summary[key] for key in
            ('preset', 'name', 'ir_name', 'ir_occupied', 'custom_ir_parts', 'sha256')}}


def _manifest(plan, entries):
    return _sealed({'format': _FORMAT, 'identity': _IDENTITY, 'first': plan['first'],
                    'last': plan['last'], 'plan_sha256': plan['sha256'], 'index': entries})


def _scan(directory, *, private=False):
    """Validate a contiguous prefix and any final manifest without trusting stored paths."""
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError('Expected an existing bank directory without a symlink')
    if private and directory.stat().st_mode & 0o077:
        raise ValueError('Resume requires an owner-only bank directory')
    names = set()
    for path in directory.iterdir():
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError('Bank entries must be regular files without links')
        if private and path.stat().st_mode & 0o077:
            raise ValueError('Resume requires owner-only bank files')
        names.add(path.name)
    if 'plan.json' not in names:
        raise ValueError('Missing bank plan')
    plan = read_json(directory / 'plan.json', limit=4096, label='bank plan')
    if plan != _plan(plan.get('first'), plan.get('last')):
        raise ValueError('Invalid bank plan or checksum')
    programs = range(plan['first'], plan['last'] + 1)
    allowed = {'plan.json', 'manifest.json', *map(_filename, programs)}
    if names - allowed:
        raise ValueError('Unexpected files in the bank directory')
    entries = []
    for program in programs:
        name = _filename(program)
        if name in names:
            if program != plan['first'] + len(entries):
                raise ValueError('Gap in the saved bank range')
            entries.append(_entry(directory / name, program))
    complete = 'manifest.json' in names
    if complete:
        found = read_json(directory / 'manifest.json', limit=256 * 1024, label='bank manifest')
        expected = _manifest(plan, entries)
        # Compare the digest of the parsed file too. JSON booleans can compare
        # equal to integers in Python while encoding different manifest data.
        checksum = found.pop('sha256', None)
        if len(entries) != len(programs) or _sealed(found) != expected or checksum != expected['sha256']:
            raise ValueError('Bank manifest or archive checksum mismatch')
    return plan, entries, complete


def _summary(directory, plan, entries, complete):
    return {
        'format': _FORMAT, 'output': str(directory), 'first': plan['first'], 'last': plan['last'],
        'count': len(entries), 'total': plan['last'] - plan['first'] + 1,
        'complete': complete, 'verified': complete, 'available_files_verified': True,
        'manifest': str(directory / 'manifest.json') if complete else None, 'scope': _SCOPE,
    }


def inspect_bank(output):
    """Check all saved tones offline and report a private ordered index, including partial runs."""
    directory = Path(output).expanduser().absolute()
    plan, entries, complete = _scan(directory)
    return {**_summary(directory, plan, entries, complete), 'index': entries}


def _check_session(device, transport):
    if device.transport is not transport or transport is None or device.identity != _IDENTITY:
        raise RuntimeError('The GEN2 device session changed during backup. Stop and inspect the bank.')


def backup_bank(device, output, first=0, last=127, resume=False):
    """Read an inclusive range. Before resuming, compare every saved tone with the pedal."""
    if type(resume) is not bool:
        raise ValueError('resume must be a boolean')
    plan = _plan(first, last)
    directory = Path(output).expanduser().absolute()
    if directory.is_symlink():
        raise ValueError('Bank output must not be a symlink')
    directory = directory.resolve()
    guard_private_output(directory, separate_capture=True)
    if resume:
        saved, entries, complete = _scan(directory, private=True)
        if saved != plan:
            raise ValueError('Resume requires the same bank range and firmware')
    else:
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
        write_json(directory / 'plan.json', plan)
        entries, complete = [], False

    skipped = len(entries)
    with device.lock:
        device.ensure_gen2()
        transport = device.transport
        _check_session(device, transport)
        # The protocol identifies firmware, not the physical unit. A matching
        # model string alone cannot justify combining backups across sessions.
        for program in range(first, first + skipped):
            path = directory / _filename(program)
            if not tone_archive.compare_tone(device, path, program)['verified']:
                raise RuntimeError(f'Saved tone {P.preset_name(program)} differs from this device. '
                                   'Use a new bank directory.')
            _check_session(device, transport)
        for program in range(first + skipped, last + 1):
            path = directory / _filename(program)
            saved = tone_archive.backup_tone(device, program, path)
            _check_session(device, transport)
            entry = _entry(path, program)
            if entry['sha256'] != saved['sha256']:
                raise ValueError(f'Saved tone checksum changed for {path.name}')
            entries.append(entry)
    if not complete:
        write_json(directory / 'manifest.json', _manifest(plan, entries))
    if _scan(directory, private=True) != (plan, entries, True):
        raise ValueError('Bank changed during verification')
    return {**_summary(directory, plan, entries, True), 'skipped': skipped,
            'added': len(entries) - skipped, 'live_comparisons': skipped}
