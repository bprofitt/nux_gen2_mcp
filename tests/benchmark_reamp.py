"""Optional synthetic qualification. Run explicitly with pytest -s tests/benchmark_reamp.py."""
import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfilt
from test_reamp import IO, Board

from nux_mg30_mcp import protocol as P
from nux_mg30_mcp import reamp, studio, usb_audio
from nux_mg30_mcp.device import MG30

CONTROLS = ('bass', 'middle', 'treble')


def _tone(samples, settings):
    # A deliberately simple test plant, independent of the search's trial grid.
    filters = {band: (settings[key] - 50) * .5
               for key, band in zip(CONTROLS, ('body', 'mid', 'air'))}
    return studio._equalize(samples, filters)


def _signal(rng):
    noise = rng.normal(0, .035, 48000)
    filtered = sosfilt(butter(2, [80, 8100], fs=48000, btype='bandpass', output='sos'), noise)
    return filtered * (.65 + .3 * np.sin(np.arange(48000) * .0004))


def _case(root, rng, monkeypatch):
    board = Board()
    dev = MG30()
    dev.transport = dev.port = board
    dev.identity = {'model': 'MG-30', 'firmware': 'v6.0.5'}
    labels = dev.labels_for('amp', 16)
    slots = {key: P.KNOB_SLOTS['amp'][labels.index(key)] for key in CONTROLS}

    def current():
        return {name: P.get_slot(board.parts[0], slot) for name, slot in slots.items()}

    def noisy_return(samples):
        wet = _tone(samples, current()) * rng.uniform(.8, 1.2) + rng.normal(0, 1e-5, len(samples))
        return wet, {'possible_dry_return': False}

    initial = current()
    audio = IO(board)
    audio.process = noisy_return
    monkeypatch.setattr(usb_audio, 'ReampAudio', audio.open)
    source, held_out = _signal(rng), _signal(rng)
    target = dict(zip(CONTROLS, map(int, rng.integers(43, 58, 3))))
    root.mkdir()
    sf.write(root / 'input.wav', source, 48000, subtype='PCM_24')
    sf.write(root / 'reference.wav', _tone(source, target), 48000, subtype='PCM_24')
    fit = dict(reference=root / 'reference.wav', ref_start=0, ref_end=1, preset='32D',
               scene=0, amp=16, controls=list(CONTROLS), rounds=3, step=4, edits_confirmed=True)
    result = reamp.reamp_take(dev, root / 'input.wav', 0, 1, root / 'result', 4, 1, 2,
                              routing_confirmed=True, fit=fit)
    assert board.parts == board.original and result['original_verified'] and not result['saved_to_pedal']
    assert result['repeat_improved']
    guess = result['best']['settings']
    ref = studio.features(_tone(held_out, target))

    def measure(opts):
        return studio.score(ref, studio.features(_tone(held_out, opts)))['distance']

    before, after = measure(initial), measure(guess)
    print(target, guess, before, after)
    assert after < before
    return 1 - after / before, max(abs(guess[k] - target[k]) for k in CONTROLS)


def test_seeded_three_control_fits(tmp_path, monkeypatch):
    def offline(*args, **kwargs):
        raise AssertionError('No hardware access during simulated qualification')

    monkeypatch.setattr(MG30, 'connect', offline)
    monkeypatch.setenv('MG30_IR_LIBRARY', str(tmp_path / 'cabs'))
    rng = np.random.default_rng(108)
    results = [_case(tmp_path / str(i), rng, monkeypatch) for i in range(12)]
    reduction = np.median([fraction for fraction, _ in results])
    worst = max(error for _, error in results)
    print(f'Median held-out distance reduction {reduction:.1%}, largest setting error {worst}')
    assert reduction > .75
