"""Device logic against a fake MG-30 that answers SysEx like the real one."""
import json
import time
from pathlib import Path

import mido
import pytest

from nux_mg30_mcp import device as D
from nux_mg30_mcp import protocol as P

PART0 = json.loads((Path(__file__).parent / "fixtures" / "preset_07A.json").read_text())["part0"]
FIX = [PART0[:6] + [p] + PART0[7:] for p in range(3)]


class FakeMG30:
    """Minimal emulation: an edit buffer, 128 memory slots, read/write/commit replies."""

    def __init__(self, dev):
        self.dev = dev
        self.sent = []
        self.memory = {p: [list(d[:5]) + [p] + list(d[6:]) for d in FIX] for p in range(128)}
        self.current = 24

    def reply(self, data):
        self.dev.on_incoming(mido.Message("sysex", data=data))

    def send(self, msg):
        self.sent.append(msg)
        if msg.type == "program_change":
            self.current = msg.program
            return
        if msg.type != "sysex":
            return
        d = list(msg.data)
        cmd, op = d[3], d[4]
        if op == P.OP_READ and cmd in (P.CMD_PRESET, P.CMD_CURRENT):
            prog = self.current if cmd == P.CMD_CURRENT else d[5]
            part = self.memory[prog][d[6]]
            self.reply([0x43, 0x58, 0x70, cmd, P.OP_DATA, prog] + part[6:])
        elif op == P.OP_WRITE and cmd == P.CMD_PRESET:
            self.memory[d[5]][d[6]] = [0x43, 0x58, 0x70, P.CMD_PRESET, P.OP_DATA] + d[5:]
            self.reply([0x43, 0x58, 0x70, P.CMD_PRESET, P.OP_ACK, d[5], d[6], 0, 0, 0, 0, 0, 0])
        elif cmd == P.CMD_COMMIT:
            self.reply([0x43, 0x58, 0x70, P.CMD_COMMIT, P.OP_ACK, d[5], d[6], 0, 0, 0, 0, 0, 0])

    def close(self):
        pass


@pytest.fixture
def dev(monkeypatch, tmp_path):
    monkeypatch.setattr(D, "SEND_GAP_S", 0)
    monkeypatch.setenv("MG30_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MG30_WRITE_MODE", "normal")
    d = D.MG30()
    d.port = FakeMG30(d)
    d.identity = {'model': 'MG-30', 'firmware': 'v6.0.5'}
    d.current_program = 24
    d.sync_from_device()
    return d


def ccs(dev):
    return [(m.control, m.value) for m in dev.port.sent if m.type == "control_change"]


def test_sync_reads_models(dev):
    snap = dev.snapshot()
    assert snap["amp"]["model_number"] == 33
    assert snap["amp"]["model"] == "Vivo" and snap["amp"]["knobs"]["gain"] == 55


def test_set_model_by_name_and_bypass(dev):
    dev.set_model("amp", "Uber")
    dev.set_model("ir", "1960")                   # numeric-looking name resolves to the model, not #1960
    dev.set_model("delay", "Digital Delay", on=False)
    assert ccs(dev) == [(3, 25), (9, 6), (7, 2 + 64)]


def test_set_block_keeps_model(dev):
    dev.set_block("amp", False)
    dev.set_block("amp", True)
    assert ccs(dev) == [(3, 33 + 64), (3, 33)]


def test_knob_labels_follow_model(dev):
    dev.set_knob("eq", "1.2k", 63)                # label, not index
    dev.set_knob("amp", "middle", 68)
    dev.set_knob("amp", 1, 60)
    assert ccs(dev) == [(35, 63), (27, 68), (24, 60)]
    with pytest.raises(ValueError):
        dev.set_knob("amp", "gain", 150)
    with pytest.raises(ValueError):
        dev.set_knob("amp", "nonexistent", 10)


def test_save_and_rename_roundtrip(dev):
    original = dev.read_preset(P.CMD_PRESET, 25)
    parts = [P.set_slots(d, P.name_slots("Solo BODOM")) for d in dev.read_current()]
    res = dev.write_preset(25, parts)
    assert {k: v for k, v in res.items() if k != 'backup'} == {
        "preset": "07B", "parts_acked": [True, True, True], "committed": True,
        "verified": True, "name": "Solo BODOM"}
    assert json.loads(Path(res['backup']).read_text())['07B'] == original
    assert dev.decode(dev.read_part(P.CMD_PRESET, 25, 0))["blocks"]["amp"]["model"] == "Vivo"


def test_invalid_patch_does_not_partially_edit(dev):
    with pytest.raises(ValueError):
        dev.apply_patch({'blocks': {'amp': {'knobs': {'gain': 60}}, 'dly': {'knobs': {'invalid': 20}}}})
    assert ccs(dev) == []


def test_save_verifies_later_parts(dev, monkeypatch, tmp_path):
    parts = dev.read_current()
    original = dev.read_preset(P.CMD_PRESET, 25)
    bad = [list(d) for d in original]
    bad[2] = P.set_slots(bad[2], P.name_slots('different'))
    replies = iter([original, bad])
    monkeypatch.setattr(dev, 'read_preset', lambda *_: next(replies))
    with pytest.raises(RuntimeError, match='readback differs in part 2') as err:
        dev.write_preset(25, parts)
    backup, = (tmp_path / 'backups').glob('*.json')
    assert str(backup) in str(err.value)
    assert json.loads(backup.read_text()) == {'07B': original}


def test_missing_write_ack_stops_before_commit(dev, monkeypatch):
    parts = dev.read_current()
    original = dev.read_preset(P.CMD_PRESET, 25)
    monkeypatch.setattr(dev, 'read_preset', lambda *_: original)
    monkeypatch.setattr(dev, 'wait_for', lambda *_: None)
    with pytest.raises(RuntimeError, match='stopped before commit'):
        dev.write_preset(25, parts)
    assert not any(m.type == 'sysex' and m.data[3] == P.CMD_COMMIT for m in dev.port.sent)


def test_backup_restore_to_slot_zero_and_undo(dev, tmp_path):
    source = dev.port.memory[24]
    source[1] = P.set_slots(source[1], P.name_slots('changed part'))
    backup = tmp_path / 'presets.json'
    assert dev.backup_presets(backup, 24, 25) == {'backup': str(backup), 'presets': 2}
    assert backup.stat().st_mode & 0o077 == 0
    saved = backup.read_bytes()
    with pytest.raises(FileExistsError):
        dev.backup_presets(backup, 0, 0)
    assert backup.read_bytes() == saved
    before = dev.read_preset(P.CMD_PRESET, 0)
    other = dev.read_preset(P.CMD_PRESET, 25)
    result = dev.restore_preset(backup, '07A', target=0)
    assert result['preset'] == '01A' and result['verified']
    assert dev.port.memory[0][1][7:] == source[1][7:]
    assert dev.port.memory[25] == other
    undo = dev.restore_preset(result['backup'], '01A')
    assert undo['backup'] != result['backup']
    assert dev.port.memory[0] == before


def test_verify_compares_every_part_without_changing_slots(dev, tmp_path, monkeypatch):
    backup = tmp_path / 'bank.json'
    dev.backup_presets(backup, 24, 25)
    dev.port.sent.clear()
    monkeypatch.setenv('MG30_WRITE_MODE', 'scratch')
    monkeypatch.setenv('MG30_SCRATCH_SLOTS', '32D')
    assert dev.verify_preset(backup, '07A', 25) == {
        'source': '07A', 'preset': '07B', 'verified': True, 'mismatched_parts': []}
    for i in [1, 2]:
        dev.port.memory[25][i][-1] ^= 1
    result = dev.verify_preset(backup, '07B')
    assert not result['verified'] and result['mismatched_parts'] == [1, 2]
    assert all(m.type == 'sysex' and m.data[4] == P.OP_READ for m in dev.port.sent)
    with pytest.raises(RuntimeError, match='outside'):
        dev.restore_preset(backup, '07B')


@pytest.mark.parametrize("preset", ["current", "07A", 24])
def test_export_import_raw_parts_only(dev, tmp_path, preset):
    path = tmp_path / "saved.json"
    exported = dev.export_preset(preset, path)
    assert exported == json.loads(path.read_text())
    with pytest.raises(FileExistsError):
        dev.export_preset(preset, path)
    exported['decoded'][0]['name'] = 'ignored'
    path.write_text(json.dumps(exported))
    assert dev.import_preset(path, '07B')['name'] == P.get_name(exported['parts'][0])
    for data, original in zip(dev.port.memory[25], exported['parts']):
        assert data[7:] == original[7:]


@pytest.mark.parametrize('bad_identity', [None, {'model': 'Other', 'firmware': 'v6.0.5'},
                                         {'model': 'MG-30', 'firmware': 'v5.0.2'}])
def test_import_mismatched_identity_does_not_send(dev, tmp_path, bad_identity):
    path = tmp_path / 'bad.json'
    path.write_text(json.dumps({'identity': bad_identity, 'parts': dev.read_current()}))
    dev.port.sent.clear()
    with pytest.raises(ValueError, match='identity'):
        dev.import_preset(path, 25)
    assert not dev.port.sent


@pytest.mark.parametrize('bad_json', ['[]', '{}', '{"07A":[],"07A":[]}', '{"07A":null}',
                                      '{"07A":[1,2,3]}', '{"07A":[[1],[],null]}'])
def test_restore_rejects_malformed_file_before_connect(tmp_path, bad_json, monkeypatch):
    path = tmp_path / 'bad.json'
    path.write_text(bad_json)
    dev = D.MG30()
    monkeypatch.setattr(dev, 'connect', lambda: pytest.fail('must not connect'))
    with pytest.raises(ValueError):
        dev.restore_preset(path, '07A')


@pytest.mark.parametrize('offset,value', [(3, P.CMD_CURRENT), (5, 25), (6, 0), (219, True), (219, 0.0)])
def test_restore_rejects_inconsistent_or_invalid_source_parts(dev, tmp_path, offset, value):
    parts = dev.read_preset(P.CMD_PRESET, 24)
    parts[2][offset] = value
    path = tmp_path / 'bad.json'
    path.write_text(json.dumps({'07A': parts}))
    dev.port.sent.clear()
    with pytest.raises(ValueError):
        dev.restore_preset(path, '07A', '07B')
    assert not dev.port.sent


def test_restore_rejects_mislabeled_backup(dev, tmp_path):
    path = tmp_path / 'bad.json'
    path.write_text(json.dumps({'07A': dev.read_preset(P.CMD_PRESET, 25)}))
    dev.port.sent.clear()
    with pytest.raises(ValueError, match='source or program'):
        dev.restore_preset(path, '07A')
    assert not dev.port.sent


def test_write_stops_when_backup_is_incomplete(dev, monkeypatch):
    parts = dev.read_current()
    incomplete = dev.read_preset(P.CMD_PRESET, 25)[:-1]
    monkeypatch.setattr(dev, 'read_preset', lambda *_: incomplete)
    dev.port.sent.clear()
    with pytest.raises(ValueError, match='three preset parts'):
        dev.write_preset(25, parts)
    assert not dev.port.sent


def test_write_stops_when_backup_flush_fails(dev, monkeypatch):
    def failed_flush(_fd):
        raise OSError('disk error')

    monkeypatch.setattr(D.os, 'fsync', failed_flush)
    with pytest.raises(OSError, match='disk error'):
        dev.write_preset(25, dev.read_current())
    assert all(m.data[4] == P.OP_READ for m in dev.port.sent)


def test_transport_does_not_retry_lost_commit(dev, tmp_path):
    class LostCommit:
        def __init__(self):
            self.writes = []

        def query(self, data, matches, **kwargs):
            if data[4] == P.OP_READ:
                reply = dev.port.memory[data[5]][data[6]]
            else:
                assert kwargs['retries'] == 0
                self.writes.append(data[3])
                if data[3] == P.CMD_COMMIT:
                    raise TimeoutError('no commit reply')
                reply = data[:4] + [P.OP_ACK] + data[5:7] + [0] * 6
                assert not matches(reply[:5] + [26] + reply[6:])
            assert matches(reply)
            return reply

    original = dev.read_preset(P.CMD_PRESET, 25)
    dev.transport = LostCommit()
    with pytest.raises(RuntimeError, match='persistence unknown') as err:
        dev.write_preset(25, original)
    assert dev.transport.writes == [P.CMD_PRESET] * 3 + [P.CMD_COMMIT]
    backup, = (tmp_path / 'backups').glob('*.json')
    assert str(backup) in str(err.value)
    assert json.loads(backup.read_text()) == {'07B': original}


def test_wrong_program_in_edit_buffer_reply_is_rejected(dev):
    class StaleTransport:
        def query(self, data, matches):
            stale = data[:4] + [P.OP_DATA, 25] + dev.port.memory[25][data[6]][6:]
            assert not matches(stale)
            return stale

    dev.transport = StaleTransport()
    with pytest.raises(ValueError, match='Unexpected preset reply'):
        dev.read_part(P.CMD_CURRENT, 24, 0)


def test_continuous_midi_does_not_prevent_reply_processing(dev):
    class BusyPort:
        def iter_pending(self):
            yield mido.Message('sysex', data=[1, 2, 3])
            for _ in range(255):
                yield mido.Message('clock')
            pytest.fail('must check received replies before draining more input')

        def record(self, *_):
            pass

    dev.transport = dev.inport = BusyPort()
    assert dev.wait_for(time.time(), lambda d: d == [1, 2, 3]) == [1, 2, 3]


def test_custom_ir_refuses_unqualified_firmware(dev):
    dev.identity['firmware'] = 'v5.0.2'
    with pytest.raises(RuntimeError, match='GEN2'):
        dev.select_custom_ir(24)
    assert not ccs(dev)


def test_custom_ir_rechecks_program_and_enabled_model(dev, monkeypatch):
    monkeypatch.setattr('nux_mg30_mcp.ir.IRReader.metadata', lambda *_: {'status': 1, 'name': 'IR'})
    assert dev.select_custom_ir(24)['verified']
    dev.port.sent.clear()
    positions = iter([24, 25])
    monkeypatch.setattr(dev, 'refresh_position', lambda: next(positions))
    with pytest.raises(RuntimeError, match='Preset changed'):
        dev.select_custom_ir(24)
    assert not ccs(dev)
    monkeypatch.setattr(dev, 'refresh_position', lambda: 24)
    monkeypatch.setattr(dev, 'cc', lambda *_: None)
    dev.live[9] = 20 | P.BYPASS_FLAG
    with pytest.raises(RuntimeError, match='readback mismatch'):
        dev.select_custom_ir(24)


def test_saving_already_active_ir_skips_reselect_and_preserves_controls(dev, monkeypatch):
    from nux_mg30_mcp.workflows import save_current
    monkeypatch.setattr('nux_mg30_mcp.ir.IRReader.metadata', lambda *_: {'status': 1, 'name': 'IR'})
    dev.scene = 0
    before = P.set_slots(dev.port.memory[24][0], {9: 20, 78: 27, 79: 39, 80: 67})
    dev.port.memory[24][0] = before
    result = save_current(dev, '07A', ir_slot=24)
    assert result['verified'] and result['ir_slot'] == 24
    assert not ccs(dev)
    assert dev.port.memory[24][0] == before


def test_generic_ir_selection_and_patch_check_paired_occupancy_first(dev, monkeypatch):
    monkeypatch.setattr('nux_mg30_mcp.ir.IRReader.metadata', lambda *_: {'status': 0, 'name': ''})
    with pytest.raises(ValueError, match='empty'):
        dev.set_model('cab', 20)
    with pytest.raises(ValueError, match='empty'):
        dev.apply_patch({'blocks': {'amp': {'model': 'Vivo'}, 'ir': {'model': 'Third-party'}}})
    assert not ccs(dev)
    dev.identity['firmware'] = 'v5.0.2'
    with pytest.raises(RuntimeError, match='GEN2'):
        dev.set_model('ir', 'Third-party')
    assert not ccs(dev)


@pytest.mark.parametrize('bad_id', [-1960, '-1960', True, 1960.0, '19.60'])
def test_invalid_model_id_never_normalizes_to_cabinet_name(dev, bad_id):
    with pytest.raises(ValueError):
        dev.set_model('ir', bad_id)
    assert not ccs(dev)


def test_current_export_records_only_a_stable_position_field(dev, tmp_path, monkeypatch):
    parts = dev.read_current()
    dev.transport = object()
    dev.scene = 1
    monkeypatch.setattr(dev, 'read_preset', lambda cmd, prog: parts)
    monkeypatch.setattr(dev, 'refresh_position', lambda: dev.current_program)
    assert dev.export_preset('current')['scene_field'] == 1
    changes = iter([1, 2])

    def refresh():
        dev.scene = next(changes)
        return dev.current_program

    monkeypatch.setattr(dev, 'refresh_position', refresh)
    destination = tmp_path / 'unstable.json'
    with pytest.raises(RuntimeError, match='Position changed'):
        dev.export_preset('current', destination)
    assert not destination.exists()
