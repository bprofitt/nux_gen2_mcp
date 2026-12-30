"""Bounded USB reamping. Only the explicit fit operation can change temporary amp controls."""
from __future__ import annotations

import math
from pathlib import Path

from . import performance, studio
from . import protocol as P
from .device import BufferPositionChanged
from .ir_library import library_root
from .reference import analyze_reference
from .storage import write_json

_ALLOWED = ('bass', 'middle', 'treble', 'presence', 'gain')
_DEFAULT = ('bass', 'middle', 'treble')


def _prepare(di, start, end, profile, target, ceiling_dbfs):
    import numpy as np
    if type(ceiling_dbfs) not in (int, float) or not -36 <= ceiling_dbfs <= -12:
        raise ValueError('Choose a DI peak ceiling from -36 to -12 dBFS')
    if Path(di).expanduser().suffix.lower() not in ('.wav', '.flac'):
        raise ValueError('Use a local dry guitar WAV or FLAC')
    if Path(di).expanduser().resolve().is_relative_to(library_root().resolve()):
        raise ValueError('Keep recorded guitar takes outside the IR library')
    if target is not None and profile is None:
        raise ValueError('Supply the source guitar profile with a target profile')
    gain_db, context = 0., ''
    if profile is not None:
        from .guitar import compare_guitars, inspect_guitar
        context = inspect_guitar(profile)['context']
        if target is not None:
            gain_db = compare_guitars(profile, target)['gain_db']
    dry = studio.take48(di, start, end)
    peak = float(np.max(np.abs(dry)))
    applied = min(gain_db, ceiling_dbfs - 20*math.log10(peak))
    # Round the ceiling down so a float32 USB buffer never exceeds it.
    limit = np.nextafter(np.float32(10**(ceiling_dbfs/20)), np.float32(0))
    limited = np.clip(dry * (10**(applied/20)), -limit, limit).astype('float32')
    return limited, {'context': context, 'requested_gain_db': gain_db, 'gain_db': round(applied, 4),
                     'ceiling_dbfs': ceiling_dbfs, 'peak_limited': applied < gain_db,
                     'duration_seconds': len(limited) / studio.RATE}


def _options(preset, scene, amp, controls, rounds, step, count, confirmed):
    if confirmed is not True:
        raise ValueError('Confirm temporary knob edits before an automatic fit')
    program = P.preset_program(preset)
    if type(scene) is not int or scene not in range(3) or type(amp) is not int or amp not in range(64):
        raise ValueError('Specify the current scene field and numeric AMP model')
    if controls is None:
        controls = list(_DEFAULT)
    if (not isinstance(controls, list) or not 1 <= len(controls) <= len(_ALLOWED)
            or any(key not in _ALLOWED for key in controls) or len(set(controls)) != len(controls)):
        raise ValueError('Choose distinct controls from ' + ', '.join(_ALLOWED))
    if type(step) is not int or step not in range(1, 9) or type(rounds) is not int or rounds not in range(1, 4):
        raise ValueError('Choose a step of 1..8 and 1..3 rounds')
    if (2 + 2*len(controls)*rounds)*count > 180*studio.RATE:
        raise ValueError('Use a shorter take or fewer controls. Maximum total playback is 180 seconds.')
    return program, tuple(controls)


class _Rig:
    """Check all parts around every pass and retain only known changes for recovery."""

    def __init__(self, dev, directory, request):
        self.dev = dev
        dev.ensure_gen2()
        self.transport = dev.transport
        if self.transport is None:
            raise RuntimeError('A verified GEN2 session is required')
        self.original = self.expected = dev.read_current()
        self.program = self.original[0][5]
        self.scene = dev.scene
        self.pending = self.blocker = self.session = None
        self.slots = {}
        self.initial = {}
        self.amp, enabled = P.get_block_switch(self.original[self.scene], 'amp')
        if request is not None:
            program, scene, amp, controls = request
            if (program, scene, amp, True) != (self.program, self.scene, self.amp, enabled):
                raise ValueError('The active program, scene field or enabled AMP model differs from the request')
            labels = dev.labels_for('amp', amp)
            for name in controls:
                if labels.count(name) != 1:
                    raise ValueError(f'No unique mapped {name} control on this model')
                slot = P.KNOB_SLOTS['amp'][labels.index(name)]
                self.slots[name] = slot
                self.initial[name] = P.get_slot(self.expected[scene], slot)
            plan = performance._compile(dev, self.profiles(self.initial))
            self.session = performance._Session(dev, plan)
            self.controls = {c.knob: c for c in plan.profiles['original']}
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
        write_json(directory / 'original.json', {'identity': dev.identity, 'scene_field': self.scene,
                                                 'parts': self.original})

    def profiles(self, best):
        return {'preset': P.preset_name(self.program), 'scene': self.scene, 'models': {'amp': self.amp},
                'profiles': {name: {'amp': {'knobs': values}}
                             for name, values in [('original', self.initial), ('candidate', best)]}}

    def check(self):
        if self.blocker or (self.session and self.session.blocker):
            raise RuntimeError('Earlier state change prevents further edits. Inspect the buffer.')
        if self.dev.transport is not self.transport:
            self.blocker = True
            raise RuntimeError('The pedal connection changed')
        try:
            actual = self.dev.read_current()
        except Exception as exc:
            if ((self.dev.current_program, self.dev.scene) != (self.program, self.scene)
                    or isinstance(exc, BufferPositionChanged)):
                self.blocker = True
            raise
        if (self.dev.scene != self.scene or self.dev.transport is not self.transport
                or (actual != self.expected and actual != self.pending)):
            self.blocker = True
            raise RuntimeError('Unexpected buffer or position change. Further edits are blocked.')
        self.expected, self.pending = actual, None

    def move(self, settings):
        self.check()
        for name, desired in settings.items():
            current = P.get_slot(self.expected[self.scene], self.slots[name])
            if desired == current:
                continue
            control = self.controls[name]
            updated = list(self.expected)
            updated[self.scene] = P.set_slots(updated[self.scene], {self.slots[name]: desired})
            self.pending = updated
            self.session.apply({control: desired}, restore={control: {current}})
            self.check()
            if self.expected != updated:
                raise RuntimeError('Temporary edit did not match all three expected parts')

    def recover(self):
        self.move(self.initial)
        if self.expected != self.original:
            raise RuntimeError('The original edit buffer could not be verified')


def _pass(audio, dry, rig, directory, name):
    import numpy as np
    rig.check()
    samples, info = audio.process(dry.copy())
    rig.check()
    if (samples.shape != dry.shape or not np.isfinite(samples).all()
            or np.max(np.abs(samples)) >= .999):
        raise ValueError('Invalid, short or clipped reamp return')
    measures = studio.features(samples)
    checksum = studio.write_take(directory / name, samples)
    return samples, {'file': name, 'sha256': checksum, 'measurements': measures, 'diagnostics': info}


def _fit(rig, audio, dry, directory, ref, rounds, step, progress):
    import soundfile as sf
    limits = {name: (max(0, v-12), min(100, v+12)) for name, v in rig.initial.items()}

    def evaluate(settings, index):
        if progress:
            progress(f'Pass {index+1} · ' + ', '.join(f'{name} {value}' for name, value in settings.items()))
        rig.move(settings)
        _, row = _pass(audio, dry, rig, directory, f'trial-{index:02}.wav')
        row.update(studio.score(ref, row['measurements']))
        write_json(directory / f'trial-{index:02}.json', {**row, 'settings': settings})
        if progress:
            progress(f'Measured distance {row["distance"]:.3f}')
        if row['diagnostics'].get('possible_dry_return'):
            raise RuntimeError('Possible dry loopback. Check routing before continuing the fit.')
        return row

    rows, best = studio.search(rig.initial, limits, step, rounds, evaluate)
    repeat = evaluate(best['settings'], len(rows))
    confirmed = (best != rows[0] and repeat['distance'] < rows[0]['distance'] - .01)
    return {'baseline': rows[0], 'best': best, 'repeat': {**repeat, 'settings': best['settings']},
            'repeat_improved': confirmed, 'trial_count': len(rows)+1, 'trials': rows,
            'improvement': round(rows[0]['distance'] - best['distance'], 5),
            'renders': studio.comparison(directory, sf.read(directory / rows[0]['file'])[0],
                                         sf.read(directory / best['file'])[0]),
            'notes': ['The best measured setting is a listening candidate only.',
                      'Review the repeat, possible mix contamination and USB routing before applying a profile.']}


def _execute(dev, audio, dry, prep, directory, request, ref, rounds, step, progress):
    with dev.lock:
        rig = _Rig(dev, directory, request)
        report = {'mode': 'usb_fit' if request else 'usb_reamp', 'input': prep,
                  'preset': P.preset_name(rig.program), 'scene': rig.scene, 'amp': rig.amp}
        try:
            try:
                if request is None:
                    _, row = _pass(audio, dry, rig, directory, 'return.wav')
                    report.update(capture=row, renders={'return.wav': row['sha256']})
                else:
                    report.update(_fit(rig, audio, dry, directory, ref, rounds, step, progress), reference=ref)
            except BaseException as exc:
                write_json(directory / 'stopped.json', {'reason': type(exc).__name__, 'saved_to_pedal': False})
                raise
        finally:
            try:
                rig.recover()
            except Exception as exc:
                raise RuntimeError(f'Original state unverified. Inspect the pedal and {directory / "original.json"}. '
                                   'Do not retry or save.') from exc
        report.update(original_verified=True, verified_edits=rig.session.writes if rig.session else 0)
        if request and report['repeat_improved']:
            write_json(directory / 'profiles.json', rig.profiles(report['best']['settings']))
            report['profile'] = str(directory / 'profiles.json')
        return studio.save_session(directory, report)


def reamp_take(dev, di, start, end, output, device, send, receive, *, routing_confirmed=False,
               profile=None, target=None, ceiling_dbfs=-18, fit=None, port=None, progress=None):
    """Run one finite USB pass or a confirmed bounded search. No persistent pedal writes."""
    from .usb_audio import ReampAudio

    if routing_confirmed is not True:
        raise ValueError('Confirm REAMP routing and disable monitoring before playback')
    directory = studio.destination(output)
    dry, prep = _prepare(di, start, end, profile, target, ceiling_dbfs)
    request = ref = None
    rounds = step = 0
    if fit is not None:
        rounds, step = fit['rounds'], fit['step']
        program, controls = _options(fit['preset'], fit['scene'], fit['amp'], fit['controls'],
                                     rounds, step, len(dry), fit['edits_confirmed'])
        request = program, fit['scene'], fit['amp'], controls
        ref = analyze_reference(fit['reference'], fit['ref_start'], fit['ref_end'])
        studio.score(ref, ref)
    audio = ReampAudio(device, send, receive, routing_confirmed=True)
    with dev.lock:
        if port and dev.transport is None:
            dev.connect(port)
        return _execute(dev, audio, dry, prep, directory, request, ref, rounds, step, progress)
