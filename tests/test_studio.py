"""Deterministic acoustic tests on synthetic signals. No musical recordings or hardware."""
import asyncio
import json
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from nux_mg30_mcp import cli, server, studio

RATE = studio.RATE


@pytest.fixture
def pair(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.MG30, 'connect', lambda *args: pytest.fail('Unexpected MIDI connection'))
    monkeypatch.setenv('MG30_IR_LIBRARY', str(tmp_path / 'cabs'))
    (tmp_path / 'cabs').mkdir()
    take = tmp_path / 'playing.wav'
    goal = tmp_path / 'goal.flac'
    noise = np.random.default_rng(16).normal(0, .03, RATE)
    sf.write(take, noise, RATE, subtype='PCM_24')
    sf.write(goal, studio._equalize(noise, {'body': 4, 'air': -4}), RATE, subtype='PCM_24')
    return take, goal, tmp_path / 'comparison'


def test_local_match_recovers_known_filter_response_and_keeps_source(pair):
    take, goal, folder = pair
    originals = [p.read_bytes() for p in (goal, take)]
    data = studio.refine_tone(goal, 0, 1, take, 0, 1, folder)
    assert data['best']['distance'] < data['baseline']['distance'] * .25
    assert data['improvement'] > .8 and data['trial_count'] <= 31
    assert data['best']['settings']['body'] > 0 and data['best']['settings']['air'] < 0
    assert originals == [p.read_bytes() for p in (goal, take)]
    report = json.loads((folder / 'session.json').read_text())
    assert len(report['trials']) == report['trial_count']
    assert all(not p.stat().st_mode & 0o077 for p in folder.iterdir())
    page = (folder / 'listen.html').read_text()
    assert '<audio' in page and 'https:' not in page and 'goal.flac' not in page
    assert not data['saved_to_pedal']
    before, after = [sf.read(folder / p)[0] for p in ('before.wav', 'after.wav')]
    assert np.mean(before**2) == pytest.approx(np.mean(after**2), abs=1e-7)
    assert max(np.max(abs(before)), np.max(abs(after))) <= 10**(-3/20) + 1e-6
    with pytest.raises(FileExistsError):
        studio.refine_tone(goal, 0, 1, take, 0, 1, folder)


def test_refine_no_adjustments_for_same_signal(pair):
    take, _, folder = pair
    result = studio.refine_tone(take, 0, 1, take, 0, 1, folder, rounds=1)
    assert result['improvement'] == 0
    assert (folder / 'before.wav').read_bytes() == (folder / 'after.wav').read_bytes()


def test_refuse_sparse_ref_and_unsafe_outputs(pair):
    take, other, folder = pair
    sf.write(other, .2*np.sin(np.arange(RATE)*2*np.pi*440/RATE), RATE)
    with pytest.raises(ValueError, match='broader'):
        studio.refine_tone(other, 0, 1, take, 0, 1, folder)
    with pytest.raises(ValueError, match='outside'):
        studio.refine_tone(take, 0, 1, take, 0, 1, folder.parent / 'cabs' / 'listen')
    with pytest.raises(ValueError, match='rounds'):
        studio.refine_tone(take, 0, 1, take, 0, 1, folder, True)
    sf.write(other, np.ones(RATE), RATE)
    with pytest.raises(ValueError, match='clipping'):
        studio.take48(other, 0, 1)
    assert not folder.exists()


@pytest.mark.parametrize('rate', [44100, 48000, 96000])
def test_dual_amp_aligns_delayed_return(pair, rate):
    take, goal, folder = pair
    samples = np.random.default_rng(102).normal(0, .04, rate)
    sf.write(take, samples, rate)
    sf.write(goal, np.pad(samples, (rate//100, 0))[:rate], rate)
    result = studio.blend_amps(take, goal, 0, 1, folder, 30)
    assert result['first_minus_second_samples'] == -480 and result['correlation'] > .98
    for name in ('first.wav', 'second.wav', 'mix.wav'):
        info = sf.info(folder / name)
        assert info.frames == RATE-480 and info.samplerate == RATE
    a, b = [sf.read(folder / filename)[0] for filename in ('first.wav', 'second.wav')]
    assert np.corrcoef(a, b)[0, 1] > .999


def test_cancellation_and_unrelated_amps(pair):
    take, goal, folder = pair
    with pytest.raises(ValueError, match='cancellation'):
        studio.blend_amps(take, take, 0, 1, folder, invert_second=True)
    sf.write(goal, np.random.default_rng(10).normal(0, .04, RATE), RATE)
    with pytest.raises(ValueError, match='alignment'):
        studio.blend_amps(take, goal, 0, 1, folder)
    assert not folder.exists()
    assert studio.blend_amps(take, goal, 0, 1, folder, align=False)['correlation'] is None


def test_studio_cli_and_protected_actions(pair, capsys, monkeypatch):
    take, goal, folder = pair
    a, b = folder.parent / 'a.json', folder.parent / 'b.json'

    def run(*args, ok=True):
        assert cli.main([str(arg) for arg in args]) == (0 if ok else 1)
        result = capsys.readouterr()
        return json.loads(result.out or result.err)

    run('guitar-calibrate', take, 0, 1, 'A', 'neck', a)
    run('guitar-calibrate', goal, 0, 1, 'B', 'bridge', b)
    assert run('guitar-inspect', a)['pickup'] == 'neck'
    assert 'gain_db' in run('guitar-compare', a, b)
    assert run('guitar-match', take, 0, 1, a, b, folder.parent / 'match.wav')['verified']
    assert run('tone-refine', goal, 0, 1, take, 0, 1, folder, '--rounds', 1)['improvement'] > 0
    assert run('dual-amp', take, goal, 0, 1, folder.parent / 'mix')['correlation'] > .5
    assert run('ir-preferences', 'neck')['rated_audio'] == 0
    route = ['--device', 0, '--send', 1, '--receive', 1]
    assert 'Confirm' in run('reamp-run', take, 0, 1, 'output', *route, ok=False)['error']
    assert 'Confirm' in run('reamp-fit', take, 0, 1, folder.parent / 'fit', *route,
                            '--routing-confirmed', '--reference', goal, '--ref-start', 0, '--ref-end', 1,
                            '--preset', '32D', '--scene', 0, '--amp', 16, ok=False)['error']
    assert 'Confirm' in run('record-di', 'x.wav', '--device', 0, '--channel', 1, '--seconds', 1, ok=False)['error']
    from nux_mg30_mcp import usb_audio
    monkeypatch.setattr(usb_audio, 'list_devices', lambda: {'devices': []})
    assert run('audio-devices')['devices'] == []
    with pytest.raises(RuntimeError, match='Confirm'):
        server.reamp_take(str(take), 0, 1, 'x', 0, 1, 2)


def test_studio_mcp_roundtrip(pair):
    take, goal, folder = pair
    profile = folder.parent / 'bridge.json'
    config = StdioServerParameters(
        command=sys.executable, args=['-m', 'nux_mg30_mcp.server'],
        env={'PYTHONPATH': str(Path(__file__).parents[1] / 'src'), 'MG30_DEBUG_TOOLS': '0',
             'MG30_DATA_DIR': str(folder.parent / 'data'), 'MG30_IR_LIBRARY': str(folder.parent / 'cabs'),
             'OPENBLAS_NUM_THREADS': '1'})

    async def run():
        async with stdio_client(config) as (read, write), ClientSession(read, write) as client:
            await client.initialize()
            tools = {t.name for t in (await client.list_tools()).tools}
            assert {'list_audio_devices', 'capture_di', 'reamp_take', 'fit_reamp', 'refine_tone', 'blend_amps',
                    'calibrate_guitar', 'inspect_guitar', 'compare_guitars', 'match_guitar', 'history_add',
                    'history_list', 'history_diff', 'check_setlist', 'render_pedalboard', 'evaluate_preferences'} <= tools
            prompt = await client.get_prompt('reamp_workflow', arguments={'goal': 'body and bite'})
            assert 'fit_reamp' in prompt.messages[0].content.text

            async def call(name, **kwargs):
                reply = await client.call_tool(name, arguments=kwargs)
                assert not reply.isError, reply.content
                return json.loads(reply.content[0].text)

            result = await call('calibrate_guitar', source=str(take), start=0, end=1, guitar='Test',
                                pickup='Bridge', output=str(profile))
            assert result['context'] == (await call('inspect_guitar', profile=str(profile)))['context']
            report = await call('refine_tone', reference=str(goal), start='00:00', end=1, take=str(take),
                                take_start=0, take_end=1, output=str(folder), rounds=1)
            assert report['improvement'] > .8
            for flag in (False, 'true', 1):
                reply = await client.call_tool('reamp_take', arguments=dict(
                    device=0, send=1, receive=2, di=str(take), start=0, end=1, output=str(folder.parent / 'new'),
                    routing_confirmed=flag))
                assert reply.isError
                assert 'Confirm' in reply.content[0].text or 'validation error' in reply.content[0].text.lower()
    asyncio.run(asyncio.wait_for(run(), 120))


def test_local_player_switch_and_layout(pair):
    import os
    playwright = pytest.importorskip('playwright.sync_api')
    chromium = os.getenv('MG30_TEST_CHROMIUM')
    if not chromium:
        pytest.skip('Set MG30_TEST_CHROMIUM to a known Chromium binary for local UI tests')
    take, goal, folder = pair
    studio.refine_tone(goal, 0, 1, take, 0, 1, folder, 1)
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chromium)
        try:
            page = browser.new_page(viewport={'width': 1230, 'height': 850})
            errors, urls = [], []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.on('request', lambda r: urls.append(r.url))
            page.goto((folder / 'listen.html').as_uri())
            # Playwright's string-based wait_for_function requires unsafe-eval
            # in some versions. Leave the local page's CSP in force.
            audio = page.locator('audio')
            media = playwright.expect(audio)
            media.to_have_js_property('duration', 1)
            audio.evaluate('(p)=>{p.currentTime=0.35}')
            media.to_have_js_property('currentTime', .35)
            for button, name in [(1, 'after.wav'), (0, 'before.wav')]:
                page.locator('button').nth(button).click()
                media.to_have_js_property('currentSrc', (folder / name).as_uri())
                media.to_have_js_property('currentTime', .35)
            page.locator('summary').click()
            assert page.locator('tr').count() > 5
            for width in (1230, 390):
                page.set_viewport_size({'width': width, 'height': 850})
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            assert not errors and all(url.startswith('file:') for url in urls)
        finally:
            browser.close()
