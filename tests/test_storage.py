"""Local file invariants shared by preset, patch and IR operations."""
import pytest

from nux_mg30_mcp.storage import new_backup, read_json, write_json


def test_private_exclusive_backup(tmp_path, monkeypatch):
    monkeypatch.setenv('MG30_DATA_DIR', str(tmp_path))
    path = new_backup('preset_32D')
    assert path.parent == tmp_path / 'backups'
    assert path != new_backup('preset_32D')
    write_json(path, {'name': 'café'})
    assert path.stat().st_mode & 0o077 == 0
    assert read_json(path, label='test', limit=path.stat().st_size) == {'name': 'café'}
    with pytest.raises(FileExistsError):
        write_json(path, {})
    with pytest.raises(ValueError, match='size limit'):
        read_json(path, label='test', limit=path.stat().st_size - 1)


@pytest.mark.parametrize('bad_json', ['[]', '{"a":{"b":1,"b":2}}', 'null', '{"a":'])
def test_reject_invalid_json_objects(tmp_path, bad_json):
    path = tmp_path / 'file.json'
    path.write_text(bad_json)
    with pytest.raises(ValueError):
        read_json(path, label='test', limit=200)


def test_refuse_existing_symlink_and_invalid_content(tmp_path):
    path = tmp_path / 'existing'
    link = tmp_path / 'symlink'
    link.symlink_to(path)
    with pytest.raises(FileExistsError):
        write_json(link, {})
    with pytest.raises(ValueError):
        write_json(path, {'gain': float('nan')})
    assert not path.exists()
