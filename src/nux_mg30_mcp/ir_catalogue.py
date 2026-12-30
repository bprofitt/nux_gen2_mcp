"""Private, incremental measurements of the WAV library and listener preferences."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
from contextlib import contextmanager
from pathlib import Path

from .ir_conversion import _convert_wav
from .ir_library import discover, library_root
from .reference import BAND_EDGES_HZ as BANDS
from .storage import data_dir, guard_private_output

_APPLICATION = 0x4D473330


def response_levels(taps):
    """Mean-square gain per octave band, independent of level and bandwidth."""
    import numpy as np
    spectrum = np.abs(np.fft.rfft(taps, n=16384)) ** 2
    edges = np.ceil(np.asarray(BANDS) * 16384 / 48000).astype(int)
    energy = np.array([spectrum[a:b].mean() for a, b in zip(edges, edges[1:])])
    if not np.isfinite(energy).all() or energy.max() <= 0:
        raise ValueError('No measurable response in the cabinet bands')
    return (10 * np.log10(np.maximum(energy / energy.max(), 1e-9))).round(4).tolist()


def _measure(path):
    import numpy as np
    wire, details, _ = _convert_wav(path, 'peak')
    taps = np.frombuffer(wire, '<f4')[::-1]
    return {'audio_id': hashlib.sha256(wire).hexdigest(),
            'bands_db': response_levels(taps), 'sample_rate': details['sample_rate'],
            'channels': details['channels'], 'frames': details['frames']}


def library_path(source):
    path = Path(source).expanduser().resolve(strict=True)
    if (path.suffix.lower() != '.wav' or not path.is_file()
            or not path.is_relative_to(library_root().resolve())):
        raise ValueError('Choose a WAV inside the configured IR library')
    return path


@contextmanager
def _database():
    """Private SQLite cache. An unrelated database must never be repurposed."""
    path = data_dir() / 'ir-catalogue-v1.sqlite3'
    guard_private_output(path)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        created = True
    except FileExistsError:
        fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
        created = False
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077:
            raise ValueError('IR catalogue must be a private regular file')
    finally:
        os.close(fd)
    db = sqlite3.connect(path, timeout=5)
    try:
        with db:
            db.execute('PRAGMA trusted_schema = OFF')
            if not created and db.execute('PRAGMA application_id').fetchone()[0] != _APPLICATION:
                raise ValueError('Unexpected IR catalogue database identity')
            db.execute(f'PRAGMA application_id = {_APPLICATION}')
            db.execute('CREATE TABLE IF NOT EXISTS measurements('
                       'root TEXT, path TEXT, stamp TEXT, features TEXT, PRIMARY KEY(root, path))')
            db.execute('CREATE TABLE IF NOT EXISTS ratings('
                       'audio_id TEXT, context TEXT, stars INTEGER, PRIMARY KEY(audio_id, context))')
            yield db
    finally:
        db.close()


def _context(value):
    if not isinstance(value, str) or not value.isprintable() or len(value) > 80:
        raise ValueError('Context must be at most 80 printable characters')
    return value.strip().casefold()


def rate_ir(source, stars, context='', expected_audio_id=None):
    """Save explicit feedback on the normalized cabinet audio. Zero forgets a rating."""
    if type(stars) is not int or stars not in range(6):
        raise ValueError('Use 1..5 stars or 0 to forget a rating')
    label = _context(context)
    key = _measure(library_path(source))['audio_id']
    if expected_audio_id is not None and key != expected_audio_id:
        raise ValueError('IR audio changed since the audition. Review the current file first.')
    with _database() as db:
        if stars:
            db.execute('INSERT OR REPLACE INTO ratings VALUES(?,?,?)', (key, label, stars))
        else:
            db.execute('DELETE FROM ratings WHERE audio_id=? AND context=?', (key, label))
    return {'audio_id': key, 'context': label, 'stars': stars or None}


def _stamp(path):
    st = path.stat()
    return f'{st.st_dev}:{st.st_ino}:{st.st_size}:{st.st_mtime_ns}:{st.st_ctime_ns}'


def _cached(db, root, relative):
    row = db.execute('SELECT features FROM measurements WHERE root=? AND path=? '
                     'AND length(features) <= 1024', (root, relative)).fetchone()
    if not row or not isinstance(row[0], str):
        return None
    try:
        values = json.loads(row[0])
    except (ValueError, RecursionError):
        return None
    if not isinstance(values, dict) or set(values) != {'audio_id', 'bands_db', 'sample_rate', 'channels', 'frames'}:
        return None
    bands = values['bands_db']
    if (not isinstance(values['audio_id'], str) or not re.fullmatch('[0-9a-f]{64}', values['audio_id'])
            or type(values['sample_rate']) is not int or not 8000 <= values['sample_rate'] <= 384000
            or type(values['channels']) is not int or values['channels'] not in (1, 2)
            or type(values['frames']) is not int or not 1 <= values['frames'] <= 64 * 1024**2
            or not isinstance(bands, list) or len(bands) != len(BANDS)-1
            or not all(type(v) in (int, float) and -90 <= v <= 0 for v in bands)):
        return None
    return values


def library_entries(context='', refresh=False):
    """Recheck the file list and invalidate changed entries on every search."""
    label = _context(context)
    if type(refresh) is not bool:
        raise ValueError('refresh must be a boolean')
    root = str(library_root().resolve())
    files = discover()
    rows, skipped = [], []
    cached = 0
    with _database() as db:
        existing = dict(db.execute('SELECT path,stamp FROM measurements WHERE root=?', (root,)))
        ratings = dict(db.execute('SELECT audio_id,stars FROM ratings WHERE context=? AND stars IN (1,2,3,4,5)', (label,)))
        for item in files:
            relative = item['relative']
            old_stamp = existing.pop(relative, None)
            try:
                path = library_path(item['path'])
                stamp = _stamp(path)
                features = _cached(db, root, relative) if not refresh and stamp == old_stamp else None
                if features is not None:
                    cached += 1
                else:
                    features = _measure(path)
                    if stamp != _stamp(path):
                        raise ValueError('Source changed during analysis')
                    db.execute('INSERT OR REPLACE INTO measurements VALUES(?,?,?,?)',
                               (root, relative, stamp, json.dumps(features, allow_nan=False)))
            except (OSError, ValueError, RuntimeError) as exc:
                db.execute('DELETE FROM measurements WHERE root=? AND path=?', (root, relative))
                skipped.append({'relative': relative, 'reason': str(exc)})
                continue
            rows.append({'relative': relative, 'path': str(path), **features,
                         'stars': ratings.get(features['audio_id'])})
        db.executemany('DELETE FROM measurements WHERE root=? AND path=?', [(root, k) for k in existing])
    summary = {'scanned': len(files), 'usable': len(rows), 'cached': cached,
               'measured': len(rows) - cached, 'removed': len(existing),
               'distinct_audio': len({r['audio_id'] for r in rows}),
               'skipped': len(skipped), 'examples_skipped': skipped[:5]}
    return rows, summary


def index_irs(refresh=False):
    return library_entries(refresh=refresh)[1]
