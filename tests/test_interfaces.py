"""CLI and MCP integration with synthetic data. Never touches host MIDI ports."""
import asyncio
import json
import sys
import threading
from pathlib import Path
from unittest.mock import Mock

import pytest
import soundfile as sf
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from nux_mg30_mcp import cli, server


def test_stdio_offline_roundtrip(tmp_path):
    source = tmp_path / 'speaker.wav'
    prepared = tmp_path / 'ir.json'
    graph = tmp_path / 'graph.svg'
    sf.write(source, [0.5, 0.125], 48000, subtype='PCM_24')
    env = {'MG30_DATA_DIR': str(tmp_path), 'MG30_IR_LIBRARY': str(tmp_path),
           'PYTHONPATH': str(Path(__file__).parents[1] / 'src'), 'MG30_DEBUG_TOOLS': '0'}
    config = StdioServerParameters(command=sys.executable, args=['-m', 'nux_mg30_mcp.server'], env=env)

    async def run():
        async with stdio_client(config) as (read, write), ClientSession(read, write) as client:
            await client.initialize()
            tools = {t.name: t for t in (await client.list_tools()).tools}
            assert {'restore_preset', 'verify_preset', 'import_preset', 'export_preset',
                    'restore_ir', 'verify_ir', 'save_preset_with_ir'} <= tools.keys()
            assert {'gen2_catalogue', 'analyze_capture', 'diff_presets', 'inspect_quicktone_patch',
                    'backup_nam', 'inspect_nam_backup', 'verify_nam', 'read_collection_ir',
                    'backup_tone', 'inspect_tone', 'compare_tone', 'restore_tone_component',
                    'observe_scene_change'} <= tools.keys()
            assert not {'upload_nam', 'restore_nam', 'write_collection_ir'} & tools.keys()
            assert not any(key.startswith('debug_') for key in tools)
            assert tools['upload_ir'].inputSchema['properties']['replace']['default'] is False
            async def call(name, **kwargs):
                result = await client.call_tool(name, arguments=kwargs)
                assert not result.isError, result.content
                return json.loads(result.content[0].text)
            assert (await call('controller_info'))['write_policy']['mode'] == 'normal'
            for bad_args in ({'slot': True, 'replace': False}, {'slot': 1, 'replace': 'yes'}):
                rejected = await client.call_tool('upload_ir', arguments={
                    'prepared_file': str(prepared), 'name': 'demo', **bad_args,
                })
                assert rejected.isError and 'validation error' in rejected.content[0].text.lower()
            for bad_args in ({'target': True, 'replace': False}, {'target': 0, 'replace': 'yes'}):
                rejected = await client.call_tool('restore_tone_component', arguments={
                    'archive': 'tone.json', 'component': 'ir', **bad_args,
                })
                assert rejected.isError and 'validation error' in rejected.content[0].text.lower()
            catalogue = await call('gen2_catalogue', block='efx', query='FULL-OD HP', details=True)
            assert catalogue['read_only'] and catalogue['summary']['panels'] == 2
            assert catalogue['panels'][0]['wire_model_id'] is None
            capture = tmp_path / 'traffic.jsonl'
            capture.write_text(json.dumps({'direction': 'rx', 'hex': 'b0 50 02'}))
            report = await call('analyze_capture', source=str(capture))
            assert report['scenes']['cc80_values']['rx'] == {'2': 1}
            assert (await call('discover_irs', query='speaker'))[0]['path'] == str(source)
            data = await call('prepare_ir', source=str(source), output=str(prepared))
            native = await call('prepare_ir', source=str(source), graph='response')
            assert native['graph'] == 'native-response-v1'
            assert Path(native['output']).name == 'speaker.spectral.response.json'
            assert data['samples'] == 2048 and data['sample_rate'] == 48000
            response = await call('ir_response', source=str(prepared), output=str(graph), points=10)
            assert len(response['magnitude_db']) == 10 and graph.is_file()
            assert (await call('list_models', block='amp', query='vivo'))['models'][0]['number'] == 33
            recipe = {'blocks': {'ir': {'model': '1960', 'knobs': {'mic': 1}}}}
            assert not (await call('preview_patch', patch=recipe))['applicable']
            result = await client.call_tool('prepare_ir', arguments={'source': str(source), 'output': str(prepared)})
            assert result.isError
    asyncio.run(asyncio.wait_for(run(), 60))


def test_cli_offline_output_and_no_overwrite(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli.MG30, 'connect', lambda *args: pytest.fail('Unexpected MIDI connection'))
    assert cli.main(['models', 'amp', '--query', 'vivo']) == 0
    assert json.loads(capsys.readouterr().out)['models'][0]['number'] == 33
    patch = tmp_path / 'recipe.json'
    patch.write_text('{"blocks": {"ir": {"model": "V412", "knobs": {"position": 3}}}}')
    new = tmp_path / 'proposal.json'
    args = ['patch-preview', str(patch), '--output', str(new)]
    assert cli.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert not result['applicable'] and result['proposed_patch'] == json.loads(new.read_text())
    assert cli.main(args) == 1
    assert 'exists' in json.loads(capsys.readouterr().err)['error']


def test_cli_restore_and_verification_exit_codes(monkeypatch, capsys):
    dev = Mock()
    monkeypatch.setattr(cli, 'MG30', lambda: dev)
    dev.restore_preset.return_value = {'verified': True}
    assert cli.main(['restore', 'range.json', '32D', '--target', '01A']) == 0
    dev.restore_preset.assert_called_once_with('range.json', '32D', '01A')
    capsys.readouterr()
    dev.verify_preset.return_value = {'verified': False, 'mismatched_parts': [2]}
    assert cli.main(['verify', 'range.json', '32D']) == 1
    assert json.loads(capsys.readouterr().out)['mismatched_parts'] == [2]
    reader = Mock()
    monkeypatch.setattr(cli.workflows, 'ir_reader', lambda _: reader)
    reader.verify.return_value = {'verified': False, 'mismatches': ['graph']}
    assert cli.main(['ir-verify', '126', 'ir.json']) == 1
    assert json.loads(capsys.readouterr().out)['mismatches'] == ['graph']
    reader.restore.return_value = {'verified': True}
    assert cli.main(['ir-restore', '126', 'ir.json', '--backup', 'new.json', '--replace']) == 0
    reader.restore.assert_called_once_with(126, Path('ir.json'), 'new.json', replace=True)
    assert dev.close.call_count == 4


def test_mcp_resolves_backups_and_keeps_zero_destination(tmp_path, monkeypatch):
    monkeypatch.setenv('MG30_DATA_DIR', str(tmp_path))
    dev = Mock(lock=threading.RLock())
    monkeypatch.setattr(server, 'dev', dev)
    dev.restore_preset.return_value = dev.verify_preset.return_value = {'verified': True}
    path = tmp_path / 'backups' / 'range.json'
    for tool, operation in ((server.verify_preset, dev.verify_preset), (server.restore_preset, dev.restore_preset)):
        assert json.loads(tool('range.json', '32C', 0))['verified']
        operation.assert_called_once_with(path, '32C', 0)
    with pytest.raises(RuntimeError, match='absolute path'):
        server.restore_preset('../range.json', 0)
    server.save_patch_file('tone', {'blocks': {}})
    with pytest.raises(RuntimeError, match='exists'):
        server.save_patch_file('tone', {'blocks': {'delay': {'on': True}}})
    assert json.loads(server.load_patch_file('tone', apply=False)) == {'blocks': {}}


def test_debug_writes_cannot_bypass_backup_guards(monkeypatch):
    dev = Mock(lock=threading.RLock())
    monkeypatch.setattr(server, 'dev', dev)
    for tool in (server.debug_send_sysex, server.debug_sysex_query):
        for command in (0x07, 0x0B, 0x10, 0x58):
            with pytest.raises(RuntimeError, match='read requests'):
                tool([0x43, 0x58, 0x70, command, 1, 0, 0])
    dev.sysex.assert_not_called()


def test_relative_data_dir_and_backup_filename_precedence(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('MG30_DATA_DIR', 'local')
    path = server.new_backup('ir')
    assert path.is_absolute()
    path.write_text('backup')
    Path(path.name).write_text('different file')
    reader = Mock()
    reader.verify.return_value = {'verified': True}
    monkeypatch.setattr(server.workflows, 'ir_reader', lambda _: reader)
    assert json.loads(server.verify_ir(0, path.name))['verified']
    reader.verify.assert_called_once_with(0, path)


def test_controller_info_reports_effective_policy_and_never_opens_midi(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli.MG30, 'connect', lambda *args: pytest.fail('Unexpected MIDI connection'))
    monkeypatch.setenv('MG30_DATA_DIR', str(tmp_path / 'new'))
    monkeypatch.setenv('MG30_IR_LIBRARY', str(tmp_path))
    monkeypatch.setenv('MG30_WRITE_MODE', 'scratch')
    monkeypatch.setenv('MG30_SCRATCH_IR', '99')
    monkeypatch.setenv('MG30_SCRATCH_SLOTS', '32C,32D')
    assert cli.main(['doctor']) == 0
    report = json.loads(capsys.readouterr().out)
    assert report == json.loads(server.controller_info())
    assert report['write_policy']['ir_slots'] == [126, 127]
    assert report['write_policy']['presets'] == ['32C', '32D']
    assert report['ir_library_available'] and not (tmp_path / 'new').exists()
    monkeypatch.setenv('MG30_SCRATCH_SLOTS', '')
    assert json.loads(server.controller_info())['write_policy']['ir_slots'] == []
    monkeypatch.setenv('MG30_WRITE_MODE', 'normal')
    assert 'ir_slots' not in json.loads(server.controller_info())['write_policy']


def test_new_cli_and_mcp_offline_surfaces(monkeypatch, capsys, tmp_path):
    import struct

    from nux_mg30_mcp.ir import unpack_pairs

    monkeypatch.setattr(cli.MG30, 'connect', lambda *args: pytest.fail('Unexpected MIDI connection'))

    def run(*args):
        assert cli.main(list(args)) == 0
        return json.loads(capsys.readouterr().out)

    panels = run('gen2-catalogue')
    assert panels['summary']['controls'] == 466
    assert panels == json.loads(server.gen2_catalogue())
    captured = tmp_path / 'traffic.jsonl'
    captured.write_text(json.dumps({'direction': 'rx', 'hex': 'b0 50 01'}))
    report = tmp_path / 'review.json'
    summary = run('analyze-capture', str(tmp_path), '--output', str(report))
    assert json.loads(report.read_text()) == summary == json.loads(server.analyze_capture(str(captured)))
    assert not report.stat().st_mode & 0o077
    assert cli.main(['analyze-capture', str(captured), '--output', str(report)]) == 1
    capsys.readouterr()

    bank = tmp_path / 'bank.mg30patch'
    folder = Path(__file__).parent / 'fixtures' / 'gen2'
    parts = [json.loads((folder / f'current{i}.json').read_text()) for i in range(3)]
    payload = b''.join(unpack_pairs(part[7:]) for part in parts)
    audio = bytes(8188) + struct.pack('<f', 0.125)
    record = payload + struct.pack('<I32s44x', 1, b'Cab') + audio + bytes(1200)
    bank.write_bytes(b''.join(struct.pack('<I', program) + record for program in (0, 1)))
    data = run('quicktone-inspect', str(bank), '--preset', '01A')
    assert data == json.loads(server.inspect_quicktone_patch(str(bank), 0))
    assert len(data['presets'][0]['decoded']) == 3
    diff = run('preset-diff', str(bank), str(bank), '--before-preset', '01A', '--after-preset', '01B')
    assert diff['preset_payloads_equal'] and diff == json.loads(server.diff_presets(str(bank), str(bank), 0, 1))
    response = run('ir-response', str(bank), '--preset', '01A', '--points', '8')
    assert response == json.loads(server.ir_response(str(bank), points=8, preset=0))
    assert response['source_format'] == 'quicktone'
    assert response['magnitude_db'] == pytest.approx([-18.0618] * 8)


def test_tone_cli_and_mcp_explicit_restore(monkeypatch, capsys, tmp_path):
    device = Mock(lock=threading.RLock())
    monkeypatch.setattr(cli, 'MG30', lambda: device)
    monkeypatch.setattr(server, 'dev', device)
    monkeypatch.setenv('MG30_DATA_DIR', str(tmp_path))
    restore = Mock(return_value={'verified': True})
    compare = Mock(return_value={'verified': False, 'ir_mismatches': ['metadata']})
    monkeypatch.setattr(cli.tone_archive, 'restore_tone_component', restore)
    monkeypatch.setattr(cli.tone_archive, 'compare_tone', compare)
    assert cli.main(['tone-compare', 'original.json', '--target', '01A']) == 1
    compare.assert_called_once_with(device, 'original.json', '01A')
    assert json.loads(capsys.readouterr().out)['ir_mismatches'] == ['metadata']
    assert cli.main(['tone-restore', 'original.json', '01A', 'ir', '--replace']) == 0
    restore.assert_called_once_with(device, 'original.json', '01A', 'ir', replace=True)
    backup = tmp_path / 'backups' / 'original.json'
    assert json.loads(server.restore_tone_component('original.json', 0, 'preset'))['verified']
    restore.assert_called_with(device, backup, 0, 'preset', replace=False)
    assert not json.loads(server.compare_tone('original.json', 0))['verified']
    compare.assert_called_with(device, backup, 0)


def test_read_only_comparisons_signal_mismatch(monkeypatch, capsys, tmp_path):
    from nux_mg30_mcp import collection

    device = Mock(lock=threading.RLock())
    monkeypatch.setattr(cli, 'MG30', lambda: device)
    monkeypatch.setattr(server, 'dev', device)
    monkeypatch.setenv('MG30_DATA_DIR', str(tmp_path))
    fake = Mock(return_value={'verified': False})
    monkeypatch.setattr(cli.nam_readback, 'verify_nam', fake)
    monkeypatch.setattr(cli.nam_readback, 'inspect_nam_backup', fake)
    monkeypatch.setattr(collection, 'read_collection', fake)
    for args in (['nam-verify', '0', 'amp.nam', '--submodel', '1'],
                 ['nam-inspect', 'slot.json', '--source', 'amp.namb'],
                 ['collection-read', '63', '--source', 'cab.json']):
        assert cli.main(args) == 1
        assert json.loads(capsys.readouterr().out) == {'verified': False}
    assert device.connect.call_count == 2
    server.verify_nam(0, 'slot.json')
    fake.assert_called_with(device, 0, tmp_path / 'backups' / 'slot.json', 0)
    server.read_collection_ir(0, output='audio.json')
    fake.assert_called_with(device, 0, None, tmp_path / 'backups' / 'audio.json')


@pytest.mark.parametrize('arguments', [
    ['tone-restore', 'archive.json', '32D', 'ir'], ['ir-restore', '1', 'cab.json'],
    ['ir-qualify-delta', '1', 'backup.json'], ['ir-upload', '1', 'cab.json', '--name', 'Amp'],
])
def test_occupied_slot_permission_cannot_be_abbreviated(arguments):
    parser = cli.build_parser()
    with pytest.raises(SystemExit) as exc:
        parser.parse_args([*arguments, '--r'])
    assert exc.value.code == 2
    assert parser.parse_args([*arguments, '--replace']).replace is True
    assert parser.parse_args(arguments).replace is False


def test_backup_precedence_across_read_only_mcp_tools(tmp_path, monkeypatch):
    from nux_mg30_mcp import collection, ir_response

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('MG30_DATA_DIR', 'local')
    path = server.new_backup('snapshot')
    path.write_text('backup')
    Path(path.name).write_text('different file')
    fake = Mock(return_value={})
    monkeypatch.setattr(server.preset_diff, 'diff_presets', fake)
    monkeypatch.setattr(collection, 'read_collection', fake)
    monkeypatch.setattr(ir_response, 'analyze_ir', fake)
    server.read_collection_ir(1, path.name)
    fake.assert_called_with(server.dev, 1, path, None)
    server.diff_presets(path.name, './' + path.name)
    fake.assert_called_with(server.dev, path, Path(path.name), None, None)
    server.ir_response(path.name)
    fake.assert_called_with(path, '', 120, None)
