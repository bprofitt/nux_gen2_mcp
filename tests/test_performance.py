"""Simulated external controller, clock, and GEN2 current-buffer transactions."""
import json
from contextlib import contextmanager
from pathlib import Path

import mido
import pytest

from nux_mg30_mcp import performance
from nux_mg30_mcp import protocol as P
from nux_mg30_mcp.device import MG30

EXAMPLES = Path(__file__).parents[1] / 'examples' / 'performance'
STOMPS = EXAMPLES / 'stomps.json'
EXPRESSION = EXAMPLES / 'expression.json'
CURRENT = Path(__file__).parent / 'fixtures' / 'gen2' / 'current0.json'
PORT = 'External MIDI pedals'


def cc(number, value=127, channel=0):
    return mido.Message('control_change', channel=channel, control=number, value=value)


class Footboard:
    def __init__(self):
        self.now = 0.0
        self.events = []
        self.closed = True
        self.ready = False

    def monotonic(self):
        return self.now

    def sleep(self, duration):
        end = self.now + duration
        while self.events and self.events[0][0] <= end:
            self.now, event = self.events.pop(0)
            if callable(event):
                event()
            else:
                assert self.ready
                self.callback(event)
        self.now = end

    @contextmanager
    def open(self, name, callback):
        assert name == PORT and self.closed
        self.closed = False
        self.callback = callback
        try:
            yield self
        finally:
            self.closed = True

    def start(self):
        assert not self.closed
        self.ready = True


class Pedal:
    # Only the CCs used in these test profiles are permitted.
    slots = {1: 1, 2: 2, 6: 6, 7: 7, 8: 8, 24: 28, 55: 63, 64: 73}

    def __init__(self):
        self.part = json.loads(CURRENT.read_text())
        self.part[5] = 24
        self.scene = 0
        self.writes = []
        self.received = 0
        self.on_send = None

    def edit(self, values):
        self.part = P.set_slots(self.part, values)

    def send(self, message):
        assert message.type == 'control_change' and message.channel == 0
        key = self.slots[message.control]
        self.writes.append((message.control, message.value))
        self.edit({key: message.value})
        if self.on_send:
            self.on_send()

    def query(self, data, predicate):
        self.received += 1
        program = self.part[5]
        if data == P.HEADER + [0x15, P.OP_READ]:
            response = P.HEADER + [0x15, P.OP_DATA, program, 0, 0, self.scene, 0, 0, 0, 0]
        else:
            assert data == P.read_request(P.CMD_CURRENT, program, self.scene)
            response = self.part.copy()
            response[6] = self.scene
        assert predicate(response)
        return response


@pytest.fixture
def rig(monkeypatch):
    board = Footboard()
    monkeypatch.setattr(performance, 'time', board)
    monkeypatch.setattr(mido, 'open_input', board.open)
    monkeypatch.setattr(mido, 'get_input_names', lambda: [PORT, 'MG-30', 'Other'])
    monkeypatch.setattr(mido, 'open_output', lambda *_: pytest.fail('unexpected output'))
    monkeypatch.setenv('MG30_CHANNEL', '1')
    dev = MG30()
    dev.transport = dev.port = Pedal()
    dev.port_name = 'Other'
    dev.identity = {'model': 'MG-30', 'firmware': 'v6.0.5'}
    return dev, dev.transport, board


def listen(rig, events, source=STOMPS):
    dev, _, board = rig
    board.events = events
    return performance.listen_performance(dev, source, PORT, 1, board.start)


def test_examples_validate_offline_and_do_not_mutate_configuration(monkeypatch):
    monkeypatch.setattr(MG30, 'connect', lambda *_: pytest.fail('offline preview'))
    for path in (STOMPS, EXPRESSION):
        original = path.read_bytes()
        report = performance.preview_performance(MG30(), path)
        assert report['preset'] == '07A' and report['scene'] == 0
        assert report['edit_buffer_only'] and not report['hardware_checked']
        assert path.read_bytes() == original
        json.dumps(report)
    assert report['bindings'][0]['targets']['dly.echo'] == {'min': 40, 'max': 16}


@pytest.mark.parametrize('bad', [
    {'models': {'ir': 'Third-party'}}, {'models': {'wah': 'Clyde'}},
    {'models': {'sendreturn': 1}}, {'scene': True}, {'channel': 17}, {'preset': 128},
    {'bindings': [{'cc': 12, 'mode': 'press', 'profile': 'unknown'}]},
    {'bindings': [{'cc': 12, 'mode': 'latch', 'profiles': ['wide', 'wide']}]},
    {'bindings': [{'cc': True, 'mode': 'press', 'profile': 'dry'}]},
    {'bindings': [{'cc': 120, 'mode': 'press', 'profile': 'dry'}]},
    {'bindings': [{'cc': 1, 'mode': 'press', 'profile': 'dry', 'hold_ms': 500}]},
    {'bindings': [{'cc': 1, 'mode': 'momentary', 'profile': 'dry', 'long_press': 'lead'}]},
    {'bindings': [{'cc': 1, 'mode': 'press', 'profile': 'dry'}] * 2},
    {'bindings': [{'cc': 1, 'mode': 'momentary', 'profile': 'dry'},
                  {'cc': 2, 'mode': 'press', 'profile': 'wash'}]},
    {'bindings': [{'cc': 1, 'mode': 'expression', 'targets': []}]},
    {'output_cc': 79}, {'save': True},
])
def test_bad_unselected_binding_rejects_whole_file_before_midi(rig, tmp_path, bad):
    dev, pedal, _ = rig
    path = tmp_path / 'invalid.json'
    path.write_text(json.dumps({**json.loads(STOMPS.read_text()), **bad}))
    with pytest.raises(ValueError):
        performance.apply_performance(dev, path, 'dry')
    assert not pedal.received and not pedal.writes


@pytest.mark.parametrize('extra', [
    {'dly': {'knobs': {'subd': 2}}}, {'dly': {'knobs': {'4': 1}}},
    {'dly': {'model': 2}}, {'dly': {'on': 1}}, {'dly': {'knobs': {'echo': -1}}},
    {'dly': {'on': False, 'knobs': {'echo': 5}}}, {'amp': {'knobs': {'gain': 101}}},
    {'dly': {'on': True}, 'delay': {'on': False}}, {'mod': {'cc': 79}},
    {'eq': {'on': True}}, {'amp': {'knobs': {'gain': 20, '1': 40}}},
])
def test_unused_profile_fails_before_edits(rig, tmp_path, extra):
    dev, pedal, _ = rig
    config = json.loads(STOMPS.read_text())
    config['profiles']['extra'] = extra
    path = tmp_path / 'extra.json'
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError):
        performance.apply_performance(dev, path, 'wide')
    assert not pedal.received and not pedal.writes


@pytest.mark.parametrize('case', ['too_many', 'duplicate', 'selector', 'outside', 'conflict'])
def test_all_expression_targets_checked_before_edits(rig, tmp_path, case):
    dev, pedal, _ = rig
    config = json.loads(EXPRESSION.read_text())
    targets = config['bindings'][0]['targets']
    if case == 'too_many':
        targets.append({'block': 'amp', 'knob': 'bass', 'min': 10, 'max': 20})
    elif case == 'duplicate':
        targets[-1] = dict(targets[0], knob='1')
    elif case == 'selector':
        targets[-1] = dict(targets[1], knob='subd')
    elif case == 'outside':
        targets[-1]['min'] = False
    else:
        config['bindings'].append({'cc': 80, 'mode': 'press', 'profile': 'middle'})
    path = tmp_path / 'extra.json'
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError):
        performance.apply_performance(dev, path, 'middle')
    assert not pedal.received and not pedal.writes


def test_single_application_preserves_models_and_skips_identical_controls(rig):
    dev, pedal, _ = rig
    result = performance.apply_performance(dev, STOMPS, 'dry')
    assert result['verified'] and not result['saved'] and result['verified_writes'] == 2
    assert pedal.writes == [(7, 65), (8, 65)]
    assert performance.apply_performance(dev, STOMPS, 'dry')['verified_writes'] == 0
    with pytest.raises(RuntimeError, match='bypassed'):
        performance.apply_performance(dev, EXPRESSION, 'middle')
    assert pedal.writes == [(7, 65), (8, 65)]
    performance.apply_performance(dev, STOMPS, 'wide')
    assert pedal.writes[2:] == [(7, 1), (55, 28), (8, 1), (64, 24)]


@pytest.mark.parametrize('fault', ['firmware', 'program', 'scene', 'model', 'map', 'knob'])
def test_position_map_and_control_guards(rig, fault):
    dev, pedal, _ = rig
    if fault == 'firmware':
        dev.identity['firmware'] = 'v5.0.2'
    elif fault == 'program':
        pedal.part[5] = 1
    elif fault == 'scene':
        pedal.scene = 1
    elif fault == 'model':
        pedal.edit({3: 1})
    elif fault == 'map':
        dev.map['blocks']['amp']['knob_ccs'][0] = 79
    else:
        pedal.edit({73: 127})
    with pytest.raises((ValueError, RuntimeError)):
        performance.apply_performance(dev, STOMPS, 'wide')
    assert not pedal.writes


def test_bad_readback_and_position_drift_prevent_followup_edits(rig):
    dev, pedal, _ = rig
    pedal.on_send = lambda: pedal.edit({7: 1})
    with pytest.raises(RuntimeError, match='readback'):
        performance.apply_performance(dev, STOMPS, 'dry')
    pedal.on_send = lambda: setattr(pedal, 'scene', 1)
    with pytest.raises(RuntimeError, match='scene'):
        performance.apply_performance(dev, STOMPS, 'dry')
    assert pedal.writes == [(7, 65)] * 2


def test_held_switches_restore_on_release_or_timeout(rig):
    _, pedal, board = rig
    pedal.edit({1: 65, 6: 65})
    before = pedal.part.copy()
    result = listen(rig, [(0, cc(81)), (.05, cc(81)), (.1, cc(81, 0)), (.16, cc(81))])
    assert pedal.writes == [(1, 1), (6, 1), (6, 65), (1, 65)] * 2
    assert result['held'] == 0 and result['verified_writes'] == 8
    assert pedal.part == before and board.closed


def test_pending_release_recovers_even_when_send_times_out(rig):
    _, pedal, board = rig
    pedal.edit({1: 65, 6: 65})

    def interrupt():
        if len(pedal.writes) == 2:
            raise TimeoutError('lost reply')

    pedal.on_send = interrupt
    with pytest.raises(TimeoutError, match='lost reply'):
        listen(rig, [(0, cc(81))])
    assert pedal.writes == [(1, 1), (6, 1), (6, 65), (1, 65)]
    assert board.closed


@pytest.mark.parametrize('change', ['program', 'model', 'manual'])
def test_no_unsafe_release_after_unrelated_edits(rig, tmp_path, change):
    _, pedal, board = rig
    config = json.loads(STOMPS.read_text())
    config['bindings'] = [{'cc': 81, 'mode': 'momentary', 'profile': 'wide'}]
    source = tmp_path / 'momentary.json'
    source.write_text(json.dumps(config))

    def interfere():
        if change == 'program':
            pedal.part[5] = 0
        elif change == 'model':
            pedal.edit({7: 2})
        else:
            pedal.edit({63: 72})

    with pytest.raises(RuntimeError, match='scene|model|externally'):
        listen(rig, [(0, cc(81)), (.1, interfere), (.2, cc(81, 0))], source)
    assert pedal.writes == [(55, 28), (64, 24)] and board.closed


def test_expression_coalesces_bursts_filters_non_cc_and_scales_both_directions(rig):
    _, pedal, _ = rig
    events = [(0, mido.Message('program_change', program=4)), (0, cc(11, 127, 2)), (0, cc(81)),
              (.01, cc(11, 0)), (.02, cc(11, 10)), (.03, cc(11, 47)), (.04, cc(11, 127)),
              (.25, cc(11, 64)), (.5, cc(11, 64))]
    result = listen(rig, events, EXPRESSION)
    assert result['coalesced'] == 2
    assert pedal.writes == [(24, 20), (55, 40), (64, 15), (24, 50), (55, 16), (64, 35),
                            (24, 35), (55, 28), (64, 25)]


def test_long_press_does_not_trigger_short_action_or_advance_latch(rig):
    _, pedal, _ = rig
    listen(rig, [(.01, cc(80)), (.75, cc(80, 0)), (.8, cc(80)), (.81, cc(80, 0)),
                 (.85, cc(80)), (.88, cc(80, 0)), (.91, cc(82)), (.95, cc(83))])
    assert pedal.writes == [(55, 44), (64, 42), (55, 28), (64, 24), (7, 65), (8, 65),
                            (24, 30), (2, 65), (24, 45), (2, 1)]


def test_reject_feedback_duration_and_queue_overflow(rig):
    dev, pedal, board = rig
    for name in ('Other', 'MG-30', 'External', ''):
        with pytest.raises(ValueError):
            performance.listen_performance(dev, STOMPS, name, 1)
    for seconds in (False, 0, 3601, float('nan')):
        with pytest.raises(ValueError):
            performance.listen_performance(dev, STOMPS, PORT, seconds)
    with pytest.raises(RuntimeError, match='overflow'):
        listen(rig, [(0, cc(82, 127 if i % 2 == 0 else 0)) for i in range(66)])
    assert not pedal.writes and board.closed


def test_bypass_during_expression_stops_before_next_knob(rig):
    _, pedal, board = rig
    pedal.on_send = lambda: pedal.edit({7: 65})
    with pytest.raises(RuntimeError, match='readback'):
        listen(rig, [(0, cc(11, 0))], EXPRESSION)
    assert pedal.writes == [(24, 20)] and board.closed


def test_recover_knobs_before_reapplying_bypass_on_interruption(rig, tmp_path):
    _, pedal, board = rig
    pedal.edit({7: 65, 8: 65})
    old = pedal.part.copy()
    config = json.loads(STOMPS.read_text())
    config['bindings'] = [{'cc': 81, 'mode': 'momentary', 'profile': 'wide'}]
    source = tmp_path / 'hold.json'
    source.write_text(json.dumps(config))

    def stop():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        listen(rig, [(0, cc(81)), (.1, stop)], source)
    assert pedal.part == old and board.closed
    assert pedal.writes[-4:] == [(64, 50), (8, 65), (55, 50), (7, 65)]


def test_short_press_during_slow_edits_is_timed_from_input_edges(rig):
    _, pedal, board = rig

    def slow():
        if len(pedal.writes) == 1:
            board.sleep(.75)

    pedal.on_send = slow
    listen(rig, [(0, cc(82)), (.02, cc(80)), (.12, cc(80, 0))])
    assert pedal.writes == [(24, 30), (2, 65), (55, 28), (64, 24)]


def test_explicit_foreground_only_profile_and_duplicate_json_fields(rig, tmp_path):
    dev, pedal, _ = rig
    config = json.loads(EXPRESSION.read_text())
    del config['bindings']
    source = tmp_path / 'solo.json'
    source.write_text(json.dumps(config))
    with pytest.raises(ValueError, match='binding'):
        performance.listen_performance(dev, source, PORT, 1)
    with pytest.raises(ValueError, match='Unknown profile'):
        performance.apply_performance(dev, source, 'missing')
    source.write_text('{"scene":0, ' + json.dumps(config)[1:])
    with pytest.raises(ValueError, match='Duplicate'):
        performance.apply_performance(dev, source, 'middle')
    assert not pedal.received and not pedal.writes


def _export(path, *, field=0, values=None, program=24):
    parts = []
    for i in range(3):
        part = json.loads(CURRENT.with_name(f'current{i}.json').read_text())
        part[5] = program
        if field == i and values:
            part = P.set_slots(part, values)
        parts.append(part)
    record = {'identity': {'model': 'MG-30', 'firmware': 'v6.0.5'}, 'parts': parts, 'scene_field': field,
              'decoded': [{'name': 'ignored'}]}
    path.write_text(json.dumps(record))
    return path


def test_generate_original_and_wet_dry_from_one_export_with_real_model_guards(rig, tmp_path):
    dev, pedal, _ = rig
    pedal.edit({7: 65})
    before = _export(tmp_path / 'current.json', values={7: 65})
    data = before.read_bytes()
    target = tmp_path / 'live.json'
    result = performance.build_performance(dev, before, target)
    assert result['output'] == str(target) and result['complete'] and not result['omitted']
    assert target.stat().st_mode & 0o077 == 0 and not pedal.received
    preview = performance.preview_performance(dev, target)
    assert result['preview'] == preview
    assert preview['models'] == {'dly': 'Analog Delay', 'rvb': 'Room'}
    assert preview['profiles']['original'] == {'dly.on': False, 'rvb.on': True}
    assert [b['cc'] for b in preview['bindings']] == [80, 81]
    for name in ('dry', 'wet', 'original'):
        assert performance.apply_performance(dev, target, name)['verified']
    assert pedal.writes == [(8, 65), (7, 1), (8, 1), (7, 65)]
    for existing in (target, before):
        with pytest.raises(FileExistsError):
            performance.build_performance(dev, before, existing)
    assert before.read_bytes() == data


def test_ab_builder_uses_active_part_only_and_reports_unsuitable_differences(rig, tmp_path):
    dev, pedal, _ = rig
    pedal.scene = 2
    before = _export(tmp_path / 'before.json', field=2)
    after = _export(tmp_path / 'after.json', field=2, values={
        28: 54, 7: 65, 63: 20, 58: 2, 73: 22, 76: 63, 31: 110, **P.name_slots('Updated')})
    record = json.loads(after.read_text())
    record['parts'][0] = P.set_slots(record['parts'][0], {28: 90})
    record['parts'][2][-1] ^= 1
    after.write_text(json.dumps(record))
    target = tmp_path / 'ab.json'
    result = performance.build_performance(dev, before, target, after)
    assert not result['complete'] and not pedal.received
    omitted = {entry['control'] for entry in result['omitted']}
    assert {'part 0', 'name', 'ir', 'dly.echo', 'mod.subd', 'unmapped_payload_offsets', 'amp.middle'} <= omitted
    preview = result['preview']
    assert preview['scene'] == 2 and preview == performance.preview_performance(dev, target)
    assert preview['profiles'] == {
        'A': {'amp.gain': 42, 'dly.on': True, 'rvb.level': 50},
        'B': {'amp.gain': 54, 'dly.on': False, 'rvb.level': 22},
    }
    for profile in ('B', 'A'):
        performance.apply_performance(dev, target, profile)
    assert pedal.writes == [(24, 54), (7, 65), (64, 22), (24, 42), (7, 1), (64, 50)]


def test_builder_legacy_scene_and_eight_control_limit(rig, tmp_path):
    dev, pedal, _ = rig
    first = _export(tmp_path / 'old.json')
    second = _export(tmp_path / 'new.json', values={**dict.fromkeys(range(28, 36), 25), 73: 20})
    source = json.loads(first.read_text())
    del source['scene_field']
    first.write_text(json.dumps(source))
    target = tmp_path / 'ab.json'
    with pytest.raises(ValueError, match='scene_field'):
        performance.build_performance(dev, first, target, second)
    with pytest.raises(ValueError, match='scene'):
        performance.build_performance(dev, first, target, second, scene=1)
    result = performance.build_performance(dev, first, target, second, scene=0)
    assert len(result['preview']['profiles']['A']) == 8
    assert result['omitted'] == [{'control': 'rvb.level', 'reason': 'Eight-edit profile limit'}]
    assert not pedal.received


@pytest.mark.parametrize('bad', [
    'same', 'model', 'scene', 'identity', 'program', 'stored', 'missing', 'boolean', 'selector_only',
])
def test_builder_fails_closed_for_incompatible_sources(rig, tmp_path, bad):
    dev, pedal, _ = rig
    first = _export(tmp_path / 'first.json')
    second = _export(tmp_path / 'second.json', values={28: 55})
    record = json.loads(second.read_text())
    if bad == 'same':
        record = json.loads(first.read_text())
    elif bad == 'selector_only':
        record = json.loads(first.read_text())
        record['parts'][0] = P.set_slots(record['parts'][0], {65: 4})
    elif bad == 'identity':
        record['identity']['model'] = 'MG-30 MKII'
    elif bad == 'model':
        record['parts'][0] = P.set_slots(record['parts'][0], {7: 2})
    elif bad == 'scene':
        record['scene_field'] = 1
    elif bad == 'boolean':
        record['scene_field'] = False
    elif bad == 'missing':
        record['parts'].pop()
    else:
        for part in record['parts']:
            if bad == 'program':
                part[5] = 127
            else:
                part[3] = P.CMD_PRESET
    second.write_text(json.dumps(record))
    target = tmp_path / 'failed.json'
    with pytest.raises(ValueError):
        performance.build_performance(dev, first, target, second)
    assert not target.exists() and not pedal.received


def test_guarded_editor_requires_matching_prior_controls_and_values(rig):
    dev, pedal, _ = rig
    args = (dev, '07A', 0, {'amp': 16}, {'amp': {'knobs': {'gain': 23}}})
    with pytest.raises(ValueError, match='exactly'):
        performance.apply_guarded_edits(*args, expected={'amp': {'knobs': {'bass': 42}}})
    with pytest.raises(RuntimeError, match='externally'):
        performance.apply_guarded_edits(*args, expected={'amp': {'knobs': {'gain': 12}}})
    assert not pedal.writes
    result = performance.apply_guarded_edits(*args, expected={'amp': {'knobs': {'gain': 42}}})
    assert result['verified'] and pedal.writes == [(24, 23)]


def test_builder_rejects_checkout_and_redirected_output(tmp_path):
    checkout = tmp_path / 'project'
    (checkout / 'src' / 'nux_mg30_mcp').mkdir(parents=True)
    (checkout / 'pyproject.toml').touch()
    redirected = tmp_path / 'redirect'
    redirected.symlink_to(checkout, target_is_directory=True)
    source = _export(tmp_path / 'first.json')
    for folder in (checkout, redirected):
        target = folder / 'performance.json'
        with pytest.raises(ValueError, match='checkout'):
            performance.build_performance(MG30(), source, target)
        assert not target.exists()


@pytest.mark.parametrize('change', ['program', 'scene', 'model'])
def test_failed_cc_readback_keeps_observed_drift_even_if_position_returns(rig, monkeypatch, change):
    _, pedal, board = rig
    pedal.edit({1: 65, 6: 65})
    query = pedal.query
    transient = True

    def after_send():
        if change == 'program':
            pedal.part[5] = 0
        if change == 'scene':
            pedal.scene = 1

    def read(data, predicate):
        nonlocal transient
        reply = query(data, predicate)
        if transient and pedal.writes and data[3] == P.CMD_CURRENT:
            transient = False
            # A different sound was observed during MG30.cc's internal sync.
            # A later refresh would once again match the original guards.
            pedal.part[5], pedal.scene = 24, 0
            pedal.on_send = None
            return P.set_slots(reply, {1: 65, 3: 1 if change == 'model' else 16})
        return reply

    pedal.on_send = after_send
    monkeypatch.setattr(pedal, 'query', read)
    with pytest.raises(RuntimeError, match='recovery incomplete.*(model|scene)'):
        listen(rig, [(0, cc(81))])
    assert not transient and board.closed
    assert pedal.writes == [(1, 1)]


@pytest.mark.parametrize('drift', [False, True])
def test_timeout_during_next_action_only_recovers_held_edits_if_guards_stayed_safe(rig, monkeypatch, drift):
    _, pedal, board = rig
    pedal.edit({1: 65, 6: 65})
    query = pedal.query
    fail = False

    def interrupt_next_read():
        nonlocal fail
        fail = True
        if drift:
            pedal.scene = 2

    def read(data, predicate):
        nonlocal fail
        if fail and data[3] == P.CMD_CURRENT:
            fail = False
            pedal.scene = 0
            raise TimeoutError('Lost buffer reply')
        return query(data, predicate)

    monkeypatch.setattr(pedal, 'query', read)
    error = RuntimeError if drift else TimeoutError
    with pytest.raises(error, match='recovery incomplete.*scene' if drift else 'Lost buffer reply'):
        listen(rig, [(0, cc(81)), (.1, interrupt_next_read), (.2, cc(82))])
    assert board.closed
    assert pedal.writes == [(1, 1), (6, 1)] + ([] if drift else [(6, 65), (1, 65)])
