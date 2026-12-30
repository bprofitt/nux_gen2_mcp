"""Bank workflows use a synthetic pedal accepting only stored-preset and paired IR reads."""
import hashlib
import json
import struct
from pathlib import Path

import pytest

from nux_mg30_mcp import protocol as P
from nux_mg30_mcp.bank import backup_bank, inspect_bank
from nux_mg30_mcp.device import MG30
from nux_mg30_mcp.ir import pack_pairs, unpack_pairs
from nux_mg30_mcp.tone_archive import backup_tone, inspect_tone

FIX = Path(__file__).parent / 'fixtures' / 'gen2'


class Reads:
    def __init__(self):
        self.parts = [json.loads((FIX / f'current{n}.json').read_text()) for n in range(3)]
        self.seen = []
        self.stop_at = None
        self.changed = None

    def query(self, data, predicate):
        assert data[:3] == P.HEADER and data[4] == P.OP_READ
        cmd, slot = data[3], data[5]
        if cmd == P.CMD_PRESET:
            part = data[6]
            body = [slot, part] + P.set_slots(self.parts[part], P.name_slots('Private Tone'))[7:]
        elif cmd == 9:
            body = [slot] + pack_pairs(struct.pack('<I32s', 1, b'Private Cabinet'))
        else:
            assert cmd in (0x10, 0x11)
            slot, offset = struct.unpack('<HH', unpack_pairs(data[5:11]))
            if cmd == 0x10 and offset == 32 and self.stop_at == slot:
                raise TimeoutError('Lost connection')
            raw = bytes([slot, int(self.changed == slot)]) + bytes(126)
            body = data[5:11] + pack_pairs(raw)
        self.seen.append(slot)
        reply = P.HEADER + [cmd, P.OP_DATA] + body
        assert predicate(reply)
        return reply


@pytest.fixture
def device():
    dev = MG30()
    dev.port = dev.transport = Reads()
    dev.identity = {'model': 'MG-30', 'firmware': 'v6.0.5'}
    return dev


def partial(device, path):
    device.transport.stop_at = 4
    with pytest.raises(TimeoutError):
        backup_bank(device, path, 2, 5)
    device.transport.stop_at = None
    device.transport.seen.clear()
    assert not (path / 'manifest.json').exists()


def test_default_full_bank_order_boundaries_and_checksums(device, tmp_path):
    directory = tmp_path / 'complete'
    saved = backup_bank(device, directory)
    assert saved['first'] == 0 and saved['last'] == 127
    assert saved['added'] == saved['count'] == saved['total'] == 128
    assert saved['complete'] and saved['verified'] and saved['skipped'] == 0
    # Each tone has two three-part reads, two metadata reads and 64 + 10 IR blocks.
    assert device.transport.seen == [slot for slot in range(128) for _ in range(82)]
    device.transport.seen.clear()
    report = inspect_bank(directory)
    assert not device.transport.seen
    assert report['complete'] and report['verified'] and report['count'] == 128
    labels = [f'{bank:02d}{letter}' for bank in range(1, 33) for letter in 'ABCD']
    assert [entry['preset'] for entry in report['index']] == labels
    assert {file.name for file in directory.iterdir()} == {
        'plan.json', 'manifest.json', *(label + '.json' for label in labels)}

    def checked(filename):
        body = json.loads((directory / filename).read_text())
        digest = body.pop('sha256')
        encoded = json.dumps(body, separators=(',', ':'), sort_keys=True).encode('ascii')
        assert hashlib.sha256(encoded).hexdigest() == digest
        return body, digest

    plan, plan_digest = checked('plan.json')
    manifest, _ = checked('manifest.json')
    assert (plan['first'], plan['last']) == (manifest['first'], manifest['last']) == (0, 127)
    assert manifest['plan_sha256'] == plan_digest and manifest['index'] == report['index']
    for slot, entry in enumerate(report['index']):
        label = labels[slot]
        assert entry['file'] == label + '.json'
        tone, digest = checked(entry['file'])
        assert entry['sha256'] == digest
        assert [part[5:7] for part in tone['preset'][label]] == [[slot, i] for i in range(3)]
        ir = tone['ir']
        assert ir['metadata']['slot'] == slot
        block = bytes([slot]) + bytes(127)
        assert bytes.fromhex(ir['main_hex']) == block * 64
        assert bytes.fromhex(ir['auxiliary_hex']) == (block * 10)[:1200]


def test_private_index_and_exact_tones(device, tmp_path):
    path = tmp_path / 'bank'
    saved = backup_bank(device, path, 125, 127)
    assert saved['count'] == saved['total'] == saved['added'] == 3
    assert saved['verified'] and saved['complete'] and saved['skipped'] == 0
    assert Path(saved['manifest']) == path / 'manifest.json'
    assert 'Private' not in json.dumps(saved)
    assert set(device.transport.seen) == {125, 126, 127}
    assert path.stat().st_mode & 0o077 == 0
    assert all(not file.stat().st_mode & 0o077 for file in path.iterdir())
    report = inspect_bank(path)
    assert report['complete'] and report['available_files_verified']
    assert [entry['preset'] for entry in report['index']] == ['32B', '32C', '32D']
    for entry in report['index']:
        archive = inspect_tone(path / entry['file'])
        assert archive['sha256'] == entry['sha256']
        assert entry['ir_name'] == 'Private Cabinet'
    with pytest.raises(FileExistsError):
        backup_bank(None, path, 125, 127)
    files = {f: f.read_bytes() for f in path.iterdir()}
    reopened = backup_bank(device, path, 125, 127, True)
    assert reopened['skipped'] == reopened['live_comparisons'] == 3 and not reopened['added']
    assert files == {f: f.read_bytes() for f in path.iterdir()}


def test_resume_verifies_every_saved_tone_then_fills_only_missing_files(device, tmp_path):
    path = tmp_path / 'bank'
    partial(device, path)
    report = inspect_bank(path)
    assert not report['complete'] and not report['verified']
    assert report['manifest'] is None and report['count'] == 2 and report['total'] == 4
    original = {f: (f.read_bytes(), f.stat().st_mtime_ns) for f in path.iterdir()}
    result = backup_bank(device, path, 2, 5, resume=True)
    assert result['added'] == result['skipped'] == result['live_comparisons'] == 2
    assert result['complete'] and inspect_bank(path)['verified']
    assert list(dict.fromkeys(device.transport.seen)) == [2, 3, 4, 5]
    for f, old in original.items():
        assert (f.read_bytes(), f.stat().st_mtime_ns) == old


def test_matching_firmware_alone_does_not_allow_resume(device, tmp_path):
    path = tmp_path / 'bank'
    partial(device, path)
    device.transport.changed = 3
    with pytest.raises(RuntimeError, match='differs'):
        backup_bank(device, path, 2, 5, resume=True)
    assert set(device.transport.seen) == {2, 3}
    assert inspect_bank(path)['count'] == 2


@pytest.mark.parametrize('bad', ['plan', 'tone', 'gap', 'swapped', 'extra', 'symlink', 'permissions', 'range'])
def test_partial_bank_validation_precedes_midi(device, tmp_path, bad):
    path = tmp_path / 'bank'
    partial(device, path)
    left = path / '01C.json'
    if bad == 'plan':
        (path / 'plan.json').write_text('{}')
    elif bad == 'tone':
        left.write_text('{}')
    elif bad == 'gap':
        left.unlink()
    elif bad == 'swapped':
        left.write_bytes((path / '01D.json').read_bytes())
    elif bad == 'extra':
        (path / 'unrelated').touch()
    elif bad == 'symlink':
        left.rename(tmp_path / 'external')
        left.symlink_to(tmp_path / 'external')
    elif bad == 'permissions':
        left.chmod(0o644)
    with pytest.raises(ValueError):
        backup_bank(device, path, 2, 6 if bad == 'range' else 5, resume=True)
    assert not device.transport.seen and not (path / '02A.json').exists()


@pytest.mark.parametrize('change', ['manifest', 'missing', 'valid_replacement'])
def test_manifest_covers_complete_ordered_index(device, tmp_path, change):
    path = tmp_path / 'bank'
    backup_bank(device, path, 0, 1)
    if change == 'manifest':
        manifest = path / 'manifest.json'
        data = json.loads(manifest.read_text())
        data['index'][0]['file'] = '../other.json'
        manifest.write_text(json.dumps(data))
    else:
        target = path / '01B.json'
        target.unlink()
        if change == 'valid_replacement':
            device.transport.changed = 1
            backup_tone(device, 1, target)
    with pytest.raises(ValueError, match='manifest'):
        inspect_bank(path)
    with pytest.raises(ValueError, match='manifest'):
        backup_bank(None, path, 0, 1, True)


@pytest.mark.parametrize('first,last,resume', [
    (-1, 0, False), (1, 0, False), (0, 128, False), (0, True, False), (0, 0, 1),
])
def test_bad_options_do_not_create_output(tmp_path, first, last, resume):
    with pytest.raises(ValueError):
        backup_bank(None, tmp_path / 'bank', first, last, resume)
    assert not list(tmp_path.iterdir())


def test_capture_cannot_contaminate_a_bank(tmp_path, monkeypatch):
    monkeypatch.setenv('MG30_CAPTURE_DIR', str(tmp_path / 'bank' / 'capture'))
    with pytest.raises(ValueError, match='separate paths'):
        backup_bank(None, tmp_path / 'bank')
    assert not list(tmp_path.iterdir())


def test_resume_rejects_missing_plan_symlink_and_other_firmware(device, tmp_path):
    path = tmp_path / 'bank'
    path.mkdir(mode=0o700)
    with pytest.raises(ValueError, match='plan'):
        backup_bank(None, path, resume=True)
    alias = tmp_path / 'link'
    alias.symlink_to(path)
    with pytest.raises(ValueError, match='symlink'):
        backup_bank(None, alias)
    device.identity['firmware'] = 'v5.0.2'
    with pytest.raises(RuntimeError, match='v6.0.5'):
        backup_bank(device, tmp_path / 'new', 0, 0)
    assert not device.transport.seen
