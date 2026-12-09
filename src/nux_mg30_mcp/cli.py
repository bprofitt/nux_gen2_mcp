"""Native controller entry point; diagnostic probes never implicitly connect/sync."""
import argparse
import json
import sys
from pathlib import Path

from . import protocol as P
from .device import MG30
from .transport import MidiTransport


def main(argv=None):
    parser = argparse.ArgumentParser(prog='mg30')
    parser.add_argument('--port')
    parser.add_argument('--capture', help='Private directory for JSONL TX/RX and binary SysEx')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('ports')
    sub.add_parser('nam-list')
    nam_convert = sub.add_parser('nam-convert')
    nam_convert.add_argument('source'); nam_convert.add_argument('output')
    nam_convert.add_argument('--submodel', type=int, default=0)
    inspect = sub.add_parser('inspect-asset')
    inspect.add_argument('file')
    ir = sub.add_parser('ir-info')
    ir.add_argument('slot', type=int)
    ir_select = sub.add_parser('ir-select')
    ir_select.add_argument('slot', type=int)
    ir_backup = sub.add_parser('ir-backup')
    ir_backup.add_argument('slot', type=int)
    ir_backup.add_argument('output')
    ir_test = sub.add_parser('ir-qualify-delta')
    ir_test.add_argument('slot', type=int)
    ir_test.add_argument('backup')
    ir_list = sub.add_parser('ir-list')
    ir_list.add_argument('--first', type=int, default=0)
    ir_list.add_argument('--last', type=int, default=127)
    convert = sub.add_parser('ir-prepare')
    convert.add_argument('source'); convert.add_argument('output')
    convert.add_argument('--normalization', choices=['spectral', 'peak', 'none'], default='spectral')
    upload = sub.add_parser('ir-upload')
    upload.add_argument('slot', type=int); upload.add_argument('prepared')
    upload.add_argument('--name', required=True); upload.add_argument('--backup', required=True)
    sub.add_parser('connect')
    sub.add_parser('state')
    chain = sub.add_parser('save-chain')
    chain.add_argument('preset')
    chain.add_argument('order', nargs=12)
    patch = sub.add_parser('patch')
    patch.add_argument('file')
    scene = sub.add_parser('scene')
    scene.add_argument('scene', type=int, choices=range(3))
    listing = sub.add_parser('list')
    listing.add_argument('--first', type=int, default=0); listing.add_argument('--last', type=int, default=127)
    rename = sub.add_parser('rename')
    rename.add_argument('preset'); rename.add_argument('name')
    imp = sub.add_parser('import')
    imp.add_argument('file'); imp.add_argument('preset')
    read = sub.add_parser('preset')
    read.add_argument('preset', nargs='?', default='current')
    read.add_argument('--export')
    select = sub.add_parser('select')
    select.add_argument('preset')
    knob = sub.add_parser('knob')
    knob.add_argument('block'); knob.add_argument('knob'); knob.add_argument('value', type=float)
    block = sub.add_parser('block')
    block.add_argument('block'); block.add_argument('state', choices=['on', 'off'])
    model = sub.add_parser('model')
    model.add_argument('block'); model.add_argument('model')
    save = sub.add_parser('save')
    save.add_argument('preset'); save.add_argument('--name')
    backup = sub.add_parser('backup')
    backup.add_argument('output'); backup.add_argument('--first', type=int, default=0)
    backup.add_argument('--last', type=int, default=127)
    probe = sub.add_parser('probe')
    probe.add_argument('request', choices=['identity', 'editor-version', 'preset-short', 'current-short', 'current', 'stored'])
    probe.add_argument('--program', type=int, default=0)
    probe.add_argument('--part', type=int, choices=range(3), default=0)
    probe.add_argument('--retries', type=int, choices=range(4), default=0)
    args = parser.parse_args(argv)
    try:
        if args.command == 'nam-convert':
            from .nam_conversion import convert_nam
            result = convert_nam(args.source, args.output, args.submodel)
        elif args.command == 'ir-prepare':
            from .ir_conversion import prepare_ir
            result = prepare_ir(args.source, args.output, args.normalization)
        elif args.command == 'inspect-asset':
            from .assets import inspect_asset
            result = inspect_asset(args.file)
        elif args.command == 'ports':
            import mido
            result = {'inputs': mido.get_input_names(), 'outputs': mido.get_output_names()}
        elif args.command != 'probe':
            import os
            if args.capture:
                os.environ['MG30_CAPTURE_DIR'] = args.capture
            dev = MG30()
            try:
                dev.connect(args.port)
                if args.command == 'connect':
                    result = {'identity': dev.identity, 'qualification': dict(dev.qualification)}
                elif args.command == 'nam-list':
                    from .nam import slot_info
                    result = [slot_info(dev.transport, slot) for slot in range(10)]
                elif args.command == 'ir-select':
                    result = dev.select_custom_ir(args.slot)
                elif args.command in ('ir-info', 'ir-backup', 'ir-qualify-delta', 'ir-list', 'ir-upload'):
                    from .ir import IRReader
                    reader = IRReader(dev.transport)
                    if args.command == 'ir-info':
                        result = reader.metadata(args.slot)
                    elif args.command == 'ir-list':
                        from .ir import validate_slot
                        validate_slot(args.first); validate_slot(args.last)
                        if args.first > args.last:
                            raise ValueError('first must be <= last')
                        result = [reader.metadata(s) for s in range(args.first, args.last+1)]
                    elif args.command == 'ir-upload':
                        from .ir_conversion import load_prepared
                        main_data, graph = load_prepared(args.prepared)
                        result = reader.upload(args.slot, main_data, graph, args.name, args.backup)
                    elif args.command == 'ir-qualify-delta':
                        result = reader.qualify_delta(args.slot, args.backup)
                    else:
                        result = reader.backup(args.slot)
                        with Path(args.output).open('x') as stream:
                            json.dump(result, stream, indent=2)
                        result = {'backup': args.output, 'sha256': result['sha256']}
                elif args.command == 'state':
                    result = {'preset': P.preset_name(dev.current_program), 'scene': dev.scene,
                              'blocks': dev.snapshot()}
                elif args.command == 'save-chain':
                    result = dev.save_signal_chain(args.preset, args.order)
                elif args.command == 'preset':
                    parts = dev.read_current() if args.preset == 'current' else dev.read_preset(P.CMD_PRESET, P.preset_program(args.preset))
                    result = {'identity': dev.identity, 'parts': parts, 'decoded': [dev.decode(d) for d in parts]}
                    if args.export:
                        Path(args.export).write_text(json.dumps(result, indent=2) + '\n')
                elif args.command == 'select':
                    dev.program(P.preset_program(args.preset)); result = {'preset': P.preset_name(dev.current_program)}
                elif args.command == 'scene':
                    result = dev.select_scene(args.scene)
                elif args.command == 'patch':
                    result = dev.apply_patch(json.loads(Path(args.file).read_text()))
                elif args.command == 'list':
                    P.preset_name(args.first); P.preset_name(args.last)
                    if args.first > args.last:
                        raise ValueError('first must be <= last')
                    result = [{'preset': P.preset_name(p), **dev.decode(dev.read_part(P.CMD_PRESET, p, 0))}
                              for p in range(args.first, args.last+1)]
                elif args.command == 'rename':
                    prog = P.preset_program(args.preset)
                    parts = [P.set_slots(d, P.name_slots(args.name)) for d in dev.read_preset(P.CMD_PRESET, prog)]
                    result = dev.write_preset(prog, parts)
                elif args.command == 'import':
                    data = json.loads(Path(args.file).read_text())
                    if data.get('identity', {}).get('firmware') != dev.identity['firmware']:
                        raise ValueError('Import firmware identity must match connected device')
                    result = dev.write_preset(P.preset_program(args.preset), data['parts'])
                elif args.command == 'knob':
                    result = dev.set_knob(args.block, args.knob, args.value)
                elif args.command == 'block':
                    result = dev.set_block(args.block, args.state == 'on')
                elif args.command == 'model':
                    result = dev.set_model(args.block, args.model)
                elif args.command == 'save':
                    parts = dev.read_current()
                    if args.name:
                        parts = [P.set_slots(d, P.name_slots(args.name)) for d in parts]
                    result = dev.write_preset(P.preset_program(args.preset), parts)
                elif args.command == 'backup':
                    P.preset_name(args.first); P.preset_name(args.last)
                    if args.first > args.last:
                        raise ValueError('first must be <= last')
                    result = {P.preset_name(p): dev.read_preset(P.CMD_PRESET, p)
                              for p in range(args.first, args.last+1)}
                    Path(args.output).write_text(json.dumps(result, indent=2) + '\n')
                    result = {'backup': args.output, 'presets': len(result)}
            finally:
                dev.close()
        else:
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
        print(json.dumps(result, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({'error': str(exc)}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
