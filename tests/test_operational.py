import pytest

from nux_mg30_mcp import protocol as P
from nux_mg30_mcp.ir_library import discover, inspect
from nux_mg30_mcp.write_policy import permit_ir, permit_preset


def test_normal_mode_accepts_explicit_destinations_without_environment(monkeypatch):
    monkeypatch.delenv('MG30_WRITE_MODE', raising=False)
    monkeypatch.delenv('MG30_SCRATCH_PRESET', raising=False)
    monkeypatch.delenv('MG30_SCRATCH_IR', raising=False)
    for program in (0, 126, 127):
        permit_preset(program)
        permit_ir(program)
    with pytest.raises(ValueError):
        permit_preset(128)
    with pytest.raises(ValueError):
        permit_ir(128)


def test_scratch_mode_pairs_preset_and_ir(monkeypatch):
    monkeypatch.setenv('MG30_WRITE_MODE', 'scratch')
    monkeypatch.setenv('MG30_SCRATCH_SLOTS', '32C,32D')
    permit_preset(P.preset_program('32C'))
    permit_ir(126)
    permit_ir(127)
    with pytest.raises(RuntimeError, match='outside'):
        permit_preset(125)
    with pytest.raises(RuntimeError, match='outside'):
        permit_ir(125)


def test_library_discovers_nested_wavs_without_mutation(monkeypatch, tmp_path):
    root = tmp_path / 'IRs'
    nested = root / 'original' / 'Fender'
    nested.mkdir(parents=True)
    source = nested / 'Vibrolux.wav'
    source.write_bytes(b'not a wav')
    monkeypatch.setenv('MG30_IR_LIBRARY', str(root))
    assert discover('vibrolux')[0]['path'] == str(source)
    with pytest.raises(ValueError, match='Expected RIFF'):
        inspect(str(source))
    with pytest.raises(ValueError, match='inside'):
        inspect(str(tmp_path / 'elsewhere.wav'))
