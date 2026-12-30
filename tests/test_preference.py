"""Preference checks with generated filter responses and a private test library."""
import json
import math
import shutil

import pytest
import soundfile as sf

from nux_mg30_mcp import ir_recommend
from nux_mg30_mcp.ir_catalogue import rate_ir
from nux_mg30_mcp.ir_recommend import evaluate_preferences, recommend_irs

LABEL = 'Bridge DI'


@pytest.fixture
def paths(tmp_path, monkeypatch):
    folder = tmp_path / 'cabinets'
    folder.mkdir()
    monkeypatch.setenv('MG30_IR_LIBRARY', str(folder))
    monkeypatch.setenv('MG30_DATA_DIR', str(tmp_path / 'private'))
    paths = []
    for i, second in enumerate((-.98, -.96, -.94, 1., .98, .94)):
        path = folder / f'cab{i}.wav'
        sf.write(path, [1., second], 48000, subtype='FLOAT')
        paths.append(path)
    return paths


def _rate(paths, stars=(1, 2, 0, 4, 5, 0)):
    for path, value in zip(paths, stars):
        if value:
            rate_ir(path, value, LABEL)


def _rank(context=LABEL, **kwargs):
    report = recommend_irs(context=context, limit=20, **kwargs)
    return {row['path']: row for row in report['candidates']}


def _learned(row):
    return row['score_components']['learned_preference']


def test_context_specific_signed_contributions_and_explicit_priority(paths):
    _rate(paths, (1, 0, 0, 5, 0, 0))
    ranked = _rank(' bridge DI ')
    dark, bright = ranked[str(paths[5])], ranked[str(paths[2])]
    assert 0 < _learned(dark) <= 1 and -1 <= _learned(bright) < 0
    assert dark['score'] > bright['score']
    evidence = dark['preference_evidence']
    assert evidence['basis'] == 'closer_to_liked'
    assert evidence['liked']['distance_db'] < evidence['disliked']['distance_db']
    assert evidence['liked']['audio_id'] == ranked[str(paths[3])]['audio_id']
    assert evidence['disliked']['stars'] == 1
    assert all(_learned(row) == 0 for row in _rank('neck').values())
    assert all(_learned(row) == 0 for row in _rank('').values())
    for i, expected in ((0, -3), (3, 3)):
        direct = ranked[str(paths[i])]
        assert direct['score'] == expected and _learned(direct) == 0
        assert direct['preference_evidence']['basis'] == 'explicit_rating'
    rate_ir(paths[5], 3, LABEL)
    neutral = _rank()[str(paths[5])]
    assert neutral['score'] == _learned(neutral) == 0
    assert _learned(_rank(like=paths[2])[str(paths[2])]) == _learned(bright)


def test_ratings_follow_audio_not_stale_paths_or_copies(paths):
    _rate(paths, (1, 0, 0, 5, 0, 0))
    before = _rank()
    duplicate = paths[3].parent / 'Z copy.wav'
    shutil.copyfile(paths[3], duplicate)
    assert _rank() == before
    paths[3].unlink()
    copied = _rank()
    assert copied[str(duplicate)]['stars'] == 5
    assert evaluate_preferences(LABEL)['rated_audio'] == 2
    sf.write(duplicate, [1., .4], 48000, subtype='FLOAT')
    assert all(_learned(row) == 0 for row in _rank().values())
    assert _rank()[str(duplicate)]['stars'] is None
    assert evaluate_preferences(LABEL)['rated_audio'] == 1
    rate_ir(paths[0], 0, LABEL)
    report = evaluate_preferences(LABEL)
    assert report['rated_audio'] == 0 and not report['active']


def test_hold_out_matches_actually_removing_each_rating_and_all_its_copies(paths):
    _rate(paths)
    shutil.copyfile(paths[0], paths[0].parent / 'Z extra.wav')
    before = _rank()
    report = evaluate_preferences(LABEL)
    assert report['status'] == 'evaluated'
    assert report['rated_audio'] == report['eligible'] == report['evaluated'] == 4
    assert report['liked'] == report['disliked'] == 2
    assert report['accuracy'] == report['coverage'] == 1
    assert report['correct'] == 4 and report['incorrect'] == report['abstained'] == 0
    assert _rank() == before
    json.dumps(report, allow_nan=False)
    for held in report['examples']:
        key = held['audio_id']
        assert all(held['evidence'][label]['audio_id'] != key for label in ('liked', 'disliked'))
        path = next(path for path, row in before.items() if row['audio_id'] == key)
        rate_ir(path, 0, LABEL)
        actual = _rank()[path]
        assert _learned(actual) == held['points']
        assert actual['preference_evidence'] == held['evidence']
        rate_ir(path, held['stars'], LABEL)


def test_no_false_success_for_opposing_feedback_with_similar_shapes(paths):
    _rate(paths, (1, 5, 0, 4, 2, 0))
    report = evaluate_preferences(LABEL)
    assert report['evaluated'] == report['incorrect'] == 4
    assert report['accuracy'] == 0 and report['coverage'] == 1


def test_partial_support_and_explicit_neutral_abstentions(paths):
    _rate(paths, (1, 0, 0, 5, 0, 0))
    report = evaluate_preferences(LABEL)
    assert report['status'] == 'insufficient_ratings'
    assert report['accuracy'] is None and report['coverage'] == 0
    assert report['missing_contrast'] == 2
    rate_ir(paths[2], 3, LABEL)
    report = evaluate_preferences(LABEL)
    assert report['status'] == 'insufficient_contrast'
    assert report['neutral'] == 1 and report['eligible'] == 2
    assert report['evaluated'] == 0
    rate_ir(paths[2], 1, LABEL)
    report = evaluate_preferences(LABEL)
    assert report['rated_audio'] == 3 and report['eligible'] == 3
    assert report['evaluated'] == 2 and report['abstained'] == 1
    assert report['coverage'] == pytest.approx(2/3, abs=.0001)
    assert report['accuracy'] == 1
    rate_ir(paths[3], 2, LABEL)
    report = evaluate_preferences(LABEL)
    assert report['status'] == 'insufficient_contrast' and not report['active']
    assert all(_learned(row) == 0 for row in _rank().values())


def test_indistinguishable_or_distant_shapes_do_not_create_evidence(paths):
    for delay, path in enumerate(paths[:4]):
        sf.write(path, [0.] * delay + [1.], 48000, subtype='FLOAT')
    _rate(paths, (1, 5, 1, 5, 0, 0))
    result = evaluate_preferences(LABEL)
    assert result['status'] == 'inconclusive'
    assert result['evaluated'] == 0 and result['abstained'] == 4
    assert result['accuracy'] is None
    assert _rank()[str(paths[4])]['preference_evidence']['basis'] == 'inconclusive'
    model = ir_recommend._Preferences([
        {'audio_id': 'a', 'bands_db': [0, -1, -2, -3, -4, -5, -6], 'stars': 5},
        {'audio_id': 'b', 'bands_db': [-6, -5, -4, -3, -2, -1, 0], 'stars': 1},
    ])
    points, explanation = model.predict({'audio_id': 'unrelated', 'bands_db': [-90, 0, -60, 0, 0, -90, 0]})
    assert points == 0 and explanation['basis'] == 'inconclusive'


def test_nearest_distance_uses_existing_shape_metric_and_removes_level():
    a, b = [0, -5, -2, -9, -23, -10, -9], [-4, -6, -7, -9, -10, -15, 0]
    shape = ir_recommend._shape
    actual = math.dist(shape({'bands_db': a}), shape({'bands_db': b}))
    assert actual == pytest.approx(ir_recommend._distance(a, b, ir_recommend._WEIGHTS))
    assert shape({'bands_db': [x-3 for x in a]}) == pytest.approx(shape({'bands_db': a}))


@pytest.mark.parametrize('bad', ['x\ny', 'x'*81, None, False])
def test_bad_context_rejected(paths, bad):
    with pytest.raises(ValueError, match='Context'):
        evaluate_preferences(bad)
