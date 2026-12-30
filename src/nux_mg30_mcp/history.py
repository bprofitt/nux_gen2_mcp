"""Private, append-only tone versions and offline rehearsal checks. No MIDI access."""
from __future__ import annotations

import hashlib
import io
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from . import tone_archive
from .device import MG30
from .preset_diff import compare_parts
from .storage import guard_private_output, read_json, write_json

_FORMAT = 'mg30-gen2-history-v1'
_PREFIX = 'version-'
_MAX_WAV = 16 * 1024**2
_SCOPE = ('Offline snapshots only. Destinations are the original preset and paired IR slots. '
          'Levels are whole-recording RMS and sample peaks, not perceived loudness.')


def _label(label):
    if (not isinstance(label, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _-]{0,63}', label)
            or label != label.strip()):
        raise ValueError('Use a 1..64 character label starting with a letter or digit, '
                         'with optional spaces, hyphens and underscores')
    return label


def _note(note):
    if not isinstance(note, str) or len(note) > 512 or not note.isprintable():
        raise ValueError('Use a single-line note of at most 512 printable characters')
    return note


def _directory(directory, *, create=False):
    root = Path(directory).expanduser().absolute()
    if root.is_symlink():
        raise ValueError('The history directory must not be a symlink')
    if create:
        guard_private_output(root, separate_capture=True)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not root.is_dir() or root.stat().st_mode & 0o077:
        raise ValueError('Expected an owner-only history directory')
    return root


def _file(path, private=False):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'Expected a regular file without links: {path.name}')
    info = path.stat()
    if private and (info.st_mode & 0o077 or info.st_nlink != 1):
        raise ValueError(f'Expected an owner-only file without links: {path.name}')
    return path


def _wav(path):
    if path.suffix.casefold() != '.wav':
        raise ValueError('Use a local performance WAV')
    with _file(path).open('rb') as stream:
        raw = stream.read(_MAX_WAV + 1)
    if len(raw) > _MAX_WAV or raw[:4] not in (b'RIFF', b'RIFX', b'RF64') or raw[8:12] != b'WAVE':
        raise ValueError('Expected a local WAV up to 16 MiB')
    return raw


def _measure(raw):
    """Measure without downmixing, gating, resampling or normalizing the take."""
    import numpy as np
    import soundfile as sf

    try:
        with sf.SoundFile(io.BytesIO(raw)) as stream:
            rate, channels, frames = stream.samplerate, stream.channels, stream.frames
            if (stream.format not in ('WAV', 'WAVEX', 'RF64') or channels not in (1, 2)
                    or not 8000 <= rate <= 192000 or not 0 < frames <= 30 * rate):
                raise ValueError('Use mono or stereo WAV up to 30 seconds at 8000..192000 Hz')
            energy = peak = 0.0
            count = 0
            for block in stream.blocks(blocksize=65536, dtype='float64'):
                if not np.isfinite(block).all():
                    raise ValueError('Non-finite WAV samples')
                count += block.size
                peak = max(peak, float(np.max(np.abs(block))))
                with np.errstate(over='ignore'):
                    energy += float(np.sum(block**2))
    except sf.SoundFileError as exc:
        raise ValueError('Cannot decode performance WAV') from exc
    if count != frames * channels or not 0 < energy < math.inf:
        raise ValueError('Incomplete, silent or invalid performance WAV')
    return {'seconds': round(frames / rate, 6), 'sample_rate': rate, 'channels': channels,
            'rms_dbfs': round(10 * math.log10(energy / count), 6),
            'peak_dbfs': round(20 * math.log10(peak), 6), 'near_full_scale': peak >= 0.999}


def _tone(path):
    record = read_json(path, limit=256 * 1024, label='tone archive')
    tone = tone_archive._validate_record(record.copy())
    return record, tone


def _read(root, label):
    folder = root / (_PREFIX + _label(label))
    if folder.is_symlink() or not folder.is_dir() or folder.stat().st_mode & 0o077:
        raise ValueError(f'Missing or non-private version: {label}')
    meta = read_json(_file(folder / 'version.json', True), limit=16 * 1024, label='history version')
    checksum = meta.pop('sha256', None)
    if (set(meta) != {'format', 'label', 'note', 'created_utc', 'tone_sha256', 'sample_sha256'}
            or meta['format'] != _FORMAT or meta['label'] != label or checksum != tone_archive._checksum(meta)):
        raise ValueError('Version identity or checksum mismatch')
    _note(meta['note'])
    if (not isinstance(meta['created_utc'], str)
            or datetime.fromisoformat(meta['created_utc']).tzinfo != timezone.utc):
        raise ValueError('Invalid version timestamp')
    archive = _file(folder / 'tone.json', True)
    record, tone = _tone(archive)
    if record['sha256'] != meta['tone_sha256']:
        raise ValueError('Tone archive differs from the saved version')
    sample = folder / 'sample.wav'
    levels = None
    if meta['sample_sha256'] is not None:
        raw = _wav(_file(sample, True))
        if hashlib.sha256(raw).hexdigest() != meta['sample_sha256']:
            raise ValueError('Recording checksum mismatch')
        levels = _measure(raw)
    elif sample.exists() or sample.is_symlink():
        raise ValueError('Unexpected recording in version without a sample')
    entry = {**meta, **tone.summary(), 'archive': str(archive),
             'sample': str(sample) if levels else None, 'levels': levels}
    return entry, tone


def history_add(directory, label, archive, note='', sample=None):
    """Create one immutable label with standalone, independently restorable tone data."""
    _label(label)
    _note(note)
    source = _file(Path(archive).expanduser())
    record, _ = _tone(source)
    raw = None
    if sample is not None:
        raw = _wav(Path(sample).expanduser())
        _measure(raw)
    root = _directory(directory, create=True)
    folder = root / (_PREFIX + label)
    folder.mkdir(mode=0o700)
    write_json(folder / 'tone.json', record)
    if raw is not None:
        with open(folder / 'sample.wav', 'xb', opener=lambda p, f: os.open(p, f, 0o600)) as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    # Write the small manifest last. An interrupted copy is never a valid entry.
    body = {'format': _FORMAT, 'label': label, 'note': note,
            'created_utc': datetime.now(timezone.utc).isoformat(),
            'tone_sha256': record['sha256'],
            'sample_sha256': hashlib.sha256(raw).hexdigest() if raw is not None else None}
    write_json(folder / 'version.json', {**body, 'sha256': tone_archive._checksum(body)})
    return _read(root, label)[0]


def history_list(directory):
    """List intact versions chronologically, surfacing damaged entries separately."""
    root = _directory(directory)
    versions, issues = [], []
    for path in root.iterdir():
        if path.name.startswith(_PREFIX):
            label = path.name[len(_PREFIX):]
            try:
                versions.append(_read(root, label)[0])
            except (ValueError, OSError, RuntimeError) as exc:
                issues.append({'label': label, 'error': str(exc)})
    versions.sort(key=lambda row: (row['created_utc'], row['label']))
    return {'count': len(versions), 'versions': versions, 'issues': issues, 'verified': not issues}


def _delta(left, right):
    a, b = left.get('levels'), right.get('levels')
    if not a or not b:
        return {'available': False, 'rms_delta_db': None, 'peak_delta_db': None}
    return {'available': True, 'rms_delta_db': round(b['rms_dbfs'] - a['rms_dbfs'], 6),
            'peak_delta_db': round(b['peak_dbfs'] - a['peak_dbfs'], 6)}


def history_diff(directory, before, after):
    """Compare every preset payload, the paired cabinet bytes and recorded levels."""
    root = _directory(directory)
    left, a = _read(root, before)
    right, b = _read(root, after)
    checks = {'audio': a.audio == b.audio, 'graph': a.graph == b.graph,
              'metadata': a.metadata['raw_hex'] == b.metadata['raw_hex']}
    return {'before': left, 'after': right, 'preset': compare_parts(MG30(), a.parts, b.parts),
            'ir': {'checks': checks, 'mismatches': [key for key, equal in checks.items() if not equal]},
            'levels': _delta(left, right), 'scope': _SCOPE}


def check_setlist(directory, labels: list[str], jump_db: float = 3.0):
    """Check a running order, retaining gaps so level comparisons only cover adjacent songs."""
    if not isinstance(labels, list) or not 1 <= len(labels) <= 128:
        raise ValueError('Provide an ordered list of 1..128 version labels')
    if type(jump_db) not in (int, float) or not 0 < jump_db <= 120:
        raise ValueError('Choose a positive jump threshold up to 120 dB')
    for label in labels:
        _label(label)
    root = _directory(directory)
    entries, transitions, issues = [], [], []
    destinations, versions = {}, {}
    for position, label in enumerate(labels, 1):
        ref = {'position': position, 'label': label}
        try:
            if label not in versions:
                versions[label] = _read(root, label)[0]
            entry = versions[label]
        except (ValueError, OSError, RuntimeError) as exc:
            issues.append({**ref, 'type': 'invalid_version', 'error': str(exc)})
            entries.append({**ref, 'valid': False})
            continue
        entries.append({**ref, **entry, 'valid': True})
        if entry['ir_restore_blocker'] and (entry['custom_ir_parts'] or entry['ir_occupied']):
            issues.append({**ref, 'type': 'unusable_ir', 'slot': entry['ir_slot'],
                           'error': entry['ir_restore_blocker']})
        preset = entry['preset']
        prior = destinations.setdefault(preset, entry)
        if prior['tone_sha256'] != entry['tone_sha256']:
            issues.append({**ref, 'type': 'destination_conflict', 'preset': preset, 'other': prior['label']})

    for left, right in zip(entries, entries[1:]):
        levels = _delta(left, right)
        jump = levels['available'] and abs(levels['rms_delta_db']) > jump_db
        pair = {'position': right['position'], 'from': left['label'], 'to': right['label']}
        transitions.append({**pair, **levels, 'jump': jump})
        if jump:
            issues.append({**pair, 'type': 'level_jump', 'rms_delta_db': levels['rms_delta_db']})
    return {'ready': not issues, 'verified': not issues, 'count': len(entries), 'entries': entries,
            'jump_db': jump_db, 'issues': issues, 'transitions': transitions,
            'levels_complete': all(row.get('levels') is not None for row in entries),
            'scope': _SCOPE, 'hardware_checked': False}
