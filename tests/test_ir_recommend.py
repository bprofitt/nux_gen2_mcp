"""Private library, deterministic synthetic transfers, no recorded music."""
import json
import sqlite3

import numpy as np
import pytest
import soundfile as sf

from nux_mg30_mcp import ir_catalogue
from nux_mg30_mcp.ir_audition import audition_irs, reveal_irs
from nux_mg30_mcp.ir_catalogue import index_irs, rate_ir
from nux_mg30_mcp.ir_recommend import recommend_irs

RATE = 48000


def wav(path, samples, rate=RATE):
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, np.asarray(samples, dtype='float32'), rate, subtype='FLOAT')
    return path


@pytest.fixture
def library(tmp_path, monkeypatch):
    folder = tmp_path / 'cabs'
    monkeypatch.setenv('MG30_IR_LIBRARY', str(folder))
    monkeypatch.setenv('MG30_DATA_DIR', str(tmp_path / 'data'))
    dark = wav(folder / '4x12 V30' / 'SM-57 Edge.WAV', np.ones(10) / 10)
    flat = wav(folder / 'Flat.wav', [0.5])
    bright = wav(folder / '2x12' / 'Ribbon.wav', [1., -0.97])
    return dark, flat, bright


def test_index_refresh_change_delete_duplicate_and_errors(library, tmp_path, monkeypatch):
    dark, flat, bright = library
    folder = flat.parent
    wav(folder / 'other.wav', [.25])
    (folder / 'bad.wav').write_text('broken')
    wav(folder / 'silent.wav', [0, 0])
    (folder / 'escape.wav').symlink_to(wav(tmp_path / 'other.wav', [0.1, 0.1]))
    report = index_irs()
    assert report['scanned'] == 6 and report['skipped'] == 2 and report['distinct_audio'] == 3
    assert report['measured'] == 4 and len(report['examples_skipped']) == 2
    assert not (tmp_path / 'data' / 'ir-catalogue-v1.sqlite3').stat().st_mode & 0o077
    assert index_irs()['cached'] == 4
    assert index_irs(True)['measured'] == 4
    original = dark.read_bytes()
    bright.unlink()
    wav(flat, [0.1, 0.1, 0.2])
    report = index_irs()
    assert (report['cached'], report['measured'], report['removed']) == (2, 1, 1)
    assert dark.read_bytes() == original
    assert index_irs()['measured'] == 0


def test_rank_filename_traits_and_distinct_responses(library):
    dark, flat, bright = library
    wav(flat.parent / 'copy.wav', [1.])
    result = recommend_irs('4×12 V-30 SM 57 warm G12H')
    best = result['candidates'][0]
    assert len(result['candidates']) == 3
    assert best['path'] == str(dark) and best['matched_terms'] == ['4x12', 'v30', 'sm57']
    assert best['relative_db']['top'] < 0 and result['unmatched_terms'] == ['g12h']
    assert recommend_irs('bright')['candidates'][0]['path'] == str(bright)
    assert recommend_irs('less bright')['candidates'][0]['path'] == str(dark)
    assert recommend_irs('avoid ribbon')['candidates'][-1]['path'] == str(bright)
    for path in library:
        best = recommend_irs(like=path)['candidates'][0]
        assert best['shape_error_db'] == pytest.approx(0, abs=.001)


def test_ratings_follow_audio_but_stay_in_context(library):
    dark, flat, bright = library
    song = 'Bridge humbucker'
    before = dark.read_bytes()
    key = rate_ir(dark, 5, song)['audio_id']
    moved = dark.rename(flat.parent / 'Moved.wav')
    assert recommend_irs(context=song.upper())['candidates'][0]['path'] == str(moved)
    assert all(not c['stars'] for c in recommend_irs()['candidates'])
    assert rate_ir(moved, 0, song, key)['stars'] is None
    assert moved.read_bytes() == before
    assert all(not c['stars'] for c in recommend_irs(context=song)['candidates'])
    with pytest.raises(ValueError, match='changed'):
        rate_ir(bright, 1, song, key)
    with pytest.raises(ValueError):
        rate_ir(flat, True)
    with pytest.raises(ValueError):
        rate_ir(flat, 5, 'x\ny')
    with pytest.raises(ValueError):
        rate_ir(wav(flat.parent.parent / 'outside.wav', [1]), 5)


def test_pre_cab_fit_recovers_known_transfer_from_noisy_take(tmp_path, library):
    dark, flat, bright = library
    # Noise with a flat power spectrum makes ground truth predictable.
    take = np.random.default_rng(952).normal(0, .04, 2 * RATE)
    source = wav(tmp_path / 'source.wav', take)
    for i, correct in enumerate(library):
        taps = sf.read(correct)[0]
        ref = wav(tmp_path / f'ref-{i}.wav', .25 * np.convolve(take, taps)[:len(take)])
        result = recommend_irs(reference=ref, start=0, end=2, pre_cab=source, take_start=0, take_end=2)
        assert result['mode'] == 'reference_and_pre_cab'
        assert result['candidates'][0]['path'] == str(correct)
        assert result['candidates'][0]['shape_error_db'] < .5
        assert result['candidates'][-1]['shape_error_db'] > 2
        json.dumps(result, allow_nan=False)
    single = recommend_irs(reference=ref, start='00:00', end='00:02')
    assert single['mode'] == 'reference_only'
    assert all(c['shape_error_db'] is None for c in single['candidates'])
    assert 'weak presence' in single['notes'][-1]


@pytest.mark.parametrize('bad', [
    {'query': 0}, {'limit': 0}, {'limit': True}, {'pre_cab': 'dry.wav'},
    {'start': '00:01'}, {'reference': 'clip.wav', 'start': 0},
    {'like': 'a.wav', 'reference': 'b.wav'}, {'reference': 'https://youtu.be/example', 'start': 1, 'end': 5},
])
def test_bad_arguments_rejected_before_index(monkeypatch, bad):
    monkeypatch.setattr(ir_catalogue, 'discover', lambda: pytest.fail('Scanned library too early'))
    with pytest.raises(ValueError):
        recommend_irs(**bad)


def test_db_cannot_replace_another_file(library, tmp_path):
    directory = tmp_path / 'data'
    directory.mkdir()
    path = directory / 'ir-catalogue-v1.sqlite3'
    other = tmp_path / 'other.db'
    with sqlite3.connect(other) as conn:
        conn.execute('CREATE TABLE unrelated (id INTEGER)')
    other.chmod(0o600)
    original = other.read_bytes()
    path.symlink_to(other)
    with pytest.raises(OSError):
        index_irs()
    path.unlink()
    other.rename(path)
    with pytest.raises(ValueError, match='identity'):
        index_irs()
    assert path.read_bytes() == original


def test_renders_blind_level_matched_take_and_validates_reveal(tmp_path, library):
    source = wav(tmp_path / 'guitar.wav', np.random.default_rng(11).normal(0, .05, 44100), rate=44100)
    original = source.read_bytes()
    output = tmp_path / 'audition'
    result = audition_irs(source, 0, 1, list(library), output)
    assert result['files'] == ['A.wav', 'B.wav', 'C.wav']
    assert not result['saved_to_pedal']
    assert source.read_bytes() == original
    assert not output.stat().st_mode & 0o077
    assert not any(c.name in json.dumps(result) for c in library)
    for name in result['files']:
        audio, rate = sf.read(output / name)
        assert not (output / name).stat().st_mode & 0o077
        assert rate == RATE and len(audio) == RATE + 2047
        assert np.max(np.abs(audio)) <= 10**(-3/20) + 1e-6
        assert 10*np.log10(np.mean(audio**2)) == pytest.approx(result['rms_dbfs'], abs=.001)
    assert {row['path'] for row in reveal_irs(output).values()} == {str(path) for path in library}
    with pytest.raises(FileExistsError):
        audition_irs(source, 0, 1, list(library), output)
    wav(library[0], [1])
    with pytest.raises(ValueError, match='changed'):
        reveal_irs(output)


def test_audition_rejects_bad_sources_and_outputs(tmp_path, library):
    dark, flat, bright = library
    output = tmp_path / 'out'
    source = wav(tmp_path / 'take.wav', np.zeros(RATE))
    for cabinets in ([dark], [flat, flat], [dark, source], [dark, flat]):
        with pytest.raises(ValueError):
            audition_irs(source, 0, 1, cabinets, output)
        assert not output.exists()
    with pytest.raises(ValueError, match='outside'):
        audition_irs(source, 0, 1, list(library), flat.parent / 'bad')


def test_blend_timing_weights_polarity_and_exclusive_output(library):
    from nux_mg30_mcp.ir_blend import blend_irs

    dark, flat, bright = library
    folder = flat.parent
    late = wav(folder / 'late.wav', [0., 0., 1.])
    originals = [p.read_bytes() for p in (late, flat)]
    original = blend_irs(flat, late, 'pair.wav', 25, align='original')
    output = folder / 'converted' / 'blends' / 'pair.wav'
    assert original['output'] == str(output) and output.stat().st_mode & 0o077 == 0
    data, rate = sf.read(output)
    assert rate == 48000 and len(data) == 2048
    assert data[:3] == pytest.approx([.9, 0, .3])
    assert [p.read_bytes() for p in (late, flat)] == originals
    aligned = blend_irs(late, flat, 'aligned.wav')
    assert aligned['delay_samples'] == [0, 2]
    assert sf.read(aligned['output'])[0][:3] == pytest.approx([0, 0, .9])
    with pytest.raises(FileExistsError):
        blend_irs(flat, late, 'pair.wav')
    with pytest.raises(ValueError, match='cancellation'):
        blend_irs(flat, late, 'null.wav', invert_second=True)
    assert not (output.parent / 'null.wav').exists()
    assert index_irs()['usable'] == 6


def test_blend_guards(library, tmp_path):
    from nux_mg30_mcp.ir_blend import blend_irs

    dark, flat, bright = library
    for name in ('../outside.wav', '/outside.wav', 'bad.json', 'one/two.wav'):
        with pytest.raises(ValueError):
            blend_irs(flat, bright, name)
    for pct in (-1, 0, 100, True, float('nan')):
        with pytest.raises(ValueError):
            blend_irs(flat, bright, 'x.wav', pct)
    with pytest.raises(ValueError, match='different'):
        blend_irs(flat, flat, 'x.wav')
    late = wav(flat.parent / 'late.wav', [0.] * 2047 + [1.])
    with pytest.raises(ValueError, match='trims'):
        blend_irs(dark, late, 'x.wav')
    (flat.parent / 'converted').symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match='linked'):
        blend_irs(flat, bright, 'x.wav')
    assert not (tmp_path / 'blends').exists()


def test_corrupt_rows_are_remeasured_from_real_sources(library, tmp_path):
    index_irs()
    with sqlite3.connect(tmp_path / 'data' / 'ir-catalogue-v1.sqlite3') as conn:
        for path, bad in zip(library, ('[broken', '{"path":"forged"}', '{"bands_db":[]}' )):
            conn.execute('UPDATE measurements SET features=? WHERE path=?',
                         (bad, str(path.relative_to(tmp_path / 'cabs'))))
    report = recommend_irs()
    assert report['library']['measured'] == len(library)
    assert {row['path'] for row in report['candidates']} == {str(path) for path in library}


def test_blind_label_swap_is_detected(library, tmp_path):
    take = wav(tmp_path / 'take.wav', np.random.default_rng(42).normal(0, .05, RATE))
    directory = tmp_path / 'blind'
    audition_irs(take, 0, 1, list(library), directory)
    (directory / 'A.wav').write_bytes((directory / 'B.wav').read_bytes())
    with pytest.raises(ValueError, match='render'):
        reveal_irs(directory)


def test_coordinated_exclusions_and_mono_cancel(library, tmp_path):
    report = recommend_irs('no SM57 or V30')
    assert report['unmatched_terms'] == []
    assert report['candidates'][-1]['avoided_terms_present'] == ['sm57', 'v30']
    samples = np.random.default_rng(777).normal(0, .06, RATE)
    take = wav(tmp_path / 'phase.wav', np.column_stack((samples, -samples)))
    with pytest.raises(ValueError, match='silent'):
        recommend_irs(reference=take, start=0, end=1, pre_cab=take, take_start=0, take_end=1)


def test_unrelated_empty_db_and_private_checkout_protected(library, tmp_path):
    directory = tmp_path / 'data'
    directory.mkdir()
    path = directory / 'ir-catalogue-v1.sqlite3'
    path.touch(mode=0o600)
    with pytest.raises(ValueError, match='identity'):
        index_irs()
    assert path.stat().st_size == 0
    repo = tmp_path / 'repo'
    (repo / 'src' / 'nux_mg30_mcp').mkdir(parents=True)
    (repo / 'pyproject.toml').touch()
    with pytest.raises(ValueError, match='checkout'):
        audition_irs('unused', 0, 1, list(library), repo / 'blind')
    assert not (repo / 'blind').exists()


def test_match_tone_shuffles_only_takes_and_keeps_best_private(tmp_path, library):
    from nux_mg30_mcp.ir_recommend import match_tone

    noise = np.random.default_rng(23).normal(0, .05, RATE)
    take = wav(tmp_path / 'take.wav', noise)
    reference = wav(tmp_path / 'reference.wav', np.convolve(noise, [1., -.97])[:RATE])
    dest = tmp_path / 'choices'
    result = match_tone(reference, 'https://youtu.be/example?t=0s', 1, take, 0, 1, dest, count=2)
    assert result['blind'] and len(result['files']) == 2 and result['distinct_audio'] == 3
    assert not any(c.name in json.dumps(result) for c in library)
    assert str(library[2]) in {row['path'] for row in reveal_irs(dest).values()}
    assert 'candidates' not in result and not result['saved_to_pedal']


def test_shortlist_prefers_distinct_nearby_scores_only():
    from nux_mg30_mcp.ir_recommend import _shortlist

    first = {'score': 5, 'bands_db': [0]*7}
    near = {'score': 4.9, 'bands_db': [-.1]*7}
    different = {'score': 3, 'bands_db': [0, -8, 0, 0, 0, 0, 0]}
    assert _shortlist([first, near, different], 2) == [first, different]
    different['score'] = 1
    assert _shortlist([first, near, different], 2) == [first, near]


def test_match_tone_checks_count_sources_and_replacement(tmp_path, library, monkeypatch):
    from nux_mg30_mcp import ir_recommend

    source = wav(tmp_path / 'take.wav', np.random.default_rng(18).normal(0, .05, RATE))
    dest = tmp_path / 'out'
    args = (source, 0, 1, dest)
    with pytest.raises(ValueError, match='two to five'):
        ir_recommend.match_tone(source, 0, 1, *args, count=True)
    with pytest.raises(ValueError, match='outside'):
        ir_recommend.match_tone(library[0], 0, 1, *args)
    old = ir_recommend.recommend_irs

    def change(*a, **k):
        result = old(*a, **k)
        wav(library[0], [1., .9])
        return result

    monkeypatch.setattr(ir_recommend, 'recommend_irs', change)
    with pytest.raises(ValueError, match='changed'):
        ir_recommend.match_tone(source, 0, 1, *args)
    assert not dest.exists()
    library[1].unlink()
    library[2].unlink()
    with pytest.raises(ValueError, match='two distinct'):
        ir_recommend.match_tone(source, 0, 1, *args)
