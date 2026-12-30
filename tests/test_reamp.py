"""Physical transport simulation with explicit reads and temporary AMP CCs only."""
import copy
import json
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from nux_mg30_mcp import guitar, performance, reamp, studio, usb_audio
from nux_mg30_mcp import protocol as P
from nux_mg30_mcp.device import MG30

FIX = Path(__file__).parent / 'fixtures' / 'gen2'


class Board:
    def __init__(self):
        self.parts = []
        self.scene = 0
        self.writes = []
        self.on_send = None
        for n in range(3):
            part = json.loads((FIX / f'current{n}.json').read_text())
            part[5] = 127
            self.parts.append(part)
        self.original = copy.deepcopy(self.parts)

    def send(self, msg):
        assert msg.type == 'control_change' and msg.channel == 0
        assert msg.control in {24, 26, 27, 28, 29}
        self.writes.append((msg.control, msg.value))
        self.parts[self.scene] = P.set_slots(self.parts[self.scene], {msg.control+4: msg.value})
        if self.on_send:
            self.on_send()

    def query(self, data, predicate):
        if data == P.HEADER + [0x15, P.OP_READ]:
            response = P.HEADER + [0x15, P.OP_DATA, 127, 0, 0, self.scene, 0, 0, 0, 0]
        else:
            assert data == P.read_request(P.CMD_CURRENT, 127, data[6])
            response = list(self.parts[data[6]])
        assert predicate(response)
        return response


class IO:
    def __init__(self, board):
        self.board = board
        self.takes = []
        self.opened = 0
        self.fault = None

    def open(self, *args, **kwargs):
        assert args == (4, 1, 2) and kwargs == {'routing_confirmed': True}
        self.opened += 1
        return self

    def process(self, samples):
        self.takes.append(samples)
        if self.fault:
            self.fault(len(self.takes))
        bass = P.get_slot(self.board.parts[0], 30)
        tone = studio._equalize(samples, {'body': (bass-50)/2})
        return tone, {'possible_dry_return': False}


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(MG30, 'connect', lambda *args: pytest.fail('Unexpected MIDI connection'))
    board = Board()
    dev = MG30()
    dev.transport = dev.port = board
    dev.identity = {'model': 'MG-30', 'firmware': 'v6.0.5'}
    io = IO(board)
    monkeypatch.setattr(usb_audio, 'ReampAudio', io.open)
    monkeypatch.setenv('MG30_IR_LIBRARY', str(tmp_path / 'cabs'))
    samples = np.random.default_rng(815).normal(0, .027, 48000)
    source = tmp_path / 'input.wav'
    ref = tmp_path / 'goal.wav'
    sf.write(source, samples, 48000, subtype='PCM_24')
    sf.write(ref, studio._equalize(samples, {'body': 4}), 48000, subtype='PCM_24')
    args = dict(dev=dev, di=source, start=0, end=1, output=tmp_path / 'job',
                device=4, send=1, receive=2, routing_confirmed=True)
    fit = dict(reference=ref, ref_start=0, ref_end=1, preset='32D', scene=0, amp=16,
               controls=['bass'], rounds=2, step=6, edits_confirmed=True)
    return args, fit, board, io


def test_single_usb_pass_respects_original_and_calibrates(rig, tmp_path):
    args, _, board, io = rig
    for name, gain in [('a', 1), ('b', 2)]:
        path = tmp_path / f'{name}.wav'
        sf.write(path, sf.read(args['di'])[0]*gain, 48000)
        guitar.calibrate_guitar(path, 0, 1, 'Instrument', name, tmp_path / f'{name}.json')
    result = reamp.reamp_take(**args, profile=tmp_path / 'a.json', target=tmp_path / 'b.json')
    assert result['original_verified'] and not result['saved_to_pedal']
    assert result['input']['requested_gain_db'] == pytest.approx(6.02, abs=.05)
    assert result['input']['peak_limited'] and result['input']['context']
    assert max(abs(io.takes[0])) <= 10**(-18/20) + 1e-6
    assert len(io.takes) == 1 and not board.writes
    assert sf.info(args['output'] / 'return.wav').frames == 48000
    assert not any(p.stat().st_mode & 0o077 for p in args['output'].iterdir())
    assert (args['output'] / 'listen.html').exists()
    with pytest.raises(FileExistsError):
        reamp.reamp_take(**args)
    assert io.opened == 1


def test_real_search_moves_towards_target_and_restores_every_byte(rig):
    args, fit, board, io = rig
    result = reamp.reamp_take(**args, fit=fit)
    assert result['repeat_improved']
    assert result['best']['settings']['bass'] == 59
    assert result['best']['distance'] < .25*result['baseline']['distance']
    assert result['trial_count'] == len(io.takes) == 6
    assert result['original_verified'] and board.parts == board.original
    assert board.writes[-1] == (26, 50)
    assert all(np.array_equal(t, io.takes[0]) for t in io.takes)
    assert len(board.writes) == result['verified_edits']
    data = performance.preview_performance(args['dev'], result['profile'])
    assert data['profiles']['candidate'] == {'amp.bass': 59}
    assert data['profiles']['original'] == {'amp.bass': 50}
    assert result['best']['settings'] == result['repeat']['settings']
    assert 'trials' in json.loads((args['output'] / 'session.json').read_text())
    assert (args['output'] / 'listen.html').exists()
    assert all(38 <= v <= 62 for _, v in board.writes)


def test_no_improvement_does_not_export_candidate(rig):
    args, fit, board, io = rig
    result = reamp.reamp_take(**args, fit={**fit, 'reference': args['di']})
    assert result['improvement'] == 0 and not result['repeat_improved']
    assert not (args['output'] / 'profiles.json').exists()
    assert board.parts == board.original


@pytest.mark.parametrize('bad', [
    {'edits_confirmed': False}, {'rounds': 5}, {'step': 0}, {'step': True},
    {'controls': ['level']}, {'controls': ['master']}, {'controls': ['bass', 'bass']},
    {'controls': []}, {'controls': ['1']}, {'amp': 17}, {'preset': '32C'}, {'scene': 1},
])
def test_bad_request_no_playback_or_edit(rig, bad):
    args, fit, board, io = rig
    with pytest.raises(ValueError):
        reamp.reamp_take(**args, fit={**fit, **bad})
    assert not board.writes and not io.takes and not args['output'].exists()


@pytest.mark.parametrize('bad', [
    {'routing_confirmed': False}, {'ceiling_dbfs': -5}, {'ceiling_dbfs': float('nan')},
    {'target': 'only.json'}, {'di': 'https://youtu.be/example'}, {'end': .4},
])
def test_offline_preflight(rig, bad):
    args, _, board, io = rig
    with pytest.raises(ValueError):
        reamp.reamp_take(**{**args, **bad})
    assert not io.opened and not board.writes


@pytest.mark.parametrize('failure', [TimeoutError, KeyboardInterrupt, ValueError])
def test_failed_capture_recovers_if_safe(rig, failure):
    args, fit, board, io = rig

    def fail(n):
        if n == 2:
            raise failure('test interruption')

    io.fault = fail
    with pytest.raises(failure):
        reamp.reamp_take(**args, fit=fit)
    assert board.parts == board.original and board.writes == [(26, 44), (26, 50)]
    assert (args['output'] / 'stopped.json').exists()
    assert not (args['output'] / 'session.json').exists()


@pytest.mark.parametrize('drift', ['edit', 'scene', 'session', 'other_part'])
def test_external_changes_block_recovery(rig, drift):
    args, fit, board, io = rig

    def move(n):
        if n == 2:
            if drift == 'scene':
                board.scene = 1
            elif drift == 'session':
                args['dev'].transport = None
            else:
                index = 0 if drift == 'edit' else 1
                board.parts[index] = P.set_slots(board.parts[index], {31: 70})

    io.fault = move
    with pytest.raises(RuntimeError, match='unverified'):
        reamp.reamp_take(**args, fit=fit)
    assert board.writes == [(26, 44)]
    assert (args['output'] / 'original.json').exists()


def test_timeout_after_send_recovers_known_state(rig):
    args, fit, board, io = rig

    def disconnect():
        board.on_send = None
        raise TimeoutError('edit readback')

    board.on_send = disconnect
    with pytest.raises(TimeoutError):
        reamp.reamp_take(**args, fit=fit)
    assert board.parts == board.original and board.writes == [(26, 44), (26, 50)]


def test_dry_loopback_blocks_search_before_first_edit(rig, monkeypatch):
    args, fit, board, io = rig
    monkeypatch.setattr(io, 'process', lambda samples: (samples, {'possible_dry_return': True}))
    with pytest.raises(RuntimeError, match='loopback'):
        reamp.reamp_take(**args, fit=fit)
    assert not board.writes


def test_audio_budget_and_channel_guards():
    with pytest.raises(ValueError, match='180'):
        reamp._options('32D', 0, 16, None, 2, 6, 48000*15, True)


def test_cli_and_mcp_fit_success_with_same_rig(rig, tmp_path, monkeypatch, capsys):
    from nux_mg30_mcp import cli, server

    args, fit, board, io = rig
    monkeypatch.setattr(server, 'dev', args['dev'])
    run = {**args, **fit}
    del run['dev']
    result = json.loads(server.fit_reamp(**run))
    assert result['repeat_improved'] and board.parts == board.original
    single = {**args, 'output': tmp_path / 'single'}
    del single['dev']
    assert json.loads(server.reamp_take(**single))['original_verified']
    from nux_mg30_mcp import device
    monkeypatch.setattr(device, 'MG30', lambda: args['dev'])
    assert cli.main(['reamp-fit', str(args['di']), '0', '1', str(tmp_path / 'cli'),
                     '--device', '4', '--send', '1', '--receive', '2', '--routing-confirmed',
                     '--reference', str(fit['reference']), '--ref-start', '0', '--ref-end', '1',
                     '--preset', '32D', '--scene', '0', '--amp', '16', '--controls', 'bass',
                     '--step', '6', '--edits-confirmed']) == 0
    output = capsys.readouterr()
    assert json.loads(output.out)['best']['settings'] == result['best']['settings']
    assert 'Pass 1' in output.err and 'Measured distance' in output.err
    assert io.opened == 3 and board.parts == board.original


def test_reamp_negative_twelve_ceiling_respects_float32(rig):
    args, _, board, io = rig
    sf.write(args['di'], np.random.default_rng(42).normal(0, .13, 48000), 48000)
    reamp.reamp_take(**args, ceiling_dbfs=-12)
    assert float(np.max(np.abs(io.takes[0]))) <= 10**(-12/20)


def test_failed_repeat_does_not_publish_profile(rig, monkeypatch):
    args, fit, board, io = rig
    original = io.process

    def unstable(samples):
        wet, info = original(samples)
        return (samples if len(io.takes) == 6 else wet), info

    monkeypatch.setattr(io, 'process', unstable)
    result = reamp.reamp_take(**args, fit=fit)
    assert result['improvement'] > 0 and not result['repeat_improved']
    assert not (args['output'] / 'profiles.json').exists()
    assert board.parts == board.original
