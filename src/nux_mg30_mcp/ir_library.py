"""Find WAVs locally and compare native IRs using read-only device requests."""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import protocol as P
from .assets import inspect_asset
from .ir import IRReader, validate_slot
from .ir_conversion import load_prepared, prepare_ir


def library_root() -> Path:
    return Path(os.environ.get('MG30_IR_LIBRARY', '/home/barton/NUX-MG30/IRs')).expanduser()


def _normalize(text):
    return re.sub(r'[\W_]+', '', text.casefold().replace('×', 'x'))


def discover(query: str = '', limit: int | None = None) -> list[dict]:
    """Rank by distinct matching terms, breaking ties in favour of filename hits."""
    root = library_root().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f'IR library unavailable: {root}')
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError('limit must be a positive integer')
    words = list(dict.fromkeys(filter(None, map(_normalize, query.split()))))
    results = []
    for path in root.rglob('*'):
        if path.suffix.casefold() != '.wav' or not path.is_file():
            continue
        if not path.resolve().is_relative_to(root):
            continue
        relative = path.relative_to(root)
        haystack = [_normalize(part) for part in relative.with_suffix('').parts]
        hits = [word for word in words if any(word in part for part in haystack)]
        if words and not hits:
            continue
        results.append({'path': str(path), 'relative': str(relative), 'score': len(hits),
                        'matched': hits, 'filename_hits': sum(w in haystack[-1] for w in hits)})
    results.sort(key=lambda x: (-x['score'], -x['filename_hits'], x['relative'].casefold(), x['relative']))
    return results[:limit]


def inspect(source: str) -> dict:
    path = Path(source).expanduser().resolve()
    if not path.is_relative_to(library_root().resolve()):
        raise ValueError('IR source must be inside the configured library')
    if path.suffix.casefold() != '.wav':
        raise ValueError('Expected a WAV file in the IR library')
    return inspect_asset(str(path))


def prepare(source, output=None, normalization='spectral', graph='neutral'):
    """Mirror an in-library source under converted/ unless given a new explicit path."""
    path = Path(source).expanduser().resolve()
    if graph not in ('neutral', 'response'):
        raise ValueError('Unknown IR graph policy')
    if output:
        target = Path(output).expanduser()
    else:
        root = library_root().resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.suffix.casefold() != '.wav':
            raise ValueError('Automatic output requires a WAV inside the configured library')
        if normalization not in ('spectral', 'peak', 'none'):
            raise ValueError('Unknown normalization policy')
        converted = root / 'converted'
        suffix = '.response' if graph == 'response' else ''
        target = (converted / path.relative_to(root)).with_suffix(f'.{normalization}{suffix}.json')
        if converted.is_symlink() or not target.parent.resolve().is_relative_to(converted):
            raise ValueError('Converted output must stay inside the library converted directory')
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    return {**prepare_ir(path, target, normalization, graph), 'output': str(target.absolute())}


def _compare_blocks(reader, slot, main, graph):
    # The first audio samples are typically the most distinctive. They are at
    # the end of the reversed wire buffer. An exact match still needs every byte.
    for offset in range(2016, -1, -32):
        if reader.read_block(slot, offset) != main[offset*4:offset*4+128]:
            return 'different'
    for offset in range(0, 600, 64):
        expected = graph[offset*2:offset*2+128]
        if reader.read_block(slot, offset, 0x11)[:len(expected)] != expected:
            return 'audio_only'
    return 'exact'


def find_matching(device, prepared_file, first=0, last=127, preset=None):
    """Compare native samples and graph independently of the display name.

    Specify a preset to check only its paired slot. Empty metadata gives no
    information about whether the corresponding *preset* can be replaced.
    """
    validate_slot(first)
    validate_slot(last)
    if first > last:
        raise ValueError('first must be <= last')
    if preset is not None:
        slot = P.preset_program(preset)
        if not first <= slot <= last:
            raise ValueError('The paired IR slot is outside the requested range')
        first = last = slot
    main, graph = load_prepared(prepared_file)
    device.ensure_gen2()
    reader = IRReader(device.transport)
    result = {'matches': [], 'audio_only': [], 'empty': [], 'occupied': []}
    for slot in range(first, last + 1):
        metadata = reader.metadata(slot)
        if metadata['status'] == 0:
            result['empty'].append(slot)
            continue
        result['occupied'].append(metadata)
        match = _compare_blocks(reader, slot, main, graph)
        if match != 'different':
            if reader.metadata(slot) != metadata:
                raise RuntimeError(f'IR slot {slot} changed during comparison')
            result['matches' if match == 'exact' else 'audio_only'].append(slot)
    if preset is not None:
        if result['matches']:
            action = 'reuse'
        elif result['audio_only']:
            action = 'reuse_audio_different_graph'
        elif result['empty']:
            action = 'upload'
        else:
            action = 'replacement_requires_approval'
        result['paired'] = {'preset': P.preset_name(first), 'slot': first, 'action': action}
    return result
