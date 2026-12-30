"""Private, exclusive JSON output and bounded JSON input for local controller files."""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any


def data_dir(*, create=True) -> Path:
    directory = Path(os.environ.get("MG30_DATA_DIR") or Path.home() / ".nux-mg30-mcp").expanduser()
    if create:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return directory.absolute()


def new_backup(prefix: str) -> Path:
    directory = data_dir() / 'backups'
    directory.mkdir(mode=0o700, exist_ok=True)
    return directory / f"{prefix}_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}.json"


def write_json(path: str | os.PathLike, data: Any) -> None:
    """Create one private file and flush it before permitting a device write."""
    content = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + '\n'
    with open(Path(path).expanduser(), 'x', encoding='utf-8',
              opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def read_json(path: str | os.PathLike, *, limit: int, label: str) -> dict[str, Any]:
    """Read at most limit + 1 bytes, rejecting duplicate fields at any nesting level."""
    def unique_keys(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f'Duplicate {label} field: {key}')
            obj[key] = value
        return obj

    if type(limit) is not int or limit <= 0:
        raise ValueError('JSON size limit must be a positive number of bytes')
    with Path(path).expanduser().open('rb') as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f'{label} JSON exceeds size limit')
    data = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_keys)
    if not isinstance(data, dict):
        article = 'an' if label[:1].lower() in 'aeiou' else 'a'
        raise ValueError(f'Expected {article} {label} JSON object')
    return data


def guard_private_output(destination: Path, *, separate_capture=False):
    """Keep local evidence and cache data outside the controller checkout."""
    resolved = destination.resolve()
    if any((p / 'pyproject.toml').is_file() and (p / 'src/nux_mg30_mcp').is_dir()
           for p in (resolved, *resolved.parents)):
        raise ValueError('Keep private data outside the controller source checkout')
    capture = os.environ.get('MG30_CAPTURE_DIR')
    if separate_capture and capture:
        raw = Path(capture).expanduser().resolve()
        if raw.is_relative_to(resolved) or resolved.is_relative_to(raw):
            raise ValueError('Use separate paths for capture and private snapshots')
        guard_private_output(raw)
