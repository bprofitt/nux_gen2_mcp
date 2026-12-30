"""Synthetic, already connected device with exactly the supported read requests."""
import json
import struct
from collections import Counter
from pathlib import Path

import pytest

from nux_mg30_mcp import protocol as P
from nux_mg30_mcp.device import MG30
from nux_mg30_mcp.ir import pack_pairs, unpack_pairs
from nux_mg30_mcp.nam import pack_bits, unpack_bits
from nux_mg30_mcp.qualification import qualify_stock

FIX = Path(__file__).parent / 'fixtures' / 'gen2'


class Reads:
    def __init__(self):
        self.calls = Counter()
        self.parts = [json.loads((FIX / f'current{n}.json').read_text()) for n in range(3)]
        self.fault = None
        self.audio = bytes(8188) + struct.pack('<f', 0.125)
        self.model = bytes(range(256)) * 32

    def query(self, data, predicate, **kwargs):
        assert data[:3] == P.HEADER and data[4] == P.OP_READ
        cmd = data[3]
        self.calls[cmd] += 1
        if cmd == 0x15:
            body = [73, 0, 0, 1, 0, 0, 0, 0]
        elif cmd in (P.CMD_CURRENT, P.CMD_PRESET):
            slot, part = data[5:7]
            assert slot == (73 if cmd == P.CMD_CURRENT else 24)
            body = [slot, part] + P.set_slots(self.parts[part], P.name_slots('Private Tone'))[7:]
        elif cmd == 9:
            assert data[5] == 24
            body = [24] + pack_pairs(struct.pack('<I32s', 1, b'Private Cabinet'))
        elif cmd in (0x10, 0x11, 0x6A):
            slot, offset = struct.unpack('<HH', unpack_pairs(data[5:11]))
            assert slot == (62 if cmd == 0x6A else 24)
            start = offset * 4
            audio = bytes(128) if cmd == 0x11 else self.audio[start:start+128]
            body = data[5:11] + pack_pairs(audio)
        else:
            assert cmd == 0x58
            request = unpack_bits(data[5:], 148)
            _, slot, sub, _, start, _ = struct.unpack_from('<4BII', request)
            assert slot == 9
            if sub == 4:
                body = pack_bits(struct.pack('<4BII128s', 0, 9, 4, 0, 0, 128, b'Private Amp'))
            else:
                body = pack_bits(request[:12] + self.model[start:start+136])
        reply = P.HEADER + [cmd, P.OP_DATA] + body
        if self.fault:
            self.fault(cmd, self.calls[cmd], reply)
        assert predicate(reply)
        return reply


@pytest.fixture
def device():
    dev = MG30()
    dev.port = dev.transport = Reads()
    dev.identity = {'model': 'MG-30', 'firmware': 'v6.0.5'}
    return dev


def assert_private(report, path):
    content = (path / 'summary.json').read_text()
    assert json.loads(content) == report
    for token in ('Private', '07A', '19B', 'sha256', str(path), 'raw_hex', 'parts": [', 'payload_hex'):
        assert token not in content
    assert path.stat().st_mode & 0o077 == 0
    assert all(not file.stat().st_mode & 0o077 for file in path.iterdir())


def test_default_checks_keep_current_and_stored_distinct(device, tmp_path):
    output = tmp_path / 'evidence'
    report = qualify_stock(device, '07A', output)
    assert report['status'] == 'passed' and report['failed_stage'] is None
    assert report['checks']['nam_backup'] == report['checks']['collection_backup'] == 'not_requested'
    assert report['checks']['current_recheck'] == report['checks']['tone_compare'] == 'passed'
    assert report['next_checks']
    assert set(p.name for p in output.iterdir()) == {'tone.json', 'current.json', 'summary.json'}
    current = json.loads((output / 'current.json').read_text())
    assert current['parts'][0][5] == 73 and current['scene_field'] == 1
    assert '07A' in json.loads((output / 'tone.json').read_text())['preset']
    assert device.transport.calls == {0x15: 4, 0x0C: 6, 0x0B: 12, 9: 4, 0x10: 128, 0x11: 20}
    assert_private(report, output)


def test_full_checks_read_every_asset_twice_and_compare_saved_references(device, tmp_path):
    first, second = tmp_path / 'first', tmp_path / 'second'
    report = qualify_stock(device, 24, first, nam_slot=9, collection_slot=62)
    assert report['status'] == 'passed'
    assert device.transport.calls[0x58] == 126 and device.transport.calls[0x6A] == 128
    assert_private(report, first)
    report = qualify_stock(device, 24, second, nam_slot=9, nam_source=first / 'nam.json',
                           collection_slot=62, collection_source=first / 'collection.json')
    assert set(report['checks'].values()) == {'passed'}
    assert_private(report, second)
    assert (first / 'nam.json').read_bytes() == (second / 'nam.json').read_bytes()


@pytest.mark.parametrize('bad', [
    {'nam_slot': -1}, {'nam_slot': 10}, {'nam_slot': True}, {'nam_source': 'missing'},
    {'collection_slot': 64}, {'collection_slot': False}, {'collection_source': 'missing'},
    {'submodel': 1}, {'submodel': False},
])
def test_invalid_options_do_no_io(tmp_path, bad):
    with pytest.raises(ValueError):
        qualify_stock(None, 24, tmp_path / 'new', **bad)
    assert not list(tmp_path.iterdir())


def test_exclusive_destination_and_external_only(tmp_path):
    with pytest.raises(FileExistsError):
        qualify_stock(None, 24, tmp_path)
    dangling = tmp_path / 'dangling'
    dangling.symlink_to(tmp_path / 'missing')
    with pytest.raises(FileExistsError):
        qualify_stock(None, 24, dangling)
    checkout = tmp_path / 'project'
    (checkout / 'src/nux_mg30_mcp').mkdir(parents=True)
    (checkout / 'pyproject.toml').touch()
    link = tmp_path / 'link'
    link.symlink_to(checkout)
    with pytest.raises(ValueError, match='checkout'):
        qualify_stock(None, 24, link / 'evidence')
    assert not (checkout / 'evidence').exists()


def test_wrong_firmware_reports_only_stage(device, tmp_path):
    device.identity['firmware'] = 'Private Version'
    path = tmp_path / 'failed'
    result = qualify_stock(device, 24, path)
    assert result['failed_stage'] == 'connection' and not device.transport.calls
    assert_private(result, path)


def test_raw_capture_cannot_be_nested_in_report(tmp_path, monkeypatch):
    monkeypatch.setenv('MG30_CAPTURE_DIR', str(tmp_path / 'new' / 'raw'))
    with pytest.raises(ValueError, match='separate paths'):
        qualify_stock(None, 24, tmp_path / 'new')
    assert not list(tmp_path.iterdir())


def test_port_hint_used_only_for_new_connection(device, tmp_path, monkeypatch):
    transport = device.transport
    device.port = device.transport = None
    ports = []

    def connect(hint):
        ports.append(hint)
        device.port = device.transport = transport

    monkeypatch.setattr(device, 'connect', connect)
    for hint in ('Private Port', 'Already connected'):
        path = tmp_path / hint
        report = qualify_stock(device, 24, path, port_hint=hint)
        assert report['status'] == 'passed'
        assert_private(report, path)
    assert ports == ['Private Port']


@pytest.mark.parametrize('cmd,number,index,stage', [
    (0x15, 2, 8, 'current_parts'), (0x15, 3, 5, 'position_recheck'),
    (0x0C, 6, -1, 'current_recheck'), (0x0B, 4, -1, 'tone_backup'),
    (0x11, 11, -1, 'tone_compare'), (0x58, 65, -1, 'nam_compare'),
    (0x6A, 128, -1, 'collection_compare'),
])
def test_first_change_stops_remaining_checks(device, tmp_path, cmd, number, index, stage):
    def fault(command, count, data):
        if command == cmd and count == number:
            data[index] ^= 1
    device.transport.fault = fault
    path = tmp_path / 'failed'
    result = qualify_stock(device, 24, path, nam_slot=9, collection_slot=62)
    assert result['status'] == 'failed' and result['failed_stage'] == stage
    assert result['checks'][stage] == 'failed' and result['diagnostic']
    if stage != 'current_recheck':
        assert result['checks']['current_recheck'] == 'not_run'
    assert_private(result, path)


def test_timeout_redaction_and_preservation(device, tmp_path):
    def fault(command, count, data):
        if command == 0x58 and count == 2:
            raise TimeoutError('Private message /secret/ 07A')
    device.transport.fault = fault
    path = tmp_path / 'timeout'
    report = qualify_stock(device, 24, path, nam_slot=9, collection_slot=62)
    assert report['failed_stage'] == 'nam_backup' and 'Timed out' in report['diagnostic']
    assert not device.transport.calls[0x6A]
    assert set(p.name for p in path.iterdir()) == {'tone.json', 'current.json', 'summary.json'}
    assert_private(report, path)


@pytest.mark.parametrize('asset', ['nam', 'collection'])
def test_mismatching_local_source_is_distinct_from_unstable_reads(device, tmp_path, asset):
    first = tmp_path / 'first'
    qualify_stock(device, 24, first, nam_slot=9, collection_slot=62)
    options = {f'{asset}_slot': 9 if asset == 'nam' else 62, f'{asset}_source': first / f'{asset}.json'}
    device.transport.model = bytes(8192)
    device.transport.audio = bytes(8192)
    report = qualify_stock(device, 24, tmp_path / 'second', **options)
    assert report['failed_stage'] == f'{asset}_source'
    assert report['checks'][f'{asset}_compare'] == 'passed'


@pytest.mark.parametrize('extended', [False, True])
def test_one_command_audit_matches_fresh_traffic(tmp_path, monkeypatch, capsys, extended):
    from nux_mg30_mcp import cli, transport

    class Captured(Reads):
        def __init__(self, hint, capture):
            super().__init__()
            self.name = 'synthetic'
            self.input = self.output = self
            self.path = Path(capture)
            self.path.mkdir()

        def close(self):
            pass

        def query(self, data, predicate, **kwargs):
            if data == [67, 88, 0]:
                reply = json.loads((FIX / 'identity.json').read_text())
            elif data == P.editor_version_request():
                reply = P.HEADER + [0x62, P.OP_ACK, 1] + [0] * 7
            else:
                reply = super().query(data, predicate, **kwargs)
            with (self.path / 'traffic.jsonl').open('a') as stream:
                for direction, payload in [('tx', data), ('rx', reply)]:
                    event = {'direction': direction, 'hex': bytes([240, *payload, 247]).hex(' ')}
                    print(json.dumps(event), file=stream)
            assert predicate(reply)
            return reply

    monkeypatch.setattr(transport, 'MidiTransport', Captured)
    output, raw = tmp_path / 'receipt', tmp_path / 'wire'
    args = ['--capture', str(raw), 'qualify-stock', '07A', str(output), '--audit']
    if extended:
        args += ['--nam-slot', '9', '--collection-slot', '62']
    code = cli.main(args)
    result = json.loads(capsys.readouterr().out)
    assert code == 0, result
    assert result == json.loads((output / 'audit.json').read_text())
    assert result['status'] == 'passed' and not result['traffic_issues']
    assert (output / 'traffic-summary.json').is_file()
    assert 'Private' not in json.dumps(result)

    from nux_mg30_mcp.qualification import audit_traffic
    with (raw / 'traffic.jsonl').open('a') as stream:
        print(json.dumps({'direction': 'tx', 'hex': 'b0 0b 30'}), file=stream)
    other = tmp_path / 'other'
    other.mkdir()
    assert audit_traffic(other, raw, result['qualification'])['status'] == 'review'


def test_audit_missing_capture_and_failed_connection(tmp_path, monkeypatch, capsys):
    from nux_mg30_mcp import cli, transport

    calls = []

    def missing(*args):
        calls.append(True)
        raise RuntimeError('private port data')

    monkeypatch.setattr(transport, 'MidiTransport', missing)
    output = tmp_path / 'receipt'
    args = ['qualify-stock', '07A', str(output), '--audit']
    assert cli.main(args) == 1
    assert cli.main(['--capture', str(tmp_path), *args]) == 1
    assert not calls and not output.exists()
    capsys.readouterr()
    assert cli.main(['--capture', str(tmp_path / 'wire'), *args]) == 1
    result = json.loads(capsys.readouterr().out)
    assert len(calls) == 1 and 'private port' not in json.dumps(result)
    assert result['status'] == 'review' and result['qualification']['failed_stage'] == 'connection'
    assert result['traffic_issues'] and (output / 'audit.json').is_file()
