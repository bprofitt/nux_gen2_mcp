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
            assert (await call('discover_irs', query='speaker'))[0]['path'] == str(source)
            data = await call('prepare_ir', source=str(source), output=str(prepared))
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
