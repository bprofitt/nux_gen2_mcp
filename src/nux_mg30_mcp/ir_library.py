"""Local IR catalogue and conservative candidate ranking."""
import os
from pathlib import Path

from .assets import inspect_asset


def library_root() -> Path:
    return Path(os.environ.get('MG30_IR_LIBRARY', '/home/barton/NUX-MG30/IRs')).expanduser()


def discover(query: str = '') -> list[dict]:
    root = library_root()
    if not root.is_dir():
        raise FileNotFoundError(f'IR library unavailable: {root}')
    words = query.casefold().split()
    results = []
    for path in root.rglob('*'):
        if not path.is_file() or path.suffix.casefold() != '.wav':
            continue
        relative = str(path.relative_to(root))
        score = sum(1 for word in words if word in relative.casefold())
        if words and not score:
            continue
        results.append({'path': str(path), 'relative': relative, 'score': score})
    return sorted(results, key=lambda x: (-x['score'], x['relative'].casefold()))


def inspect(source: str) -> dict:
    path = Path(source).expanduser().resolve()
    if not path.is_relative_to(library_root().resolve()):
        raise ValueError('IR source must be inside the configured library')
    return inspect_asset(str(path))
