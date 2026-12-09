"""Synthetic GEN2-layout fixtures; no private device traffic is distributed."""
import json
from pathlib import Path

import pytest

from nux_mg30_mcp import protocol as P
from nux_mg30_mcp.device import MG30

FIX = Path(__file__).parent / 'fixtures' / 'gen2'


def fixture(name):
    return json.loads((FIX / (name + '.json')).read_text())


def test_synthetic_gen2_layout():
    for i in range(3):
        d = fixture(f'current{i}')
        P.validate_part(d)
        assert d[6] == i
        assert P.get_name(d) == 'GEN2 fixture'
        assert P.get_chain(d) == P.CHAIN_NAMES
        assert P.get_block_switch(d, 'amp') == (16, True)
        assert P.get_knobs(d, 'amp')[:4] == [42, 50, 50, 50]
        assert P.set_slots(d, {}) == d


def test_identity_and_source_derived_version():
    assert P.decode_identity(fixture('identity')) == {'model': 'MG-30', 'firmware': 'v6.0.5'}
    assert P.editor_version_request() == [67, 88, 112, 98, 1, 2, 6, 7, 16, 0, 0, 0, 0]
    with pytest.raises(ValueError):
        P.decode_identity([67, 88, 16])


def test_reject_incompatible_length_and_chain():
    with pytest.raises(ValueError):
        P.validate_part(fixture('v4-incompatible'))
    with pytest.raises(ValueError):
        P.validate_part(P.set_slots(fixture('current0'), {94: 0, 95: 0}))
    with pytest.raises(ValueError):
        P.read_request(P.CMD_CURRENT, 128, 0)
    with pytest.raises(ValueError):
        P.read_request(P.CMD_CURRENT, 0, 3)


class ReplayTransport:
    def __init__(self, *_):
        self.name = 'MG-30 fixture'
        self.output = self.input = self
        self.sent = []

    def close(self):
        pass

    def query(self, data, pred, **_):
        self.sent.append(data)
        if data == [67, 88, 0]:
            reply = fixture('identity')
        elif data == P.editor_version_request():
            reply = [67, 88, 112, 98, 3, 1, 0, 0, 0, 0, 0, 0, 0]
        elif data == P.HEADER + [21, 0]:
            reply = [67, 88, 112, 21, 2, 0, 3, 8, 0, 0, 0, 0, 0]
        else:
            reply = fixture('current0')
        assert pred(reply)
        return reply


def test_qualified_connection_requires_identity_handshake_and_state(monkeypatch):
    monkeypatch.setattr('nux_mg30_mcp.transport.MidiTransport', ReplayTransport)
    d = MG30()
    d.connect()
    assert all(d.qualification.values())
    assert d.transport.sent[:3] == [[67, 88, 0], P.editor_version_request(), P.HEADER+[21, 0]]
    assert d.snapshot()['amp']['knobs']['gain'] == 42
    d.close()
    assert d.current_program is None and not d.live


def test_connection_failure_is_not_functional_success(monkeypatch):
    class NoReply(ReplayTransport):
        def query(self, *_a, **_k):
            raise TimeoutError('no physical response')
    monkeypatch.setattr('nux_mg30_mcp.transport.MidiTransport', NoReply)
    d = MG30()
    with pytest.raises(TimeoutError):
        d.connect()
    assert d.port is None
    assert not d.qualification['device_responded']
    assert not d.qualification['state_decoded']


def test_persistent_write_guard_sends_nothing(monkeypatch):
    monkeypatch.setenv('MG30_WRITE_MODE', 'scratch')
    monkeypatch.setenv('MG30_SCRATCH_SLOTS', '32C')
    d = MG30()
    d.transport = ReplayTransport()
    with pytest.raises(RuntimeError, match='outside'):
        d.write_preset(127, [fixture(f'current{i}') for i in range(3)])
    assert not d.transport.sent


def test_chain_validation_and_guard_precede_io(monkeypatch):
    d = MG30()
    with pytest.raises(ValueError, match='twelve'):
        d.save_signal_chain('32D', ['amp'] * 12)
    monkeypatch.setenv('MG30_WRITE_MODE', 'scratch')
    monkeypatch.setenv('MG30_SCRATCH_SLOTS', '32C')
    with pytest.raises(RuntimeError, match='outside'):
        d.save_signal_chain('32D', P.CHAIN_NAMES)


def test_chain_changes_only_requested_slots(monkeypatch):
    monkeypatch.setenv('MG30_SCRATCH_PRESET', '32D')
    d = MG30()
    original = [fixture(f'current{i}') for i in range(3)]
    monkeypatch.setattr(d, 'ensure', lambda: None)
    monkeypatch.setattr(d, 'read_preset', lambda *args: original)
    captured = []
    monkeypatch.setattr(d, 'write_preset', lambda p, parts: captured.extend(parts) or {'verified': True})
    order = list(reversed(P.CHAIN_NAMES))
    result = d.save_signal_chain('32D', order)
    assert result['verified'] and result['parts_updated'] == [0, 1, 2]
    for before, after in zip(original, captured):
        assert P.get_chain(after) == order
        restored = P.set_slots(after, {k: P.get_slot(before, k) for k in P.CHAIN_SLOTS})
        assert restored == before
