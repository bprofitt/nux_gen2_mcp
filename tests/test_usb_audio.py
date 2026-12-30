"""Variable-block simulated PortAudio streams. No audio devices or MIDI ports."""
import json
import sys
from itertools import cycle
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from nux_mg30_mcp import usb_audio as usb

RATE = 48000
DRY = np.random.default_rng(42).uniform(-0.15, 0.15, RATE // 2).astype('float32')
PROCESSED = DRY * 0.7 + np.roll(DRY, 5) * 0.2
PRE, POST, LAG = RATE // 4, RATE // 2, 1037


class Stream:
    def __init__(self, backend, duplex, settings):
        self.backend, self.duplex, self.settings = backend, duplex, settings
        self.channels = settings['channels']
        self.device = settings['device']
        self.samplerate = settings['samplerate']
        self.latency = (0.008, 0.012) if duplex else 0.008
        self.closed = self.aborted = self.started = False
        self.sent = []
        assert self.device == ((7, 7) if duplex else 7)
        assert self.channels == ((4, 3) if duplex else 4)
        assert self.samplerate == RATE and settings['dtype'] == 'float32'
        assert settings['blocksize'] == 0 and settings['dither_off'] is True
        self.__dict__.update(backend.overrides)

    def start(self):
        self.started = True
        if self.backend.stall:
            return
        pos = 0
        for size in cycle((311, 128, 257, 512)):
            if pos > len(self.backend.source):
                pytest.fail('stream exceeded the simulated input')
            inputs = np.ones((size, 4), dtype='float32')
            inputs[:, 2] = self.backend.source[pos:pos+size]
            flags = self.backend.status
            if self.duplex:
                outputs = np.full((size, 3), np.nan, dtype='float32')
                self.sent.append(outputs)
                args = (inputs, outputs, size, None, flags)
            else:
                args = (inputs, size, None, flags)
            try:
                self.settings['callback'](*args)
            except self.backend.CallbackAbort:
                self.aborted = True
                break
            except self.backend.CallbackStop:
                break
            pos += size
            if self.backend.incomplete:
                break
        self.settings['finished_callback']()

    def abort(self):
        self.aborted = True

    def close(self):
        self.closed = True


class Backend:
    class CallbackAbort(Exception):
        pass

    class CallbackStop(Exception):
        pass

    class PortAudioError(Exception):
        pass

    def __init__(self):
        self.info = {'index': 7, 'name': 'NUX MG-30: USB Audio (hw:15,0)', 'hostapi': 3,
                     'max_input_channels': 4, 'max_output_channels': 3}
        self.connection = '001/050'
        self.source = np.pad(PROCESSED, (PRE + LAG, POST + 1024))
        self.overrides = {}
        self.streams = []
        self.settings = []
        self.status = self.incomplete = self.stall = False

    def query_devices(self, device=None):
        if device is None:
            return [self.info, dict(self.info, index=8, name='default'),
                    dict(self.info, index=9, name='MG-30 (hw:14,0)')]
        assert device == 7
        return self.info

    def query_hostapis(self, hostapi):
        return {'name': 'ALSA' if hostapi == 3 else 'JACK'}

    def check_input_settings(self, **kwargs):
        self.settings.append(('input', kwargs))

    def check_output_settings(self, **kwargs):
        self.settings.append(('output', kwargs))

    def InputStream(self, **kwargs):
        self.streams.append(Stream(self, False, kwargs))
        return self.streams[-1]

    def Stream(self, **kwargs):
        self.streams.append(Stream(self, True, kwargs))
        return self.streams[-1]


@pytest.fixture
def backend(monkeypatch, tmp_path):
    sd = Backend()
    monkeypatch.setattr(usb, '_backend', lambda: sd)
    monkeypatch.setattr(usb, '_usb_connection', lambda card: sd.connection if card == 15 else None)
    monkeypatch.setenv('MG30_IR_LIBRARY', str(tmp_path / 'cabinets'))
    return sd


def reamp():
    return usb.ReampAudio(7, 2, 3, routing_confirmed=True)


def test_missing_optional_backend(monkeypatch):
    monkeypatch.setitem(sys.modules, 'sounddevice', None)
    assert usb.list_devices()['available'] is False
    with pytest.raises(RuntimeError, match='PortAudio'):
        reamp()


def test_kernel_product_and_transient_bus_address_are_both_required(monkeypatch):
    records = {'usbid': '1FC9:8260\n', 'usbbus': '002/034\n'}

    def read(path, **kwargs):
        assert str(path.parent) == '/proc/asound/card15'
        if path.name not in records:
            raise FileNotFoundError
        return records[path.name]

    monkeypatch.setattr(usb.Path, 'read_text', read)
    assert usb._usb_connection(15) == '002/034'
    records['usbid'] = '0000:abcd'
    assert usb._usb_connection(15) is None
    records['usbid'] = '1fc9:8260'
    records['usbbus'] = 'malformed'
    assert usb._usb_connection(15) is None
    records.clear()
    assert usb._usb_connection(15) is None


def test_enumeration_is_local_and_never_opens_streams(backend):
    result = usb.list_devices()
    assert result['available'] and result['sample_rate'] == RATE and result['excluded'] == 2
    assert result['devices'] == [{'device': 7, 'name': backend.info['name'],
                                  'input_channels': 4, 'output_channels': 3}]
    assert backend.connection not in json.dumps(result)
    assert not backend.streams and not backend.settings


def test_backend_error_in_enumeration_is_reported(backend):
    def failed():
        raise backend.PortAudioError('backend error')

    backend.query_devices = failed
    result = usb.list_devices()
    assert not result['available'] and not result['devices'] and 'PortAudio' in result['reason']


@pytest.mark.parametrize('bad', [
    {'name': 'NUX MG-30 MKII (hw:15,0)'}, {'name': 'MG-300 (hw:15,0)'},
    {'name': 'NUX MG-30 II (hw:15,0)'},
    {'name': 'MG-30 (plughw:15,0)'}, {'name': 'MG-30 (hw:14,0)'}, {'name': 'default'},
    {'hostapi': 0}, {'index': 8}, {'max_input_channels': 2}, {'max_output_channels': 1},
])
def test_refuse_wrong_endpoint_or_channel(backend, bad):
    backend.info.update(bad)
    with pytest.raises(ValueError):
        reamp()
    assert not backend.streams


@pytest.mark.parametrize('device,send,receive,confirmed', [
    (7, 2, 3, False), (7, 2, 3, 1), (None, 2, 3, True), (True, 2, 3, True), (-1, 2, 3, True),
    (7, 0, 3, True), (7, None, 3, True), (7, 2, None, True), (7, True, 3, True), (7, 2, 3.0, True),
])
def test_no_implicit_device_or_channel(backend, device, send, receive, confirmed):
    with pytest.raises(ValueError):
        usb.ReampAudio(device, send, receive, routing_confirmed=confirmed)
    assert not backend.streams and not backend.settings


def test_capture_only_one_input_in_private_float_wav(backend, tmp_path):
    backend.source = np.pad(DRY, (0, 1024))
    path = tmp_path / 'dry.wav'
    report = usb.capture_di(7, 3, .5, path, dry_confirmed=True)
    assert report['frames'] == len(DRY) and report['input_channel'] == 3
    assert backend.settings == [('input', dict(channels=4, device=7, samplerate=RATE, dtype='float32'))]
    stream, = backend.streams
    assert stream.closed and not stream.duplex and not stream.sent
    assert sf.info(path).subtype == 'FLOAT' and not path.stat().st_mode & 0o077
    audio, rate = sf.read(path, dtype='float32')
    assert rate == RATE
    np.testing.assert_array_equal(audio, DRY)
    with pytest.raises(FileExistsError):
        usb.capture_di(7, 3, .5, path, dry_confirmed=True)
    assert len(backend.streams) == 1


def test_capture_guards_before_input_access(backend, tmp_path):
    path = tmp_path / 'take.wav'
    with pytest.raises(ValueError, match='Confirm'):
        usb.capture_di(7, 3, 1, path)
    for seconds in (.49, 30.001, float('nan'), True, '2'):
        with pytest.raises(ValueError):
            usb.capture_di(7, 3, seconds, path, dry_confirmed=True)
    (tmp_path / 'cabinets').mkdir()
    for output in (tmp_path / 'take.flac', tmp_path / 'cabinets/take.wav'):
        with pytest.raises(ValueError):
            usb.capture_di(7, 3, 1, output, dry_confirmed=True)
    path.symlink_to(tmp_path / 'missing')
    with pytest.raises(FileExistsError):
        usb.capture_di(7, 3, 1, path, dry_confirmed=True)
    assert not backend.streams and not backend.settings


@pytest.mark.parametrize('value', [0., .1, 1., -.99, np.nan, np.inf])
def test_capture_rejects_bad_signal_without_creating_file(backend, tmp_path, value):
    backend.source.fill(value)
    with pytest.raises((ValueError, RuntimeError)):
        usb.capture_di(7, 3, .5, tmp_path / 'bad.wav', dry_confirmed=True)
    assert backend.streams[-1].closed and not list(tmp_path.iterdir())


def test_full_duplex_exact_send_guard_silence_and_delay_alignment(backend):
    original = DRY.copy()
    audio, diag = reamp().process(DRY)
    np.testing.assert_array_equal(original, DRY)
    stream, = backend.streams
    assert stream.closed and not stream.aborted
    assert [s['channels'] for kind, s in backend.settings] == [4, 3]
    sent = np.concatenate(stream.sent)
    assert not sent[:, (0, 2)].any()
    assert not sent[:PRE].any() and not sent[PRE+len(DRY):].any()
    assert len(sent) >= PRE + len(DRY) + POST
    np.testing.assert_array_equal(sent[PRE:PRE+len(DRY), 1], DRY)
    np.testing.assert_array_equal(audio, PROCESSED)
    assert diag['alignment'] == 'waveform' and diag['latency_frames'] == LAG
    assert not diag['possible_dry_return']
    json.dumps(diag, allow_nan=False)


def test_ambiguous_delay_falls_back_to_portaudio_latency(backend):
    tone = np.tile(np.array([.05, -.05], dtype=np.float64), RATE // 4)
    backend.source = np.pad(tone, (PRE + 960, POST + 1024))
    audio, report = reamp().process(tone)
    np.testing.assert_allclose(audio, tone)
    assert report['alignment'] == 'host_estimate' and report['latency_frames'] == 960
    assert report['possible_dry_return']


def test_exact_peak_ceiling_and_repeat_without_overlapping_streams(backend):
    audio = reamp()
    dry = DRY.astype(float) * (10**(-12 / 20) / float(np.abs(DRY).max()))
    with usb._BUSY, pytest.raises(RuntimeError, match='active'):
        audio.process(dry)
    assert not backend.streams
    for _ in range(2):
        returned, _ = audio.process(dry)
        np.testing.assert_array_equal(returned, PROCESSED)
    assert len(backend.streams) == 2 and all(s.closed for s in backend.streams)


@pytest.mark.parametrize('bad', [
    DRY[:-1], np.zeros(30*RATE+1), DRY[:, None], DRY.astype('int16'), DRY.astype(complex),
    DRY * 0, DRY * 1e-4, DRY * 2, DRY * np.nan, np.full(RATE, np.inf),
])
def test_no_playback_for_invalid_or_excessive_di(backend, bad):
    with pytest.raises(ValueError):
        reamp().process(bad)
    assert not backend.streams


@pytest.mark.parametrize('failure', ['flag', 'incomplete', 'clip', 'silence', 'noise', 'active', 'nan'])
def test_bad_stream_or_return_aborts_pass(backend, failure):
    if failure == 'flag':
        backend.status = True
    elif failure == 'incomplete':
        backend.incomplete = True
    elif failure == 'clip':
        backend.source[PRE + 3333] = 1
    elif failure == 'silence':
        backend.source.fill(0)
    elif failure == 'noise':
        backend.source[:] = np.random.default_rng(4).uniform(-.02, .02, len(backend.source))
    else:
        backend.source[42] = .2 if failure == 'active' else np.nan
    with pytest.raises((ValueError, RuntimeError)):
        reamp().process(DRY)
    stream, = backend.streams
    assert stream.closed
    if failure in ('flag', 'active', 'nan'):
        assert stream.aborted and not np.concatenate(stream.sent).any()


@pytest.mark.parametrize('changes', [
    {'samplerate': 44100}, {'channels': (2, 3)}, {'device': (7, 8)},
    {'latency': (float('nan'), 0)}, {'latency': (.1, .4)},
])
def test_opened_route_must_match_before_start(backend, changes):
    backend.overrides = changes
    with pytest.raises(RuntimeError):
        reamp().process(DRY)
    stream, = backend.streams
    assert stream.closed and not stream.started


def test_replug_invalidates_old_selection(backend):
    interface = reamp()
    backend.connection = '001/051'
    with pytest.raises(RuntimeError, match='changed'):
        interface.process(DRY)
    assert not backend.streams


def test_rate_check_failure_does_not_open_stream(backend):
    def unsupported(**settings):
        assert settings['samplerate'] == RATE
        raise backend.PortAudioError('Unsupported rate')

    backend.check_output_settings = unsupported
    with pytest.raises(backend.PortAudioError):
        reamp()
    assert not backend.streams


def test_stalled_stream_has_deadline_aborts_and_releases_lock(backend, monkeypatch):
    class Deadline:
        def wait(self, seconds):
            assert seconds == pytest.approx((PRE + len(DRY) + POST) / RATE + 3)
            return False

        def set(self):
            pytest.fail('stalled stream unexpectedly completed')

    monkeypatch.setattr(usb, 'threading', SimpleNamespace(Event=Deadline))
    backend.stall = True
    with pytest.raises(TimeoutError):
        reamp().process(DRY)
    assert backend.streams[-1].aborted and backend.streams[-1].closed
    assert not usb._BUSY.locked()
