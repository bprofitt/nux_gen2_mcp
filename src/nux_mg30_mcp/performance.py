"""Guarded host-side performance profiles. Only mapped edit-buffer CCs leave the host."""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from . import patches
from . import protocol as P
from .device import MG30, load_device_map
from .storage import guard_private_output, read_json, write_json

_EXPRESSION_INTERVAL = 0.125
_MAX_EDGES = 64


def _integer(value, low, high, field):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{field} must be an integer in {low}..{high}')
    return value


def _fields(data, required, optional=()):
    if not isinstance(data, dict) or set(required) - data.keys() or data.keys() - set(required) - set(optional):
        raise ValueError(f'Expected fields {", ".join(required)} and optional {", ".join(optional) or "none"}')


@dataclass(frozen=True)
class _Control:
    block: str
    knob: str | None
    cc: int

    @property
    def name(self):
        return f'{self.block}.{self.knob or "on"}'


def _profile(staged, models, blocks):
    """Reuse the patch planner with expected models seeded as current, never as edits."""
    if not isinstance(blocks, dict) or not blocks:
        raise ValueError('Each profile requires at least one block')
    for block, spec in blocks.items():
        key = staged.block(block)[0]
        if key not in models:
            raise ValueError(f'Expected model required for {key}')
        _fields(spec, (), ('on', 'knobs'))
        if not spec.get('knobs') and 'on' not in spec:
            raise ValueError(f'No edits for {key}')
        if spec.get('on') is False and spec.get('knobs'):
            raise ValueError(f'Cannot edit knobs while bypassing {key}')
    report, actions = patches.plan_patch(staged, {'blocks': blocks}, use_current=True)
    if report['omitted']:
        raise ValueError('Selector controls are unavailable for performance profiles')
    if not 1 <= len(actions) <= 8:
        raise ValueError('A profile must contain 1..8 edits')
    edits = {}
    for method, args in actions:
        key = args[0]
        if method == 'set_block':
            switch = staged.map['blocks'][key]['switch_cc']
            edits[_Control(key, None, switch)] = models[key] | (0 if args[1] else P.BYPASS_FLAG)
        elif method == 'set_knob':
            _, _, cc, label = staged.knob_cc(key, args[1])
            edits[_Control(key, label, cc)] = args[2]
        else:
            raise ValueError('Changing a model is not a performance edit')
    return edits


def _ranges(staged, models, targets):
    if not isinstance(targets, list) or not 1 <= len(targets) <= 3:
        raise ValueError('An expression pedal requires 1..3 targets')
    ranges = {}
    for target in targets:
        _fields(target, ('block', 'knob', 'min', 'max'))
        block, knob = target['block'], target['knob']
        if not isinstance(block, str) or not isinstance(knob, str):
            raise ValueError('Expression targets require block and knob names')
        lo = _integer(target['min'], 0, 100, 'min')
        hi = _integer(target['max'], 0, 100, 'max')
        control, = _profile(staged, models, {block: {'knobs': {knob: lo}}})
        if control in ranges or lo == hi:
            raise ValueError('Use distinct expression targets and different endpoints')
        ranges[control] = (lo, hi)
    return ranges


@dataclass(frozen=True)
class _Binding:
    mode: str
    profiles: tuple[str, ...] = ()
    long_press: str | None = None
    hold_ms: int = 0
    ranges: dict | None = None


def _binding(staged, models, profiles, item):
    mode = item.get('mode') if isinstance(item, dict) else None
    if mode == 'expression':
        _fields(item, ('mode', 'cc', 'targets'))
        return _Binding(mode, ranges=_ranges(staged, models, item['targets']))
    if mode not in ('press', 'latch', 'momentary'):
        raise ValueError('Binding mode must be press, latch, momentary or expression')
    optional = ('long_press', 'hold_ms') if mode != 'momentary' else ()
    _fields(item, ('mode', 'cc', 'profiles' if mode == 'latch' else 'profile'), optional)
    if mode == 'latch':
        names = item['profiles']
        if not isinstance(names, list) or len(names) != 2 or names[0] == names[1]:
            raise ValueError('A latch requires two distinct profiles')
    else:
        names = [item['profile']]
    long_press = item.get('long_press')
    if 'hold_ms' in item and 'long_press' not in item:
        raise ValueError('hold_ms requires long_press')
    for name in names + ([long_press] if 'long_press' in item else []):
        if not isinstance(name, str) or name not in profiles:
            raise ValueError(f'Unknown profile: {name}')
    hold_ms = _integer(item.get('hold_ms', 650), 200, 3000, 'hold_ms') if long_press else 0
    return _Binding(mode, tuple(names), long_press, hold_ms)


def _bindings(staged, models, profiles, entries):
    if not isinstance(entries, list) or len(entries) > 16:
        raise ValueError('Use a list of up to 16 bindings')
    bindings, owners = {}, []
    for item in entries:
        binding = _binding(staged, models, profiles, item)
        cc = _integer(item['cc'], 0, 119, 'External CC')
        if cc in bindings:
            raise ValueError('Duplicate external CC')
        bindings[cc] = binding
        controls = set(binding.ranges or {})
        for name in (*binding.profiles, binding.long_press):
            if name:
                controls.update(profiles[name])
        exclusive = binding.mode in ('momentary', 'expression')
        # A second switch must not invalidate held originals or an expression range.
        for other, reserved in owners:
            if exclusive or reserved:
                for control in controls:
                    if control.block == other.block and (not control.knob or not other.knob or control == other):
                        raise ValueError(f'Conflicting bindings for {control.name}')
        owners.extend((control, exclusive) for control in controls)
    return bindings


@dataclass(frozen=True)
class _Plan:
    program: int
    scene: int
    channel: int
    models: dict
    profiles: dict
    bindings: dict

    def position(self):
        return {'preset': P.preset_name(self.program), 'scene': self.scene}


def _plan(device, source):
    return _compile(device, read_json(source, limit=64 * 1024, label='performance'))


def _compile(device, config):
    _fields(config, ('preset', 'scene', 'models', 'profiles'), ('channel', 'bindings'))
    program = P.preset_program(config['preset'])
    scene = _integer(config['scene'], 0, 2, 'Scene field')
    channel = _integer(config.get('channel', 1), 1, 16, 'External channel')
    # A custom map must never turn a named edit into an arbitrary outgoing CC.
    staged = MG30(load_device_map())
    if any(device.map.get(k) != staged.map[k] for k in ('blocks', 'models', 'knob_labels')):
        raise ValueError('Performance requires the bundled controller mappings')
    if not isinstance(config['models'], dict) or not config['models']:
        raise ValueError('Expected a nonempty models object')
    models = {}
    for block, name in config['models'].items():
        key, mapping = staged.block(block)
        if key in models or key in ('ir', 'wah', 'sendreturn'):
            raise ValueError(f'Duplicate or unsupported performance block: {key}')
        models[key] = staged.resolve_model(key, name)
        staged.live[mapping['switch_cc']] = models[key]
    profiles = {}
    if not isinstance(config['profiles'], dict) or len(config['profiles']) > 32:
        raise ValueError('Expected a profiles object with at most 32 entries')
    for name, blocks in config['profiles'].items():
        if not name or len(name) > 48 or name.strip() != name or not name.isprintable():
            raise ValueError('Use printable profile names of 1..48 characters without outer spaces')
        profiles[name] = _profile(staged, models, blocks)
    bindings = _bindings(staged, models, profiles, config.get('bindings', []))
    if not profiles and not bindings:
        raise ValueError('Specify at least one profile or expression binding')
    return _Plan(program, scene, channel, models, profiles, bindings)


def preview_performance(device, source):
    """Check all profiles, bindings and conflicts offline. No MIDI access."""
    return _preview(device, _plan(device, source))


def _preview(device, plan):
    bindings = []
    for cc, binding in plan.bindings.items():
        row = {'cc': cc, 'mode': binding.mode}
        if binding.ranges:
            row['targets'] = {k.name: {'min': v[0], 'max': v[1]} for k, v in binding.ranges.items()}
        else:
            row['profiles'] = list(binding.profiles)
        if binding.long_press:
            row.update(long_press=binding.long_press, hold_ms=binding.hold_ms)
        bindings.append(row)
    profiles = {name: {c.name: v if c.knob else not bool(v & P.BYPASS_FLAG) for c, v in edits.items()}
                for name, edits in plan.profiles.items()}
    return {**plan.position(), 'channel': plan.channel, 'models': {
        key: device.model_name(key, value) for key, value in plan.models.items()},
        'profiles': profiles, 'bindings': bindings, 'edit_buffer_only': True, 'hardware_checked': False}


class _Session:
    """One foreground owner. MG30.cc synchronously refreshes the buffer after each edit."""

    def __init__(self, device, plan):
        self.device = device
        self.plan = plan
        self.writes = 0
        self.held = {}
        self.blocker = None
        device.ensure_gen2()
        if device.transport is None:
            raise RuntimeError('Performance requires a transport with readback')

    def _switch(self, block):
        return self.device.map['blocks'][block]['switch_cc']

    def _drift(self):
        d = self.device
        if (d.current_program, getattr(d, 'scene', None)) != (self.plan.program, self.plan.scene):
            return 'Preset or scene field changed. No further performance edits are safe.'
        for key, model in self.plan.models.items():
            if d.live.get(self._switch(key)) not in (model, model | P.BYPASS_FLAG):
                return f'Unexpected model for {key}. No further performance edits are safe.'
        return None

    def _checked(self, operation, *args):
        if self.blocker:
            raise RuntimeError(self.blocker)
        try:
            operation(*args)
        finally:
            # Even a failed CC readback or partial sync may have observed a
            # different sound. Remember it before cleanup can refresh the cache.
            self.blocker = self._drift()
        if self.blocker:
            raise RuntimeError(self.blocker)

    def sync(self):
        self._checked(self.device.sync_from_device)
        self._checked(self.device.refresh_position)

    def apply(self, edits, hold=None, restore=None):
        self.sync()
        live = self.device.live
        originals = {}
        for control in edits:
            value = live[control.cc]
            if control.knob:
                _integer(value, 0, 100, control.name)
                switch = self._switch(control.block)
                if live[switch] & P.BYPASS_FLAG and not any(
                        c.cc == switch and not v & P.BYPASS_FLAG for c, v in edits.items()):
                    raise RuntimeError(f'Cannot edit a bypassed block: {control.block}')
            if restore and value not in restore[control]:
                raise RuntimeError(f'{control.name} changed externally. Refusing to overwrite it.')
            originals[control] = value

        # A manual bypass can leave the model number unchanged. Verify the
        # switch as well as every requested knob before continuing the group.
        expected = {self._switch(c.block): live[self._switch(c.block)] for c in edits}
        expected.update({c.cc: v for c, v in originals.items()})
        for control, value in edits.items():
            if expected[control.cc] == value:
                continue
            if hold is not None:
                # Record the attempted change before send, including uncertain readbacks.
                self.held[hold][control] = (originals[control], value)
            self._checked(self.device.cc, control.cc, value)
            self._checked(self.device.refresh_position)
            self.writes += 1
            expected[control.cc] = value
            if any(self.device.live[cc] != v for cc, v in expected.items()):
                raise RuntimeError('Performance readback mismatch. Inspect the edit buffer before retrying.')

    def release(self, cc):
        # Restore knobs before returning a temporarily enabled block to bypass.
        changes = self.held.pop(cc)
        if changes:
            original = {c: changes[c][0] for c in reversed(changes)}
            self.apply(original, restore=changes)

    def cleanup(self):
        errors = []
        for cc in list(self.held):
            try:
                self.release(cc)
            except Exception as exc:
                errors.append(str(exc))
        if errors:
            raise RuntimeError('Momentary recovery incomplete. Check the pedal. ' + ' '.join(errors))

    def result(self):
        return {**self.plan.position(), 'verified_writes': self.writes, 'saved': False}


def apply_performance(device, source, profile):
    """Apply one named profile to the already active edit buffer, with readback."""
    plan = _plan(device, source)
    if not isinstance(profile, str) or profile not in plan.profiles:
        raise ValueError(f'Unknown profile: {profile}')
    with device.lock:
        session = _Session(device, plan)
        session.apply(plan.profiles[profile])
        return {**session.result(), 'profile': profile, 'verified': True}


def apply_guarded_edits(device, preset, scene, models, blocks, *, expected=None):
    """Check optional initial values before applying named, temporary editor changes."""
    profiles = {'editor': blocks}
    if expected is not None:
        profiles['prior'] = expected
    plan = _compile(device, {'preset': preset, 'scene': scene, 'models': models, 'profiles': profiles})
    required = None
    if expected is not None:
        if plan.profiles['editor'].keys() != plan.profiles['prior'].keys():
            raise ValueError('Expected values must cover exactly the edited controls')
        required = {control: {value} for control, value in plan.profiles['prior'].items()}
    with device.lock:
        session = _Session(device, plan)
        session.apply(plan.profiles['editor'], restore=required)
        return {**session.result(), 'verified': True}


class _Inbox:
    """The input callback only timestamps edges and stores latest expression values."""

    def __init__(self, plan):
        self.plan = plan
        self.lock = threading.Lock()
        self.down = set()
        self.edges = deque()
        self.expression = {}
        self.coalesced = 0
        self.overflow = False

    def receive(self, msg):
        if msg.type != 'control_change' or msg.channel != self.plan.channel - 1:
            return
        cc = msg.control
        binding = self.plan.bindings.get(cc)
        if not binding:
            return
        with self.lock:
            if binding.ranges:
                self.coalesced += cc in self.expression
                self.expression[cc] = msg.value
                return
            pressed = msg.value >= 64
            if (cc in self.down) == pressed:
                return
            if len(self.edges) >= _MAX_EDGES:
                self.overflow = True
                return
            (self.down.add if pressed else self.down.remove)(cc)
            self.edges.append((cc, pressed, time.monotonic()))

    def next_event(self, waiting, next_expression):
        with self.lock:
            if self.overflow:
                raise RuntimeError('External controller switch queue overflow')
            if self.edges:
                return self.edges.popleft()
            now = time.monotonic()
            for cc, due in waiting.items():
                if now >= due:
                    return cc, 'long', now
            if self.expression and now >= next_expression:
                cc = next(iter(self.expression))
                return cc, 'expression', self.expression.pop(cc)
            return None


def _play(session, inbox, seconds):
    plan = session.plan
    waiting, next_profile = {}, {}
    actions = 0
    deadline = time.monotonic() + seconds
    next_expression = 0.0
    while time.monotonic() < deadline:
        event = inbox.next_event(waiting, next_expression)
        if event is None:
            time.sleep(0.005)
            continue
        cc, kind, value = event
        binding = plan.bindings[cc]
        if kind == 'expression':
            edits = {c: round(lo + (hi - lo) * value / 127) for c, (lo, hi) in binding.ranges.items()}
            next_expression = time.monotonic() + _EXPRESSION_INTERVAL
            session.apply(edits)
        elif binding.mode == 'momentary':
            if kind:
                session.held[cc] = {}
                session.apply(plan.profiles[binding.profiles[0]], hold=cc)
            else:
                session.release(cc)
        else:
            long = False
            if binding.long_press:
                if kind is True:
                    waiting[cc] = value + binding.hold_ms / 1000
                    continue
                if cc not in waiting:
                    continue  # Release after a hold that already fired.
                long = value >= waiting.pop(cc)
            elif not kind:
                continue
            if long:
                name = binding.long_press
            else:
                index = next_profile.get(cc, 0)
                name = binding.profiles[index]
                next_profile[cc] = (index + 1) % len(binding.profiles)
            session.apply(plan.profiles[name])
        actions += 1
    return actions


def listen_performance(device, source, controller, seconds=60, ready=None):
    """CLI only. Listen to one separate MIDI input for a bounded foreground session."""
    import mido

    plan = _plan(device, source)
    _integer(seconds, 1, 3600, 'Listening duration')
    if not plan.bindings:
        raise ValueError('Live listening requires at least one binding')
    if (not isinstance(controller, str) or not controller.strip()
            or 'mg30' in controller.casefold().replace('-', '').replace(' ', '')
            or mido.get_input_names().count(controller) != 1):
        raise ValueError('Choose the exact name of one separate external MIDI input')
    inbox = _Inbox(plan)
    with device.lock:
        session = _Session(device, plan)
        if controller == device.port_name:
            raise ValueError('The MG-30 input cannot be used as the external controller')
        session.sync()
        try:
            with mido.open_input(controller, callback=inbox.receive):
                if ready:
                    ready()
                actions = _play(session, inbox, seconds)
        finally:
            session.cleanup()
        return {**session.result(), 'actions': actions, 'seconds': seconds,
                'coalesced': inbox.coalesced, 'held': len(session.held)}


def _current_export(source, scene):
    data = read_json(source, limit=4 * 1024 * 1024, label='current export')
    if data.get('identity') != {'model': 'MG-30', 'firmware': 'v6.0.5'}:
        raise ValueError('Expected an MG-30 GEN2 v6.0.5 current-buffer export')
    parts = data.get('parts')
    P.validate_preset(parts, P.CMD_CURRENT)
    field = data.get('scene_field', scene)
    if field is None:
        raise ValueError('Current export is missing scene_field. Provide the observed scene explicitly.')
    _integer(field, 0, 2, 'Export scene field')
    if scene is not None and _integer(scene, 0, 2, 'Scene field') != field:
        raise ValueError('The explicit scene must match the export scene field')
    return parts, field


def _wet_dry(device, part, omitted):
    original, models = {}, {}
    for key in ('dly', 'rvb'):
        number, on = P.get_block_switch(part, key)
        if number not in device.models(key).values():
            omitted.append({'control': key, 'reason': 'Unknown model'})
            continue
        models[key] = device.model_name(key, number)
        original[key] = {'on': on}
    if not original:
        raise ValueError('No mapped delay or reverb model for a dry/wet switch')
    profiles = {'dry': {k: {'on': False} for k in models},
                'wet': {k: {'on': True} for k in models},
                'original': original}
    order = ['dry', 'wet'] if any(s['on'] for s in original.values()) else ['wet', 'dry']
    return models, profiles, [{'cc': 80, 'mode': 'latch', 'profiles': order},
                              {'cc': 81, 'mode': 'press', 'profile': 'original'}]


def _ab(device, before, after, scene, omitted):
    from .device import SELECTOR_LABELS
    from .preset_diff import compare_parts

    if before[0][5] != after[0][5]:
        raise ValueError('Both exports must have the same current program')
    a, b = before[scene], after[scene]
    for key in P.BLOCK_ORDER:
        if P.get_block_switch(a, key)[0] != P.get_block_switch(b, key)[0]:
            raise ValueError(f'Both exports must use the same active models. Check {key}.')

    changes = {}
    for part in compare_parts(device, before, after)['changes']:
        if part['part'] == scene:
            changes = part
        else:
            omitted.append({'control': f"part {part['part']}", 'reason': 'Outside the active edit-buffer part'})
    for field in ('name', 'chain', 'unmapped_payload_offsets'):
        if changes.get(field):
            omitted.append({'control': field, 'reason': 'Outside mapped performance controls'})

    models, left, right = {}, {}, {}
    count = 0
    for key, block in changes.get('blocks', {}).items():
        number, on_a = P.get_block_switch(a, key)
        on_b = P.get_block_switch(b, key)[1]
        if key in ('ir', 'wah', 'sendreturn') or number not in device.models(key).values():
            omitted.append({'control': key, 'reason': 'Unsupported block or model'})
            continue
        if on_a != on_b:
            if count == 8:
                omitted.append({'control': f'{key}.on', 'reason': 'Eight-edit profile limit'})
            else:
                left[key], right[key] = {'on': on_a}, {'on': on_b}
                count += 1
        for change in block['raw_controls']:
            label = change['before_label']
            control = f"{key}.{label or change['index']}"
            if not label or label == '-' or label in SELECTOR_LABELS:
                reason = 'Selector or unmapped knob'
            elif not on_a or not on_b:
                reason = 'Block bypassed in at least one export'
            elif max(change['before'], change['after']) > 100:
                reason = 'Outside the ordinary knob range'
            elif count == 8:
                reason = 'Eight-edit profile limit'
            else:
                left.setdefault(key, {}).setdefault('knobs', {})[label] = change['before']
                right.setdefault(key, {}).setdefault('knobs', {})[label] = change['after']
                count += 1
                continue
            omitted.append({'control': control, 'reason': reason})
        if key in left:
            models[key] = device.model_name(key, number)
    if not count:
        skipped = ', '.join(item['control'] for item in omitted)
        raise ValueError('No supported A/B changes in the active part' + (f'. Omitted {skipped}' if skipped else ''))
    return models, {'A': left, 'B': right}, [{'cc': 80, 'mode': 'latch', 'profiles': ['A', 'B']}]


def build_performance(device, export, output, alternate=None, *, scene=None):
    """Build and preview a new configuration offline from one or two current exports."""
    path = Path(output).expanduser().absolute()
    guard_private_output(path)
    if path.exists() or path.is_symlink():
        raise FileExistsError(f'Performance output already exists: {path}')
    before, field = _current_export(export, scene)
    omitted = []
    if alternate is None:
        models, profiles, bindings = _wet_dry(device, before[field], omitted)
    else:
        after, other_field = _current_export(alternate, scene)
        if field != other_field:
            raise ValueError('Both exports must have the same scene field')
        models, profiles, bindings = _ab(device, before, after, field, omitted)
    config = {'preset': P.preset_name(before[0][5]), 'scene': field, 'channel': 1,
              'models': models, 'profiles': profiles, 'bindings': bindings}
    preview = _preview(device, _compile(device, config))
    write_json(path, config)
    return {'output': str(path), 'preview': preview, 'omitted': omitted, 'complete': not omitted}
