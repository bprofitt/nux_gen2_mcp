"""Offline tone analysis commands. None require a MIDI session."""
from __future__ import annotations


def add_commands(sub):
    def register(name, help_text, run):
        command = sub.add_parser(name, help=help_text, allow_abbrev=False)
        command.set_defaults(offline=run)
        return command

    from .ir_audition import audition_irs, reveal_irs
    from .ir_blend import blend_irs
    from .ir_catalogue import index_irs, rate_ir
    from .ir_recommend import match_tone, recommend_irs
    from .reference import analyze_reference, compare_references

    index = register('ir-index', 'Measure and cache WAV cabinet responses', lambda a: index_irs(a.refresh))
    index.add_argument('--refresh', action='store_true', help='Recompute even unchanged files')

    blend = register('ir-blend', 'Combine two library cabinets into one new WAV in converted/blends',
                     lambda a: blend_irs(a.first, a.second, a.filename, a.second_percent,
                                         a.align, a.invert_second))
    blend.add_argument('first')
    blend.add_argument('second')
    blend.add_argument('filename')
    blend.add_argument('--second-percent', type=float, default=50)
    blend.add_argument('--align', choices=('peak', 'original'), default='peak')
    blend.add_argument('--invert-second', action='store_true')

    rate = register('ir-rate', 'Remember a listening preference for one cabinet',
                    lambda a: rate_ir(a.source, a.stars, a.context, a.audio_id))
    rate.add_argument('source')
    rate.add_argument('stars', type=int, help='1 to 5 stars, 0 to forget')
    rate.add_argument('--context', default='', help='Optional guitar, amp or use case')
    rate.add_argument('--audio-id', help='Require this normalized cabinet fingerprint')

    recommend = register('ir-recommend', 'Rank actual cabinet responses and explain the evidence',
                         lambda a: recommend_irs(a.query, a.limit, a.context, like=a.like, reference=a.reference,
                                                 start=a.start, end=a.end, pre_cab=a.pre_cab,
                                                 take_start=a.take_start, take_end=a.take_end))
    recommend.add_argument('query', nargs='?', default='', help='Example: 4x12 V30 SM57 warm smooth')
    recommend.add_argument('--context', default='')
    recommend.add_argument('--limit', type=int, default=5)
    source = recommend.add_mutually_exclusive_group()
    source.add_argument('--like', help='Existing IR WAV, prepared file or occupied snapshot to match')
    source.add_argument('--reference', help='Local recording, with --start and --end')
    recommend.add_argument('--start')
    recommend.add_argument('--end')
    recommend.add_argument('--pre-cab', help='Your local amp recording with cabinet bypassed')
    recommend.add_argument('--take-start')
    recommend.add_argument('--take-end')

    analyze = register('tone-analyze', 'Measure the timbre of a local audio or video passage',
                       lambda a: analyze_reference(a.source, a.start, a.end))
    compare = register('tone-compare-audio', 'Compare your recorded take to a local reference',
                       lambda a: compare_references(a.source, a.start, a.end, a.take, a.take_start, a.take_end))
    audition = register('ir-audition', 'Render blind, level-matched WAV comparisons from your pre-cab take',
                        lambda a: audition_irs(a.source, a.start, a.end, a.cabinets, a.output))
    match = register('tone-match', 'Choose IRs for a reference window and render a blind test from your take',
                     lambda a: match_tone(a.source, a.start, a.end, a.take, a.take_start, a.take_end,
                                          a.output, a.query, a.context, a.count))
    match.add_argument('--output', required=True, help='New directory outside the library')
    match.add_argument('--query', default='', help='Optional IR terms or listening preferences')
    match.add_argument('--context', default='', help='Guitar or rig used for ratings')
    match.add_argument('--count', type=int, default=3, help='Max choices, 2 to 5')
    for command in (analyze, compare, audition, match):
        command.add_argument('source', help='Local recording only')
        command.add_argument('start', help='Seconds or MM:SS')
        command.add_argument('end', help='Seconds or MM:SS')
    for command in (compare, match):
        command.add_argument('take', help='Your local amp take with the cab bypassed' if command == match else 'Your take')
        command.add_argument('take_start')
        command.add_argument('take_end')
    audition.add_argument('cabinets', nargs='+', help='Two to five WAV files from your IR library')
    audition.add_argument('--output', required=True, help='New directory outside the IR library')
    reveal = register('ir-reveal', 'Reveal the verified mapping of blind labels to cabinets',
                      lambda a: reveal_irs(a.directory))
    reveal.add_argument('directory')
