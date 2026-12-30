"""Native controller entry point; diagnostic probes never implicitly connect/sync."""
import argparse
import json
import os
import sys
from pathlib import Path

from . import (
    __version__,
    ir_library,
    nam_readback,
    patches,
    preset_diff,
    studio_cli,
    tone_archive,
    tone_cli,
    workflows,
)
from . import protocol as P
from .device import MG30
from .transport import MidiTransport


def build_parser():
    parser = argparse.ArgumentParser(prog='mg30')
    parser.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
    parser.add_argument('--port')
    parser.add_argument('--capture', help='Private directory for JSONL TX/RX and binary SysEx')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('doctor', help='Show the active installation, write policy and IR library offline')
    tone_cli.add_commands(sub)
    studio_cli.add_commands(sub)
    editor = sub.add_parser('editor', help='Open the terminal editor for the active preset', allow_abbrev=False)
    editor.add_argument('--edit', action='store_true', help='Allow verified temporary edits')
    check = sub.add_parser('qualify-stock', help='Capture a private read-only qualification on v6.0.5',
                           allow_abbrev=False)
    check.add_argument('preset', help='One stored target for read-only comparison')
    check.add_argument('output', help='New private directory outside the source tree')
    check.add_argument('--audit', action='store_true', help='Check a fresh --capture against expected read counts')
    check.add_argument('--nam-slot', type=int)
    check.add_argument('--nam-source')
    check.add_argument('--submodel', type=int, default=0)
    check.add_argument('--collection-slot', type=int)
    check.add_argument('--collection-source')
    bank = sub.add_parser('bank-backup', help='Archive a range of stored presets and paired IRs',
                          allow_abbrev=False)
    bank.add_argument('output', help='New directory, or the same directory with --resume')
    bank.add_argument('--first', type=int, default=0)
    bank.add_argument('--last', type=int, default=127)
    bank.add_argument('--resume', action='store_true')
    bank_info = sub.add_parser('bank-inspect', help='Check a bank archive and list its contents offline')
    bank_info.add_argument('directory')
    generate = sub.add_parser('performance-build', help='Build guarded A/B profiles from edit-buffer exports')
    generate.add_argument('export')
    generate.add_argument('output')
    generate.add_argument('--alternate', help='Second export of the same preset and scene after edits')
    generate.add_argument('--scene', type=int, help='Scene field for older untagged exports')
    for command, desc in (('performance-preview', 'Check host profiles and MIDI mappings offline'),
                          ('performance-apply', 'Apply one temporary profile to the active preset'),
                          ('performance-live', 'Use a separate MIDI controller for host performance mappings')):
        profile = sub.add_parser(command, help=desc, allow_abbrev=False)
        profile.add_argument('file')
        if command == 'performance-apply':
            profile.add_argument('profile')
        elif command == 'performance-live':
            profile.add_argument('--controller', required=True, help='Exact external MIDI input name')
            profile.add_argument('--seconds', type=int, default=60)
    sub.add_parser('ports', help='List MIDI inputs and outputs')
    models = sub.add_parser('models', help='Browse the local model and control map offline')
    models.add_argument('block', nargs='?', default='')
    models.add_argument('--query', default='')
    panels = sub.add_parser('gen2-catalogue', help='Browse QuickTone control evidence offline')
    panels.add_argument('block', nargs='?', default='')
    panels.add_argument('--query', default='')
    panels.add_argument('--details', action='store_true')
    capture = sub.add_parser('analyze-capture', help='Summarize private traffic.jsonl offline')
    capture.add_argument('source')
    capture.add_argument('--output', help='New JSON file for the redacted summary')
    inspect_patch = sub.add_parser('quicktone-inspect', help='Inspect a .mg30patch file offline')
    inspect_patch.add_argument('source')
    inspect_patch.add_argument('--preset', help='Decode one program in detail')
    diff = sub.add_parser('preset-diff', help='Compare two preset exports, archives or banks offline')
    diff.add_argument('before')
    diff.add_argument('after')
    diff.add_argument('--before-preset')
    diff.add_argument('--after-preset')
    observe = sub.add_parser('observe-scene', help='Observe one manual change without sending a scene command')
    observe.add_argument('--seconds', default=10, type=int, help='Observation window, 1..45')
    tone = sub.add_parser('tone-backup', help='Back up a stored preset with its paired cabinet')
    tone.add_argument('preset')
    tone.add_argument('output', nargs='?')
    for command, desc in (('tone-inspect', 'Check a tone archive offline'),
                          ('tone-compare', 'Compare both components and plan recovery'),
                          ('tone-restore', 'Restore one component to an explicit destination')):
        action = sub.add_parser(command, help=desc)
        action.add_argument('archive')
        if command == 'tone-compare':
            action.add_argument('--target')
        elif command == 'tone-restore':
            action.allow_abbrev = False
            action.add_argument('target')
            action.add_argument('component', choices=('preset', 'ir'))
            action.add_argument('--replace', action='store_true', help='Allow occupied IR replacement')
    preview = sub.add_parser('patch-preview', help='Check a tone recipe offline and report disabled selectors')
    preview.add_argument('file')
    preview.add_argument('--output', help='Write a new proposal omitting disabled selectors for review')
    discover = sub.add_parser('ir-discover', help='Search the configured WAV library offline')
    discover.add_argument('query', nargs='?', default='')
    discover.add_argument('--limit', type=int)
    response = sub.add_parser('ir-response', help='Analyze a WAV, prepared IR or occupied backup offline')
    response.add_argument('source')
    response.add_argument('--preset', help='Program inside a QuickTone .mg30patch bank')
    response.add_argument('--output', help='New SVG file')
    response.add_argument('--points', type=int, default=120)
    match = sub.add_parser('ir-match', help='Compare native audio and graph without changing any slots')
    match.add_argument('prepared')
    match.add_argument('--first', type=int, default=0)
    match.add_argument('--last', type=int, default=127)
    match.add_argument('--preset', help='Check only the IR paired with this preset, e.g. 32C')
    ir_verify = sub.add_parser('ir-verify', help='Read back a slot and compare with prepared IR or backup')
    ir_verify.add_argument('slot', type=int)
    ir_verify.add_argument('source')
    ir_restore = sub.add_parser('ir-restore', help='Restore one occupied-slot backup and verify')
    ir_restore.add_argument('slot', type=int)
    ir_restore.add_argument('source')
    for command in ('verify', 'restore'):
        action = sub.add_parser(command, help=f'{command.title()} one stored preset from a slot-keyed backup')
        action.add_argument('file')
        action.add_argument('source', help='Preset label in backup')
        action.add_argument('--target', help='Destination label, defaults to source')
    sub.add_parser('nam-list', help='List the ten NAM slots without loading models')
    nam_backup = sub.add_parser('nam-backup', help='Experimental read of one complete NAM slot')
    nam_backup.add_argument('slot', type=int)
    nam_backup.add_argument('output', nargs='?')
    nam_check = sub.add_parser('nam-inspect', help='Inspect or compare a NAM backup offline')
    nam_check.add_argument('archive')
    nam_check.add_argument('--source', help='A2-Lite NAM, NAMB or a second backup')
    nam_verify = sub.add_parser('nam-verify', help='Compare one complete NAM slot to a file without writing')
    nam_verify.add_argument('slot', type=int)
    nam_verify.add_argument('source')
    for action in (nam_check, nam_verify):
        action.add_argument('--submodel', type=int, default=0)
    nam_convert = sub.add_parser('nam-convert', help='Convert a supported A2-Lite model offline')
    nam_convert.add_argument('source')
    nam_convert.add_argument('output')
    nam_convert.add_argument('--submodel', type=int, default=0)
    inspect = sub.add_parser('inspect-asset', help='Inspect a WAV, NAM or NAMB file offline')
    inspect.add_argument('file')
    collection = sub.add_parser('collection-read', help='Experimental read of COLLECTION audio only')
    collection.add_argument('slot', type=int, help='0..63, separate from paired IR slots')
    collection.add_argument('--source', help='Compare audio with a prepared IR or occupied raw IR backup')
    collection.add_argument('--output', help='New audio snapshot JSON, without graph or directory data')
    ir = sub.add_parser('ir-info', help='Read one IR slot name and status')
    ir.add_argument('slot', type=int)
    ir_select = sub.add_parser('ir-select', help='Enable the current preset’s occupied custom IR')
    ir_select.add_argument('slot', type=int)
    ir_backup = sub.add_parser('ir-backup', help='Save a complete raw IR backup to a new file')
    ir_backup.add_argument('slot', type=int)
    ir_backup.add_argument('output')
    ir_test = sub.add_parser('ir-qualify-delta', help='Write a test impulse to one authorized slot')
    ir_test.add_argument('slot', type=int)
    ir_test.add_argument('backup')
    ir_list = sub.add_parser('ir-list', help='Read IR metadata over an inclusive slot range')
    ir_list.add_argument('--first', type=int, default=0)
    ir_list.add_argument('--last', type=int, default=127)
    convert = sub.add_parser('ir-prepare', help='Convert a WAV to a native IR file offline')
    convert.add_argument('source')
    convert.add_argument('output', nargs='?', help='New JSON file, defaults to the library converted folder')
    convert.add_argument('--normalization', choices=['spectral', 'peak', 'none'], default='spectral')
    convert.add_argument('--graph', choices=['neutral', 'response'], default='neutral',
                         help='Neutral display or approximate native frequency response')
    upload = sub.add_parser('ir-upload', help='Upload a prepared IR with backup and readback')
    upload.add_argument('slot', type=int)
    upload.add_argument('prepared')
    upload.add_argument('--name', required=True)
    for action in (upload, ir_restore):
        action.add_argument('--backup', help='New backup path, defaults to a unique file in MG30_DATA_DIR/backups')
    for action in (upload, ir_restore, ir_test):
        action.allow_abbrev = False
        action.add_argument('--replace', action='store_true', help='Authorize replacing this occupied IR slot')
    sub.add_parser('connect', help='Check identity, compatibility and decoded state')
    sub.add_parser('state', help='Read current program, scene field and live controls')
    chain = sub.add_parser('save-chain', help='Save all twelve serial block positions')
    chain.add_argument('preset')
    chain.add_argument('order', nargs=12)
    patch = sub.add_parser('patch', help='Apply a checked recipe to the edit buffer')
    patch.add_argument('file')
    scene = sub.add_parser('scene', help='Report why scene selection is disabled')
    scene.add_argument('scene', type=int, choices=range(3))
    listing = sub.add_parser('list', help='List stored presets in an inclusive range')
    listing.add_argument('--first', type=int, default=0)
    listing.add_argument('--last', type=int, default=127)
    rename = sub.add_parser('rename', help='Rename one stored preset')
    rename.add_argument('preset')
    rename.add_argument('name')
    imp = sub.add_parser('import', help='Write one matching-firmware preset export')
    imp.add_argument('file')
    imp.add_argument('preset')
    read = sub.add_parser('preset', help='Read and optionally export all three preset parts')
    read.add_argument('preset', nargs='?', default='current')
    read.add_argument('--export')
    select = sub.add_parser('select', help='Select a stored preset, discarding unsaved edits')
    select.add_argument('preset')
    knob = sub.add_parser('knob', help='Set an ordinary control in the edit buffer')
    knob.add_argument('block')
    knob.add_argument('knob')
    knob.add_argument('value', type=float)
    block = sub.add_parser('block', help='Toggle the current model in a block')
    block.add_argument('block')
    block.add_argument('state', choices=['on', 'off'])
    model = sub.add_parser('model', help='Select a mapped model in the edit buffer')
    model.add_argument('block')
    model.add_argument('model')
    save = sub.add_parser('save', help='Back up the target, save the edit buffer and verify')
    save.add_argument('preset')
    save.add_argument('--name')
    save.add_argument('--ir-slot', type=int, help='Select and verify the current preset’s paired IR before saving')
    backup = sub.add_parser('backup', help='Back up a range of presets to a new file')
    backup.add_argument('output')
    backup.add_argument('--first', type=int, default=0)
    backup.add_argument('--last', type=int, default=127)
    probe = sub.add_parser('probe', help='Send one diagnostic request without automatic negotiation')
    probe.add_argument('request', choices=['identity', 'editor-version', 'preset-short', 'current-short', 'current', 'stored'])
    probe.add_argument('--program', type=int, default=0)
    probe.add_argument('--part', type=int, choices=range(3), default=0)
    probe.add_argument('--retries', type=int, choices=range(4), default=0)
    return parser


def _probe(args):
    P.preset_name(args.program)
    request = {'identity': [0x43, 0x58, 0],
               'editor-version': P.editor_version_request(),
               'preset-short': P.HEADER + [0x15, 0],
               'current-short': P.HEADER + [P.CMD_CURRENT, 0],
               'current': P.read_request(P.CMD_CURRENT, args.program, args.part),
               'stored': P.read_request(P.CMD_PRESET, args.program, args.part)}[args.request]
    prefix = [0x43, 0x58, 0x10] if args.request == 'identity' else request[:4] + [P.OP_DATA]
    if args.request == 'editor-version':
        prefix = P.HEADER + [0x62, P.OP_ACK]
    with MidiTransport(args.port, args.capture) as transport:
        reply = transport.query(request, lambda d: d[:len(prefix)] == prefix, retries=args.retries)
    result = {'request': request, 'reply': reply, 'wire_length': len(reply) + 2}
    if args.request == 'identity':
        result['identity'] = P.decode_identity(reply)
    elif args.request in ('current', 'stored', 'current-short'):
        P.validate_part(reply)
        result['decoded'] = MG30().decode(reply)
    return result


def _connected(dev, args):
    command = args.command
    if command == 'connect':
        return {'identity': dev.identity, 'qualification': dict(dev.qualification)}
    if command == 'editor':
        from .editor import run_editor
        return run_editor(dev, args.edit)
    if command == 'performance-apply':
        from .performance import apply_performance
        return apply_performance(dev, args.file, args.profile)
    if command == 'performance-live':
        from .performance import listen_performance
        def ready():
            print(f'Listening on the external controller for {args.seconds} seconds.', file=sys.stderr, flush=True)
        return listen_performance(dev, args.file, args.controller, args.seconds, ready=ready)
    if command == 'bank-backup':
        from .bank import backup_bank
        return backup_bank(dev, args.output, args.first, args.last, resume=args.resume)
    if command == 'tone-backup':
        return tone_archive.backup_tone(dev, args.preset, args.output)
    if command == 'tone-compare':
        return tone_archive.compare_tone(dev, args.archive, args.target)
    if command == 'tone-restore':
        return tone_archive.restore_tone_component(dev, args.archive, args.target, args.component,
                                                   replace=args.replace)
    if command == 'observe-scene':
        def ready():
            print(f'Change the scene once now. Listening for {args.seconds} seconds.', file=sys.stderr, flush=True)
        return preset_diff.observe_scene(dev, args.seconds, ready)
    if command == 'nam-backup':
        return nam_readback.backup_nam(dev, args.slot, args.output)
    if command == 'nam-verify':
        return nam_readback.verify_nam(dev, args.slot, args.source, args.submodel)
    if command == 'nam-list':
        from .nam import slot_info
        dev.ensure_gen2()
        return [slot_info(dev.transport, slot) for slot in range(10)]
    if command == 'ir-select':
        return dev.select_custom_ir(args.slot)
    if command == 'ir-match':
        return ir_library.find_matching(dev, args.prepared, args.first, args.last, args.preset)
    if command == 'ir-upload':
        return workflows.upload_ir(dev, args.slot, args.prepared, args.name, args.backup, replace=args.replace)
    if command == 'ir-restore':
        return workflows.restore_ir(dev, args.slot, args.source, args.backup, replace=args.replace)
    if command == 'ir-verify':
        return workflows.ir_reader(dev).verify(args.slot, args.source)
    if command == 'collection-read':
        from .collection import read_collection
        return read_collection(dev, args.slot, args.source, args.output)
    if command == 'ir-info':
        return workflows.ir_reader(dev).metadata(args.slot)
    if command == 'ir-backup':
        return workflows.ir_reader(dev).backup_to_file(args.slot, args.output)
    if command == 'ir-qualify-delta':
        return workflows.ir_reader(dev).qualify_delta(args.slot, args.backup, replace=args.replace)
    if command in ('ir-list', 'list'):
        P.preset_name(args.first)
        P.preset_name(args.last)
        if args.first > args.last:
            raise ValueError('first must be <= last')
        slots = range(args.first, args.last + 1)
        if command == 'ir-list':
            reader = workflows.ir_reader(dev)
            return [reader.metadata(s) for s in slots]
        return [{'preset': P.preset_name(p), **dev.decode(dev.read_part(P.CMD_PRESET, p, 0))}
                for p in slots]
    if command == 'state':
        return {'preset': P.preset_name(dev.current_program), 'scene': dev.scene, 'blocks': dev.snapshot()}
    if command == 'save-chain':
        return dev.save_signal_chain(args.preset, args.order)
    if command == 'preset':
        return dev.export_preset(args.preset, args.export)
    if command == 'select':
        dev.program(P.preset_program(args.preset))
        return {'preset': P.preset_name(dev.current_program)}
    if command == 'scene':
        return dev.select_scene(args.scene)
    if command == 'patch':
        return dev.apply_patch(patches.read_patch(args.file))
    if command == 'rename':
        return workflows.rename_preset(dev, args.preset, args.name)
    if command == 'import':
        return dev.import_preset(args.file, args.preset)
    if command == 'knob':
        return dev.set_knob(args.block, args.knob, args.value)
    if command == 'block':
        return dev.set_block(args.block, args.state == 'on')
    if command == 'model':
        return dev.set_model(args.block, args.model)
    if command == 'save':
        return workflows.save_current(dev, args.preset, args.name, args.ir_slot)
    if command == 'backup':
        return dev.backup_presets(args.output, args.first, args.last)
    if command == 'restore':
        return dev.restore_preset(args.file, args.source, args.target)
    if command == 'verify':
        return dev.verify_preset(args.file, args.source, args.target)
    raise ValueError(f'Unsupported command: {command}')


def _run(args):
    command = args.command
    if getattr(args, 'studio', False):
        if args.capture:
            raise ValueError('Use a separate capture during qualify-stock, outside studio audio sessions')
        return studio_cli.run(args)
    if hasattr(args, 'offline'):
        return args.offline(args)
    if command == 'editor':
        from .editor import require_terminal
        require_terminal()
    if command == 'bank-inspect':
        from .bank import inspect_bank
        return inspect_bank(args.directory)
    if command == 'performance-build':
        from .performance import build_performance
        return build_performance(MG30(), args.export, args.output, args.alternate, scene=args.scene)
    if command == 'performance-preview':
        from .performance import preview_performance
        return preview_performance(MG30(), args.file)
    if command == 'doctor':
        return workflows.controller_info()
    if command == 'gen2-catalogue':
        from .catalogue import gen2_catalogue
        return gen2_catalogue(MG30(), args.block, args.query, args.details)
    if command == 'analyze-capture':
        from .capture_analysis import analyze_capture
        from .storage import write_json
        summary = analyze_capture(args.source)
        if args.output:
            write_json(args.output, summary)
        return summary
    if command == 'tone-inspect':
        return tone_archive.inspect_tone(args.archive)
    if command == 'quicktone-inspect':
        from .quicktone_patch import inspect_quicktone_patch
        return inspect_quicktone_patch(MG30(), args.source, args.preset)
    if command == 'preset-diff':
        return preset_diff.diff_presets(MG30(), args.before, args.after, args.before_preset, args.after_preset)
    if command == 'nam-inspect':
        return nam_readback.inspect_nam_backup(args.archive, args.source, args.submodel)
    if command == 'models':
        return patches.catalogue(MG30(), args.block, args.query)
    if command == 'patch-preview':
        return patches.preview_patch(MG30(), patches.read_patch(args.file), args.output)
    if command == 'ir-discover':
        return ir_library.discover(args.query, args.limit)
    if command == 'ir-response':
        from .ir_response import analyze_ir
        return analyze_ir(args.source, args.output, args.points, args.preset)
    if command == 'nam-convert':
        from .nam_conversion import convert_nam
        return convert_nam(args.source, args.output, args.submodel)
    if command == 'ir-prepare':
        return ir_library.prepare(args.source, args.output, args.normalization, args.graph)
    if command == 'inspect-asset':
        from .assets import inspect_asset
        return inspect_asset(args.file)
    if command == 'ports':
        import mido
        return {'inputs': mido.get_input_names(), 'outputs': mido.get_output_names()}
    if command == 'probe':
        return _probe(args)
    previous = os.environ.get('MG30_CAPTURE_DIR')
    dev = MG30()
    try:
        if args.capture:
            os.environ['MG30_CAPTURE_DIR'] = args.capture
        if command in ('qualify-stock', 'bank-backup'):
            from .storage import guard_private_output
            guard_private_output(Path(args.output).expanduser(), separate_capture=True)
        if command == 'qualify-stock':
            from .qualification import audit_traffic, qualify_stock
            if args.audit:
                if not args.capture:
                    raise ValueError('Use --capture with a new directory for the audit')
                raw = Path(args.capture).expanduser()
                if raw.is_symlink() or raw.exists():
                    raise FileExistsError('An audit needs a new capture directory')
            report = qualify_stock(dev, args.preset, args.output, nam_slot=args.nam_slot,
                                   nam_source=args.nam_source, submodel=args.submodel,
                                   collection_slot=args.collection_slot, collection_source=args.collection_source,
                                   port_hint=args.port)
            return audit_traffic(args.output, raw, report) if args.audit else report
        dev.connect(args.port)
        return _connected(dev, args)
    finally:
        if args.capture:
            if previous is None:
                os.environ.pop('MG30_CAPTURE_DIR', None)
            else:
                os.environ['MG30_CAPTURE_DIR'] = previous
        dev.close()


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        result = _run(args)
        print(json.dumps(result, indent=2, allow_nan=False))
        if args.command == 'qualify-stock' and result['status'] != 'passed':
            return 1
        if (args.command in ('history-list', 'setlist-check', 'verify', 'bank-inspect', 'ir-verify', 'nam-verify', 'nam-inspect', 'tone-compare', 'collection-read')
                and result.get('verified') is False):
            return 1
        return 0
    except Exception as exc:  # noqa: BLE001 - command boundary for MIDI backend errors
        print(json.dumps({'error': str(exc)}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
