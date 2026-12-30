"""Studio workflows use explicit inputs. Audio discovery and local commands never open MIDI."""
from __future__ import annotations

import sys


def add_commands(sub):
    def command(name, message):
        parser = sub.add_parser(name, help=message, allow_abbrev=False)
        parser.set_defaults(studio=True)
        return parser

    def inputs(parser, *names):
        for name in names:
            parser.add_argument(name)

    command('audio-devices', 'List supported USB audio endpoints without starting a stream')
    di = command('record-di', 'Record one dry guitar input to a new WAV')
    inputs(di, 'output')
    di.add_argument('--device', type=int, required=True)
    di.add_argument('--channel', type=int, required=True)
    di.add_argument('--seconds', type=float, required=True)
    di.add_argument('--dry-confirmed', action='store_true')

    for name in ('reamp-run', 'reamp-fit'):
        p = command(name, 'Track one processed return' if name == 'reamp-run'
                    else 'Compare temporary amp changes against a local reference')
        inputs(p, 'di', 'start', 'end', 'output')
        p.add_argument('--device', type=int, required=True, help='PortAudio device from audio-devices')
        p.add_argument('--send', type=int, required=True, help='One-based output channel')
        p.add_argument('--receive', type=int, required=True, help='One-based input channel')
        p.add_argument('--routing-confirmed', action='store_true')
        p.add_argument('--profile', help='Dry guitar calibration profile')
        p.add_argument('--target', help='Optional target calibration profile')
        p.add_argument('--ceiling-dbfs', type=float, default=-18, help='Peak ceiling from -36 to -12')
        if name == 'reamp-fit':
            p.add_argument('--reference', required=True, help='Supplied local audio/video')
            p.add_argument('--ref-start', required=True)
            p.add_argument('--ref-end', required=True)
            p.add_argument('--preset', required=True, help='Expected active preset, never selected')
            p.add_argument('--scene', type=int, required=True)
            p.add_argument('--amp', type=int, required=True, help='Expected numeric AMP model')
            p.add_argument('--controls', nargs='+', help='Control names, default bass middle treble')
            p.add_argument('--rounds', type=int, default=2)
            p.add_argument('--step', type=int, default=5)
            p.add_argument('--edits-confirmed', action='store_true')

    cal = command('guitar-calibrate', 'Create one guitar and pickup profile from local dry audio')
    inputs(cal, 'source', 'start', 'end', 'guitar', 'pickup', 'output')
    cal.add_argument('--noise-start')
    cal.add_argument('--noise-end')
    inputs(command('guitar-inspect', 'Verify and show a guitar profile'), 'profile')
    inputs(command('guitar-compare', 'Estimate level and tone differences between pickups'), 'profile', 'target')
    inputs(command('guitar-match', 'Write a level-adjusted DI WAV using two profiles'),
           'source', 'start', 'end', 'profile', 'target', 'output')

    refine = command('tone-refine', 'Fit a local five-band EQ and render an A/B comparison')
    inputs(refine, 'reference', 'start', 'end', 'take', 'take_start', 'take_end', 'output')
    refine.add_argument('--rounds', type=int, default=3)
    mix = command('dual-amp', 'Blend two recordings of the same DI through different amp sounds')
    inputs(mix, 'first', 'second', 'start', 'end', 'output')
    mix.add_argument('--second-percent', type=float, default=50)
    mix.add_argument('--no-align', action='store_true')
    mix.add_argument('--invert-second', action='store_true')
    inputs(command('ir-preferences', 'Check held-out predictions of your IR preferences'), 'context')
    inputs(command('pedalboard', 'Render a local interactive pedalboard from a current export'), 'source', 'output')
    add = command('history-add', 'Preserve a version of a tone with an optional listening sample')
    inputs(add, 'directory', 'label', 'archive')
    add.add_argument('--note', default='')
    add.add_argument('--sample')
    inputs(command('history-list', 'Verify and list tone versions'), 'directory')
    inputs(command('history-diff', 'Compare two tone versions and their levels'), 'directory', 'before', 'after')
    check = command('setlist-check', 'Check a sequence of versions for conflicts and level jumps')
    inputs(check, 'directory')
    check.add_argument('labels', nargs='+')
    check.add_argument('--jump-db', type=float, default=3.)


def run(a):
    from . import guitar, history, studio
    cmd = a.command
    if cmd == 'audio-devices':
        from .usb_audio import list_devices
        return list_devices()
    if cmd == 'record-di':
        from .usb_audio import capture_di
        return capture_di(a.device, a.channel, a.seconds, a.output, dry_confirmed=a.dry_confirmed)
    if cmd in ('reamp-run', 'reamp-fit'):
        from .device import MG30
        from .reamp import reamp_take
        fit = None
        if cmd == 'reamp-fit':
            fit = {k: getattr(a, k) for k in ('reference', 'ref_start', 'ref_end', 'preset', 'scene',
                                              'amp', 'controls', 'rounds', 'step', 'edits_confirmed')}
        def progress(message):
            print(message, file=sys.stderr, flush=True)

        dev = MG30()
        try:
            return reamp_take(dev, a.di, a.start, a.end, a.output, a.device, a.send, a.receive,
                              profile=a.profile, target=a.target, ceiling_dbfs=a.ceiling_dbfs,
                              fit=fit, port=a.port, routing_confirmed=a.routing_confirmed, progress=progress)
        finally:
            dev.close()
    if cmd == 'guitar-calibrate':
        return guitar.calibrate_guitar(a.source, a.start, a.end, a.guitar, a.pickup, a.output,
                                       noise_start=a.noise_start, noise_end=a.noise_end)
    if cmd == 'guitar-inspect':
        return guitar.inspect_guitar(a.profile)
    if cmd == 'guitar-compare':
        return guitar.compare_guitars(a.profile, a.target)
    if cmd == 'guitar-match':
        return guitar.match_guitar(a.source, a.start, a.end, a.profile, a.target, a.output)
    if cmd == 'tone-refine':
        return studio.refine_tone(a.reference, a.start, a.end, a.take, a.take_start, a.take_end, a.output, a.rounds)
    if cmd == 'dual-amp':
        return studio.blend_amps(a.first, a.second, a.start, a.end, a.output,
                                 a.second_percent, not a.no_align, a.invert_second)
    if cmd == 'ir-preferences':
        from .ir_recommend import evaluate_preferences
        return evaluate_preferences(a.context)
    if cmd == 'pedalboard':
        from .pedalboard import render_pedalboard
        return render_pedalboard(a.source, a.output)
    if cmd == 'history-add':
        return history.history_add(a.directory, a.label, a.archive, a.note, a.sample)
    if cmd == 'history-list':
        return history.history_list(a.directory)
    if cmd == 'history-diff':
        return history.history_diff(a.directory, a.before, a.after)
    if cmd == 'setlist-check':
        return history.check_setlist(a.directory, a.labels, a.jump_db)
    raise ValueError(f'Unsupported studio command {cmd}')
