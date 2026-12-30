"""Private tone history and rehearsal checks with synthetic archives and WAVs."""
import hashlib
import json
import struct
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from nux_mg30_mcp import protocol as P
from nux_mg30_mcp.device import MG30
from nux_mg30_mcp.history import check_setlist, history_add, history_diff, history_list
from nux_mg30_mcp.tone_archive import inspect_tone

FIX = Path(__file__).parent / 'fixtures' / 'gen2'


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(MG30, 'connect', lambda *_: pytest.fail('History attempted MIDI access'))


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _archive(root, slot=0, *, gain=42, custom=True, occupied=True, amplitude=.5,
             name='Test Cab', curve=152, unknown=False):
    """Build the existing checksum fields independently of the history code."""
    parts = []
    for index in range(3):
        part = json.loads((FIX / f'current{index}.json').read_text())
        part[3], part[5] = P.CMD_PRESET, slot
        if index == 1:
            part = P.set_slots(part, {9: 20 if custom else 6, 28: gain})
        if unknown and index == 2:
            part[-1] ^= 1
        parts.append(part)
    metadata = struct.pack('<I32s', int(occupied), name.encode())
    main = bytes(8188) + struct.pack('<f', amplitude)
    graph = struct.pack('<H', curve) * 600
    payload = main + graph
    ir = {'format': 'mg30-gen2-ir-raw-v1', 'main_hex': main.hex(), 'auxiliary_hex': graph.hex(),
          'metadata': {'slot': slot, 'status': int(occupied), 'name': name, 'raw_hex': metadata.hex()},
          'sha256': _digest(payload), 'backup_sha256': _digest(bytes([slot]) + metadata + payload)}
    tone = {'format': 'mg30-gen2-tone-v1', 'ir': ir, 'preset': {P.preset_name(slot): parts},
            'identity': {'model': 'MG-30', 'firmware': 'v6.0.5'}}
    tone['sha256'] = _digest(json.dumps(tone, sort_keys=True, separators=(',', ':')).encode('ascii'))
    path = root / 'source.json'
    path.write_text(json.dumps(tone))
    return path


def _take(root, amplitude, *, stereo=False):
    path = root / 'sample.WAV'
    # Alternating signed samples give a known RMS and can cancel on downmix.
    values = np.tile([amplitude, -amplitude], 2400).astype(float)
    if stereo:
        values = np.column_stack((values, -values))
    sf.write(path, values, 48000, subtype='FLOAT')
    return path


def test_private_standalone_versions_are_reusable_after_originals_move(tmp_path):
    directory = tmp_path / 'history'
    source = _archive(tmp_path, 127)
    take = _take(tmp_path, .25, stereo=True)
    originals = source.read_bytes(), take.read_bytes()
    entry = history_add(directory, 'Live v1', source, note='Stage take', sample=take)
    assert source.read_bytes() == originals[0] and take.read_bytes() == originals[1]
    archive = Path(entry['archive'])
    sample = Path(entry['sample'])
    assert archive.parent == sample.parent and sample.read_bytes() == originals[1]
    assert all(not path.stat().st_mode & 0o077 for path in (directory, *directory.rglob('*')))
    assert entry['sample_sha256'] == _digest(originals[1])
    assert entry['preset'] == '32D' and entry['ir_slot'] == 127
    assert entry['levels']['rms_dbfs'] == pytest.approx(-12.0412, abs=1e-5)
    assert entry['levels']['channels'] == 2 and not entry['levels']['near_full_scale']
    source.unlink()
    take.unlink()
    assert inspect_tone(archive)['sha256'] == entry['tone_sha256']
    with pytest.raises(FileExistsError):
        history_add(directory, 'Live v1', archive)
    report = history_list(directory)
    assert report == {'count': 1, 'versions': [entry], 'verified': True, 'issues': []}
    assert '_hex' not in json.dumps(report)


def test_diff_covers_control_and_unmapped_changes_ir_bytes_and_levels(tmp_path):
    directory = tmp_path / 'history'
    history_add(directory, 'verse', _archive(tmp_path, 0), sample=_take(tmp_path, .125))
    second = _archive(tmp_path, 1, gain=50, amplitude=.1, name='New Cab', curve=25, unknown=True)
    history_add(directory, 'chorus', second, sample=_take(tmp_path, .25))
    result = history_diff(directory, 'verse', 'chorus')
    assert result['preset']['before'] == '01A' and result['preset']['after'] == '01B'
    visible, unknown = result['preset']['changes']
    gain = visible['blocks']['amp']['raw_controls'][0]
    assert gain['before'] == 42 and gain['after'] == 50 and visible['part'] == 1
    assert unknown == {'part': 2, 'unmapped_payload_offsets': [212]}
    assert result['ir']['mismatches'] == ['audio', 'graph', 'metadata']
    assert result['levels']['rms_delta_db'] == pytest.approx(6.0206, abs=1e-5)
    assert result['levels']['peak_delta_db'] == pytest.approx(6.0206, abs=1e-5)
    assert '_hex' not in json.dumps(result)
    history_add(directory, 'third', _archive(tmp_path, 2, curve=23))
    diff = history_diff(directory, 'verse', 'third')
    assert diff['preset']['preset_payloads_equal'] and diff['ir']['mismatches'] == ['graph']
    assert diff['levels'] == {'available': False, 'rms_delta_db': None, 'peak_delta_db': None}


def test_level_jumps_are_bidirectional_and_repeat_visits_are_allowed(tmp_path):
    directory = tmp_path / 'history'
    history_add(directory, 'quiet', _archive(tmp_path, 24), sample=_take(tmp_path, .25))
    history_add(directory, 'loud', _archive(tmp_path, 25), sample=_take(tmp_path, .5))
    order = ['quiet', 'loud', 'quiet']
    check = check_setlist(directory, order)
    assert not check['ready'] and not check['verified'] and not check['hardware_checked']
    assert check['levels_complete']
    assert [row['position'] for row in check['issues']] == [2, 3]
    assert {row['type'] for row in check['issues']} == {'level_jump'}
    assert [row['rms_delta_db'] for row in check['transitions']] == pytest.approx([6.0206, -6.0206])
    assert check_setlist(directory, order, 7)['ready']


def test_missing_recording_is_unknown_and_does_not_bridge_transitions(tmp_path):
    directory = tmp_path / 'history'
    history_add(directory, 'low', _archive(tmp_path, 0), sample=_take(tmp_path, .05))
    history_add(directory, 'none', _archive(tmp_path, 1, occupied=False, custom=False))
    history_add(directory, 'high', _archive(tmp_path, 2), sample=_take(tmp_path, 1))
    good = check_setlist(directory, ['low', 'none', 'high'])
    assert good['ready'] and not good['levels_complete']
    assert good['entries'][2]['levels']['near_full_scale']
    assert not any(row['available'] for row in good['transitions'])
    bad = check_setlist(directory, ['low', 'missing', 'high'])
    assert not bad['ready'] and not bad['entries'][1]['valid']
    assert [row['type'] for row in bad['issues']] == ['invalid_version']
    assert len(bad['transitions']) == 2 and not any(row['jump'] for row in bad['transitions'])


def test_destinations_and_unusable_custom_irs_reported_per_occurrence(tmp_path):
    directory = tmp_path / 'history'
    first = history_add(directory, 'early', _archive(tmp_path, 0))
    history_add(directory, 'other-note', first['archive'], note='Same preset')
    history_add(directory, 'later', _archive(tmp_path, 0, amplitude=.125))
    history_add(directory, 'empty', _archive(tmp_path, 2, occupied=False))
    history_add(directory, 'damaged', _archive(tmp_path, 3, amplitude=float('nan')))
    check = check_setlist(directory, ['early', 'other-note', 'later', 'empty', 'damaged'])
    conflict, empty, damaged = check['issues']
    assert conflict['type'] == 'destination_conflict' and conflict['position'] == 3
    assert conflict['other'] == 'early' and conflict['preset'] == '01A'
    assert empty['type'] == damaged['type'] == 'unusable_ir'
    assert empty['slot'] == 2 and damaged['slot'] == 3 and not check['ready']


@pytest.mark.parametrize('bad', ['tone', 'replacement', 'sample', 'missing', 'manifest', 'link', 'hardlink', 'rename'])
def test_tampering_and_missing_assets_never_pass_history_or_setlist(tmp_path, bad):
    directory = tmp_path / 'history'
    good = history_add(directory, 'one', _archive(tmp_path))
    other = history_add(directory, 'two', _archive(tmp_path, 1), sample=_take(tmp_path, .5))
    archive, take = Path(other['archive']), Path(other['sample'])
    label = 'two'
    if bad == 'tone':
        archive.write_text('{}')
    if bad == 'replacement':
        archive.write_bytes(Path(good['archive']).read_bytes())
    if bad == 'sample':
        take.write_bytes(_take(tmp_path, .25).read_bytes())
    if bad == 'missing':
        take.unlink()
    if bad == 'manifest':
        path = archive.parent / 'version.json'
        path.write_text(json.dumps({**json.loads(path.read_text()), 'note': 'changed'}))
    if bad == 'link':
        take.unlink()
        take.symlink_to(tmp_path / 'sample.WAV')
    if bad == 'hardlink':
        (tmp_path / 'linked').hardlink_to(take)
    if bad == 'rename':
        archive.parent.rename(directory / 'version-other')
        label = 'other'
    report = history_list(directory)
    assert not report['verified'] and report['count'] == 1 and report['issues'][0]['label'] == label
    with pytest.raises(ValueError):
        history_diff(directory, 'one', label)
    assert not check_setlist(directory, ['one', label])['ready']


@pytest.mark.parametrize('label', ['', '..', 'a/b', ' leading', 'new\nline', 'x' * 65, 1, None])
def test_bad_names_prevent_any_output(tmp_path, label):
    directory = tmp_path / 'history'
    with pytest.raises(ValueError):
        history_add(directory, label, _archive(tmp_path))
    assert not directory.exists()


@pytest.mark.parametrize('bad', ['empty', 'nonfinite', 'long', 'oversize', 'not_wav', 'archive', 'note'])
def test_bad_inputs_do_not_create_versions(tmp_path, bad):
    directory = tmp_path / 'history'
    source, take = _archive(tmp_path), _take(tmp_path, .25)
    if bad == 'empty':
        _take(tmp_path, 0)
    if bad == 'nonfinite':
        _take(tmp_path, float('nan'))
    if bad == 'long':
        sf.write(take, np.ones(8000*30 + 1), 8000)
    if bad == 'oversize':
        with take.open('r+b') as stream:
            stream.truncate(16 * 1024**2 + 1)
    if bad == 'not_wav':
        take.write_bytes(b'wrong format')
    if bad == 'archive':
        source.write_text('{"preset":1,"preset":2}')
    with pytest.raises(ValueError):
        history_add(directory, 'test', source, note='a\nb' if bad == 'note' else '', sample=take)
    assert not directory.exists()


def test_storage_and_setlist_guards(tmp_path):
    archive = _archive(tmp_path)
    checkout = tmp_path / 'project'
    (checkout / 'src' / 'nux_mg30_mcp').mkdir(parents=True)
    (checkout / 'pyproject.toml').touch()
    with pytest.raises(ValueError, match='checkout'):
        history_add(checkout / 'data', 'test', archive)
    public = tmp_path / 'public'
    public.mkdir()
    public.chmod(0o755)
    with pytest.raises(ValueError, match='owner-only'):
        history_add(public, 'test', archive)
    linked = tmp_path / 'linked'
    linked.symlink_to(tmp_path)
    with pytest.raises(ValueError, match='symlink'):
        history_add(linked, 'test', archive)
    for labels in ([], 'x', ['ok', '../../x'], ['ok'] * 129):
        with pytest.raises(ValueError):
            check_setlist(tmp_path, labels)
    for limit in (True, 0, -1, float('nan'), float('inf'), 121):
        with pytest.raises(ValueError):
            check_setlist(tmp_path, ['test'], limit)


def test_cli_and_mcp_history_tools_offline(tmp_path, capsys):
    from nux_mg30_mcp import cli, server

    root = tmp_path / 'library'
    archive = _archive(tmp_path)
    sample = _take(tmp_path, .04)

    def call(*args, expected=0):
        assert cli.main([str(a) for a in args]) == expected
        return json.loads(capsys.readouterr().out)

    assert call('history-add', root, 'v1', archive, '--sample', sample)['label'] == 'v1'
    assert json.loads(server.history_add(str(root), 'v2', str(archive)))['label'] == 'v2'
    assert call('history-list', root) == json.loads(server.history_list(str(root)))
    assert call('history-diff', root, 'v1', 'v2') == json.loads(server.history_diff(str(root), 'v1', 'v2'))
    assert call('setlist-check', root, 'v1', 'v2') == json.loads(server.check_setlist(str(root), ['v1', 'v2']))
    assert not call('setlist-check', root, 'absent', expected=1)['ready']
