"""Read-only checks on an original MG-30. Only the aggregate report is shareable."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from . import __version__, collection, nam_readback, tone_archive
from . import protocol as P
from .ir import read_ir_json
from .storage import guard_private_output, write_json

_STAGES = (
    'connection', 'position', 'current_parts', 'tone_backup', 'tone_checksum', 'tone_compare',
    'nam_backup', 'nam_checksum', 'nam_compare', 'nam_source',
    'collection_backup', 'collection_checksum', 'collection_compare', 'collection_source',
    'position_recheck', 'current_recheck',
)


class _Mismatch(Exception):
    """Only locally defined messages without private fields may reach the summary."""


def _new_directory(output):
    path = Path(output).expanduser().absolute()
    if path.exists() or path.is_symlink():
        raise FileExistsError('Qualification requires a new output directory')
    directory = path.resolve()
    guard_private_output(directory, separate_capture=True)
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    return directory


def _position(device):
    program = device.refresh_position()
    P.preset_name(program)
    if type(device.scene) is not int or device.scene not in range(3):
        raise _Mismatch('The scene field is outside the expected range.')
    return program, device.scene


def _current(device, position):
    parts = device.read_preset(P.CMD_CURRENT, position[0])
    P.validate_preset(parts, P.CMD_CURRENT, position[0])
    if _position(device) != position:
        raise _Mismatch('Program or scene field changed during an edit-buffer read.')
    return parts


def _require_match(result):
    if result.get('verified') is True:
        return
    names = []
    if result.get('mismatched_parts'):
        names.append('preset parts')
    # Never include arbitrary text from a source, transport or recovery plan.
    failed = result.get('ir_mismatches', result.get('mismatches', []))
    names.extend(key for key in ('audio', 'graph', 'metadata', 'item_type', 'payload', 'weights',
                                 'padding') if key in failed)
    if not names:
        raise _Mismatch('The readback differs from the saved snapshot.')
    raise _Mismatch('Different ' + ', '.join(names) + '.')


def _diagnostic(stage, error):
    if isinstance(error, _Mismatch):
        return str(error)
    if isinstance(error, TimeoutError):
        return 'Timed out waiting for a matching device reply.'
    if stage == 'connection':
        return 'Could not establish a GEN2 session on an original MG-30 reporting v6.0.5.'
    if isinstance(error, OSError):
        return 'An I/O error interrupted the read or private file operation.'
    if stage.endswith('_checksum'):
        return 'The saved snapshot failed format or checksum validation.'
    if isinstance(error, ValueError):
        return 'A reply or local record failed format, address or payload validation.'
    return 'The read did not complete or the device state changed during the operation.'


class _Report:
    def __init__(self, nam, nam_source, cabinet, cabinet_source):
        self.checks = dict.fromkeys(_STAGES, 'not_run')
        for key in _STAGES:
            if ((key.startswith('nam_') and nam is None)
                    or (key.startswith('collection_') and cabinet is None)
                    or (key == 'nam_source' and nam_source is None)
                    or (key == 'collection_source' and cabinet_source is None)):
                self.checks[key] = 'not_requested'
        self.failed_stage = None
        self.diagnostic = None

    @contextmanager
    def stage(self, name):
        try:
            yield
        except Exception as error:
            self.checks[name] = 'failed'
            self.failed_stage = name
            self.diagnostic = _diagnostic(name, error)
            raise
        self.checks[name] = 'passed'

    def summary(self):
        if self.failed_stage == 'connection':
            next_checks = ['Check MIDI port discovery, firmware identity and editor negotiation.']
        elif self.failed_stage in ('nam_source', 'collection_source'):
            next_checks = ['Confirm that the local reference belongs to the intended hardware slot.']
        elif self.failed_stage:
            next_checks = ['Review the failed stage and any private capture before repeating in a new directory.']
        else:
            next_checks = ['Check the physical display for an editor warning.',
                           'Observe a manual scene change in each direction in separate captures.']
            if self.checks['nam_source'] == 'not_requested':
                next_checks.append('Compare a known populated USER AMP slot to its local reference.')
            if self.checks['collection_source'] == 'not_requested':
                next_checks.append('Compare a known COLLECTION cabinet to its local source.')
        return {
            'format': 'mg30-gen2-qualification-v1', 'controller_version': __version__,
            'status': 'failed' if self.failed_stage else 'passed', 'checks': self.checks,
            'failed_stage': self.failed_stage, 'diagnostic': self.diagnostic, 'next_checks': next_checks,
            'scope': 'Read-only checks on reported MG-30 v6.0.5. Firmware provenance, audible behavior, '
                     'model loading and persistence are untested.',
        }


def _tone(device, program, path, report):
    with report.stage('tone_backup'):
        backup = tone_archive.backup_tone(device, program, path)
    with report.stage('tone_checksum'):
        info = tone_archive.inspect_tone(path)
        if not info['checksum_verified'] or info['sha256'] != backup['sha256']:
            raise _Mismatch('The saved tone checksum changed.')
    with report.stage('tone_compare'):
        _require_match(tone_archive.compare_tone(device, path, program))


def _nam(device, slot, path, reference, report):
    with report.stage('nam_backup'):
        backup = nam_readback.backup_nam(device, slot, path)
    with report.stage('nam_checksum'):
        snapshot = nam_readback._load(path)
        if snapshot.digest != backup['sha256']:
            raise _Mismatch('The saved NAM checksum changed.')
    with report.stage('nam_compare'):
        _require_match(nam_readback.verify_nam(device, slot, path))
    if reference is not None:
        with report.stage('nam_source'):
            _require_match(nam_readback._compare(snapshot, *reference))


def _collection(device, slot, path, reference, report):
    with report.stage('collection_backup'):
        saved = collection.read_collection(device, slot, output=path)
    with report.stage('collection_checksum'):
        record = read_ir_json(path)
        audio = collection.decode_collection(record)
        if record['snapshot_sha256'] != saved['snapshot_sha256']:
            raise _Mismatch('The saved COLLECTION checksum changed.')
    with report.stage('collection_compare'):
        _require_match(collection.read_collection(device, slot, source=path))
    if reference is not None:
        with report.stage('collection_source'):
            if audio != reference:
                raise _Mismatch('COLLECTION audio differs from the reference bytes.')


def qualify_stock(device, preset, output, *, nam_slot=None, nam_source=None, submodel=0,
                  collection_slot=None, collection_source=None, port_hint=None):
    """Run only the requested checks, retaining completed snapshots on the first failure."""
    program = P.preset_program(preset)
    if nam_slot is not None:
        nam_readback._check_slot(nam_slot)
    if collection_slot is not None:
        collection._validate_slot(collection_slot)
    if nam_source is not None and nam_slot is None:
        raise ValueError('A NAM source requires a NAM slot')
    if collection_source is not None and collection_slot is None:
        raise ValueError('A COLLECTION source requires a COLLECTION slot')
    if type(submodel) is not int or submodel < 0 or (submodel and nam_source is None):
        raise ValueError('Use a nonnegative submodel index with a NAM source')
    # Parse local references once, before creating files or requesting any MIDI.
    nam_ref = nam_readback._reference(nam_source, submodel) if nam_source is not None else None
    ir_ref = collection._reference_audio(collection_source) if collection_source is not None else None
    directory = _new_directory(output)
    report = _Report(nam_slot, nam_source, collection_slot, collection_source)
    try:
        with device.lock:
            with report.stage('connection'):
                if port_hint and device.transport is None:
                    device.connect(port_hint)
                device.ensure_gen2()
                if device.transport is None:
                    raise _Mismatch('A connected GEN2 MIDI transport is required.')
            with report.stage('position'):
                position = _position(device)
            with report.stage('current_parts'):
                current = _current(device, position)
                write_json(directory / 'current.json', {
                    'identity': device.identity, 'parts': current, 'scene_field': position[1],
                    'decoded': [device.decode(part) for part in current],
                })
            _tone(device, program, directory / 'tone.json', report)
            if nam_slot is not None:
                _nam(device, nam_slot, directory / 'nam.json', nam_ref, report)
            if collection_slot is not None:
                _collection(device, collection_slot, directory / 'collection.json', ir_ref, report)
            with report.stage('position_recheck'):
                if _position(device) != position:
                    raise _Mismatch('Program or scene field changed during qualification.')
            with report.stage('current_recheck'):
                if _current(device, position) != current:
                    raise _Mismatch('Edit-buffer parts changed during qualification.')
    except Exception:
        if not report.failed_stage:
            raise
    result = report.summary()
    write_json(directory / 'summary.json', result)
    return result


def audit_traffic(output, capture, report):
    """Independently check the transaction counts of a fresh CLI qualification."""
    from .capture_analysis import analyze_capture

    directory = Path(output).expanduser()
    reasons = []
    # Fresh connect reads position twice and one active part. The qualification
    # then brackets two complete buffers and reads the stored tone twice.
    expected = {'position': 6, 'current': 7, 'stored': 12, 'ir_metadata': 4,
                'ir_audio': 128, 'ir_graph': 20}
    if report['checks']['nam_backup'] != 'not_requested':
        expected.update(nam_metadata=4, nam_model=122)
    if report['checks']['collection_backup'] != 'not_requested':
        expected['collection_audio'] = 128
    try:
        summary = analyze_capture(capture)
    except (ValueError, OSError):
        reasons.append('Capture missing or unreadable.')
    else:
        write_json(directory / 'traffic-summary.json', summary)
        events = summary['events']
        # One identity exchange and one editor negotiation accompany the reads.
        if events['tx'] != sum(expected.values()) + 2 or events['malformed'] or events['program_changes']:
            reasons.append('Unexpected transmit count, malformed message or program change.')
        acks = summary['acknowledgements']
        editor = acks.get('editor', {})
        if (set(acks) != {'editor'} or editor.get('requests') != 1
                or editor.get('paired_by_command') != 1 or editor.get('lengths') != {'13': 1}):
            reasons.append('Check editor negotiation and any extra acknowledgements.')
        reads = summary['reads']
        if set(reads) - set(expected):
            reasons.append('Unexpected read categories.')
        for name, count in expected.items():
            row = reads.get(name, {})
            if (row.get('matched') != count or row.get('requests') != count
                    or any(row.get(k) for k in ('wrong_slot', 'wrong_part_or_offset', 'unpaired', 'mismatches'))):
                reasons.append(f'Review read framing or counts for {name}.')
    result = {'status': 'passed' if report['status'] == 'passed' and not reasons else 'review',
              'qualification': report, 'traffic_issues': reasons, 'expected_reads': expected,
              'scope': 'Read counts and framing only. Inspect physical behavior separately.'}
    write_json(directory / 'audit.json', result)
    return result
