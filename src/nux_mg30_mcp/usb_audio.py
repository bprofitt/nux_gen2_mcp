"""Explicit, finite 48 kHz USB audio streams for the original MG-30 on Linux."""
from __future__ import annotations

import math
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .ir_library import library_root
from .storage import guard_private_output

_RATE = 48000
_PRE = _RATE // 4
_POST = _RATE // 2
_MAX_DELAY = _POST - _RATE // 20
_MAX_PEAK = 10 ** (-12 / 20)
_BUSY = threading.Lock()
_ROUTING = ('The USB identity and channel counts cannot establish a dry input or processed return. '
            'Confirm the physical routing and disable monitoring before opening a stream.')


def _backend():
    try:
        import sounddevice as sd
    except (ImportError, OSError):
        raise RuntimeError('USB audio requires python-sounddevice and the PortAudio runtime') from None
    return sd


def _usb_connection(card):
    """Use the kernel USB product ID and transient bus address, never a serial."""
    root = Path('/proc/asound') / f'card{card}'
    try:
        usb_id = (root / 'usbid').read_text(encoding='ascii').strip().lower()
        address = (root / 'usbbus').read_text(encoding='ascii').strip()
    except (OSError, UnicodeError):
        return None
    if usb_id == '1fc9:8260' and re.fullmatch(r'\d{3}/\d{3}', address):
        return address
    return None


@dataclass(frozen=True)
class _Endpoint:
    device: int
    name: str
    inputs: int
    outputs: int
    connection: str


def _endpoint(sd, info):
    name = info['name']
    if sd.query_hostapis(info['hostapi'])['name'] != 'ALSA':
        return None
    # PortAudio also advertises software aliases and system defaults on ALSA.
    hw = re.search(r'\(hw:(\d+),\d+\)$', name)
    if (not hw or not re.search(r'\bMG[- ]?30\b', name, re.I)
            or re.search(r'\b(?:MK|MG[- ]?30)[- ]?(II|2)\b', name, re.I)):
        return None
    connection = _usb_connection(int(hw[1]))
    if connection is None:
        return None
    return _Endpoint(info['index'], name, info['max_input_channels'], info['max_output_channels'], connection)


def list_devices() -> dict:
    """List qualifying hardware endpoints without starting a stream or guessing a route."""
    result = {'available': False, 'sample_rate': _RATE, 'devices': [], 'excluded': 0, 'caveat': _ROUTING}
    try:
        sd = _backend()
    except RuntimeError as error:
        return {**result, 'reason': str(error)}
    try:
        devices = sd.query_devices()
    except sd.PortAudioError:
        return {**result, 'reason': 'PortAudio could not enumerate the audio devices'}
    for info in devices:
        endpoint = _endpoint(sd, info)
        if endpoint is None or endpoint.inputs < 1:
            result['excluded'] += 1
            continue
        result['devices'].append({'device': endpoint.device, 'name': endpoint.name,
                                  'input_channels': endpoint.inputs, 'output_channels': endpoint.outputs})
    result['available'] = True
    return result


def _route(device, receive, send=None):
    if type(device) is not int or device < 0:
        raise ValueError('Choose an explicit nonnegative audio device index')
    if any(type(n) is not int or n < 1 for n in ([receive] if send is None else [receive, send])):
        raise ValueError('Choose explicit one-based audio channels')
    sd = _backend()
    endpoint = _endpoint(sd, sd.query_devices(device))
    if endpoint is None or endpoint.device != device:
        raise ValueError('Select a direct MG-30 ALSA endpoint with a verified USB identity')
    if receive > endpoint.inputs or (send is not None and send > endpoint.outputs):
        raise ValueError('Requested channel is outside the available hardware channels')
    # Open the native channel layouts. Some USB interfaces cannot open a
    # single-channel subset. All outputs except the selected send stay zero.
    settings = {'device': device, 'samplerate': _RATE, 'dtype': 'float32'}
    sd.check_input_settings(channels=endpoint.inputs, **settings)
    if send is not None:
        sd.check_output_settings(channels=endpoint.outputs, **settings)
    return sd, endpoint


def _levels(samples, label):
    if not np.isfinite(samples).all():
        raise ValueError(f'{label} contains non-finite samples')
    peak = float(np.max(np.abs(samples)))
    if peak >= 0.99:
        raise ValueError(f'{label} is clipped or too close to full scale')
    if float(np.std(samples, dtype=np.float64)) < 10 ** (-70 / 20):
        raise ValueError(f'{label} is silent, constant or too quiet')
    power = float(np.einsum('i,i->', samples, samples, dtype=np.float64)) / len(samples)
    return {'peak_dbfs': round(20 * math.log10(peak), 2), 'rms_dbfs': round(10 * math.log10(power), 2)}


def _record(sd, endpoint, receive, frames, playback=None, send=None):
    """Fill one bounded capture buffer. Only the supplied DI can reach an output."""
    duplex = playback is not None
    captured = np.empty(frames, dtype=np.float32)
    finished = threading.Event()
    cursor = 0
    failure = None

    def transfer(inputs, outputs, size, status):
        nonlocal cursor, failure
        if outputs is not None:
            outputs.fill(0)
        if status:
            failure = 'Audio overflow, underflow or discontinuity. Discard this pass.'
            raise sd.CallbackAbort
        end = min(frames, cursor + size)
        block = inputs[:end-cursor, receive - 1]
        # Stop any further playback as soon as the chosen input overloads.
        if not (-0.99 < block.min() and block.max() < 0.99):
            failure = 'Selected input clipped, approached full scale or contained non-finite data'
            raise sd.CallbackAbort
        captured[cursor:end] = block
        if outputs is not None:
            if cursor < _PRE:
                quiet = block[:_PRE-cursor]
                if quiet.min() < -0.1 or quiet.max() > 0.1:
                    failure = 'Return already active before playback. Check the USB route and monitoring.'
                    raise sd.CallbackAbort
            outputs[:end-cursor, send - 1] = playback[cursor:end]
        cursor = end
        if end == frames:
            raise sd.CallbackStop

    def record(inputs, size, timing, status):
        transfer(inputs, None, size, status)

    def reamp(inputs, outputs, size, timing, status):
        transfer(inputs, outputs, size, status)

    index = endpoint.device
    devices = (index, index) if duplex else index
    channels = (endpoint.inputs, endpoint.outputs) if duplex else endpoint.inputs
    factory = sd.Stream if duplex else sd.InputStream
    if not _BUSY.acquire(blocking=False):
        raise RuntimeError('Another USB audio pass is active')
    try:
        if _endpoint(sd, sd.query_devices(index)) != endpoint:
            raise RuntimeError('Audio endpoint changed. Enumerate and confirm the route again.')
        stream = factory(device=devices, channels=channels, samplerate=_RATE, dtype='float32',
                         blocksize=0, latency='high', dither_off=True, clip_off=False,
                         never_drop_input=False, prime_output_buffers_using_stream_callback=False,
                         callback=reamp if duplex else record,
                         finished_callback=finished.set)
        try:
            if (stream.device != devices or stream.channels != channels or stream.samplerate != _RATE
                    or _endpoint(sd, sd.query_devices(index)) != endpoint):
                raise RuntimeError('Audio endpoint, channel count or sample rate changed before starting')
            latency = stream.latency
            if duplex and (not all(math.isfinite(x) and x >= 0 for x in latency)
                           or sum(latency) * _RATE > _MAX_DELAY):
                raise RuntimeError('Reported stream latency exceeds the capture guard')
            stream.start()
            if not finished.wait(frames / _RATE + 3):
                stream.abort()
                raise TimeoutError('USB audio stream did not finish in time')
            if failure or cursor != frames:
                raise RuntimeError(failure or 'Incomplete USB audio capture')
            if _endpoint(sd, sd.query_devices(index)) != endpoint:
                raise RuntimeError('Audio endpoint changed during the pass')
        finally:
            stream.close()
    finally:
        _BUSY.release()
    return captured, latency


def capture_di(device: int, channel: int, seconds: float, output: str, *, dry_confirmed: bool = False):
    """Record the confirmed dry input only. Reject an unusable capture before creating the WAV."""
    import soundfile as sf
    if dry_confirmed is not True:
        raise ValueError('Confirm the selected channel carries a dry guitar DI before recording')
    if type(seconds) not in (int, float) or not 0.5 <= seconds <= 30:
        raise ValueError('DI duration must be 0.5 to 30 seconds')
    path = Path(output).expanduser().absolute()
    if path.suffix.casefold() != '.wav' or not path.parent.is_dir():
        raise ValueError('Choose a WAV path in an existing directory')
    if path.exists() or path.is_symlink():
        raise FileExistsError('DI output must be a new file')
    guard_private_output(path, separate_capture=True)
    if path.resolve().is_relative_to(library_root().resolve()):
        raise ValueError('Keep recorded takes outside the IR library')
    sd, endpoint = _route(device, channel)
    audio, _ = _record(sd, endpoint, channel, round(seconds * _RATE))
    levels = _levels(audio, 'DI')
    with open(path, 'xb', opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        sf.write(stream, audio, _RATE, format='WAV', subtype='FLOAT')
    return {'output': str(path), 'sample_rate': _RATE, 'frames': len(audio), 'channels': 1,
            'seconds': len(audio) / _RATE, 'input_channel': channel, **levels, 'caveat': _ROUTING}


def _align(samples, captured, latency):
    """Prefer a distinct nearby waveform match, otherwise use PortAudio's latency estimate."""
    from scipy.signal import correlate
    host = round(sum(latency) * _RATE)
    source = samples.astype(float)
    source -= source.mean()
    window = captured[_PRE:_PRE + len(samples) + _MAX_DELAY].astype(float)
    window -= window.mean()
    correlation = np.abs(correlate(window, source, mode='valid', method='fft'))
    best = int(correlation.argmax())
    segment = window[best:best + len(samples)]
    scale = math.sqrt(float(segment @ segment) * float(source @ source))
    strength = min(1.0, float(correlation[best]) / scale) if scale > 0 else 0.0
    # Repeated notes, distortion, modulation and echoes can make a later
    # peak stronger than the initial response. Do not chase those peaks.
    peak = correlation[best]
    correlation[max(0, best - 96):best + 97] = 0
    clear = strength >= 0.30 and correlation.max() < peak * 0.90
    use_match = clear and -1440 <= best - host <= 3840
    lag = best if use_match else host
    start = _PRE + lag
    result = captured[start:start + len(samples)].copy()
    levels = _levels(result, 'Processed return')
    noise = float(np.std(captured[:_PRE], dtype=np.float64))
    if float(np.std(result, dtype=np.float64)) < 3 * noise:
        raise ValueError('Return is too close to the signal before playback. Check the USB route.')
    return result, {
        **levels, 'frames': len(result), 'sample_rate': _RATE,
        'input_latency_ms': round(1000 * latency[0], 3), 'output_latency_ms': round(1000 * latency[1], 3),
        'latency_frames': lag, 'latency_ms': round(1000 * lag / _RATE, 3),
        'alignment': 'waveform' if use_match else 'host_estimate',
        'correlation': round(strength, 4), 'possible_dry_return': strength > 0.999,
        'caveat': 'Alignment is approximate. Processing can change waveform timing. '
                  'A matching waveform does not establish a processed return.',
    }


class ReampAudio:
    """One explicitly selected endpoint, with separate input and output channel numbers."""

    def __init__(self, device: int, send: int, receive: int, *, routing_confirmed: bool = False):
        if routing_confirmed is not True:
            raise ValueError('Confirm reamp routing and disable monitoring before playback')
        if send is None:
            raise ValueError('Choose an explicit one-based send channel')
        self._sd, self._endpoint = _route(device, receive, send)
        self._send, self._receive = send, receive

    def process(self, samples):
        if (not isinstance(samples, np.ndarray) or samples.ndim != 1 or samples.dtype.kind != 'f'
                or not _RATE // 2 <= len(samples) <= _RATE * 30):
            raise ValueError('Supply 0.5 to 30 seconds of mono floating-point DI at 48000 Hz')
        playback = np.zeros(len(samples) + _PRE + _POST, dtype=np.float32)
        dry = playback[_PRE:_PRE + len(samples)]
        with np.errstate(over='ignore', invalid='ignore'):
            dry[:] = samples
        if not np.isfinite(dry).all() or np.max(np.abs(dry)) > _MAX_PEAK:
            raise ValueError('DI playback must be finite and peak-limited to -12 dBFS')
        _levels(dry, 'DI playback')
        audio, latency = _record(self._sd, self._endpoint, self._receive, len(playback), playback, self._send)
        result, diagnostics = _align(dry, audio, latency)
        return result, {**diagnostics, 'send_channel': self._send, 'receive_channel': self._receive}
