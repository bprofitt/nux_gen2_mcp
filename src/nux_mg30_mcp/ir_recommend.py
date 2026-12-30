"""Explainable cabinet shortlists. Never contact a provider or the pedal."""
from __future__ import annotations

import math
import re
from pathlib import Path

from .ir_catalogue import BANDS, library_entries, response_levels

# These are listening preferences, not model identifications or equalizer writes.
# Each term asks for more or less of one measured region relative to the mids.
_TRAITS = {
    'warm': (1, 1), 'full': (1, 1), 'lean': (1, -1), 'tight': (0, -1),
    'deep': (0, 1), 'boomy': (0, 1), 'scooped': (3, -1), 'midforward': (3, 1),
    'bite': (4, 1), 'punch': (2, 1), 'bright': (5, 1), 'dark': (5, -1),
    'presence': (5, 1), 'smooth': (6, -1), 'airy': (6, 1),
}
_WORDS = {'a', 'an', 'and', 'the', 'for', 'with', 'cab', 'cabinet', 'ir', 'guitar', 'tone'}
_WEIGHTS = (0.45, 0.9, 1, 1, 1, 1, 0.5)


def _tokenize(text):
    text = text.casefold().replace('×', 'x')
    text = re.sub(r'(\d)\s*x\s*(\d)', r'\1x\2', text)
    text = re.sub(r'\b(sm|md|r|v|c|g)[ -]+(\d)', r'\1\2', text)
    return re.findall(r'[^\W_]+', text)


def _parse_query(query):
    if not isinstance(query, str) or len(query) > 512:
        raise ValueError('Describe the IR in up to 512 characters')
    terms, traits = [], {}
    negative = previous_negative = False
    for word in _tokenize(query):
        if word in ('less', 'avoid', 'no', 'without', 'not'):
            negative = True
            continue
        if word in ('or', 'and'):
            negative = previous_negative
            continue
        if word == 'with':
            negative = previous_negative = False
        if word in _WORDS:
            continue
        if word in _TRAITS:
            traits[word] = -1 if negative else 1
        else:
            terms.append((word, negative))
        previous_negative, negative = negative, False
    return list(dict.fromkeys(terms)), traits


def _window(source, start, end, label):
    if source is None and start is None and end is None:
        return None
    if not source or start is None or end is None:
        raise ValueError(f'Provide {label} file, start and end together')
    from .reference import analyze_reference
    return analyze_reference(source, start, end, mono=label == 'pre-cab')


def _target(like, ref, take):
    if like is not None:
        from .ir_response import _read_samples
        taps, _, _ = _read_samples(Path(like).expanduser())
        return 'similar_ir', response_levels(taps), _WEIGHTS
    if take:
        # Predicted output per band is the player's pre-cab power multiplied
        # by the IR's mean power gain. Remove the unknown overall level below.
        desired = [r - t for r, t in zip(ref['bands_db'], take['bands_db'])]
        weights = [w * min(1, max(0, (min(r, t) + 52) / 25))
                   for w, r, t in zip(_WEIGHTS, ref['bands_db'], take['bands_db'])]
        if sum(w > 0.1 for w in weights) < 3:
            raise ValueError('Insufficient shared band energy. Choose two broader guitar passages.')
        return 'reference_and_pre_cab', desired, weights
    if ref:
        return 'reference_only', None, _WEIGHTS
    return 'listening_preferences', None, _WEIGHTS


def _distance(bands, target, weights):
    delta = [v - t for v, t in zip(bands, target)]
    offset = sum(d*w for d, w in zip(delta, weights)) / sum(weights)
    return math.sqrt(sum(w * (d - offset)**2 for d, w in zip(delta, weights)) / sum(weights))


def _relative(bands, band):
    # Exclude the tested band when it falls inside the comparison region.
    mids = [bands[i] for i in (2, 3, 4) if i != band]
    return bands[band] - sum(mids) / len(mids)


def _shape(row):
    """Coordinates whose Euclidean distance equals the weighted RMS shape error."""
    bands = row['bands_db']
    total = sum(_WEIGHTS)
    center = sum(w * v for w, v in zip(_WEIGHTS, bands)) / total
    return [(v - center) * math.sqrt(w / total) for w, v in zip(_WEIGHTS, bands)]


class _Preferences:
    """Nearest liked and disliked responses in the current library and context."""
    def __init__(self, rows):
        # Ratings follow normalized audio. File copies cannot add evidence.
        self.rated = {r['audio_id']: r for r in rows if r['stars'] is not None}
        ordered = [self.rated[key] for key in sorted(self.rated)]
        groups = {'liked': [r for r in ordered if r['stars'] > 3],
                  'disliked': [r for r in ordered if r['stars'] < 3]}
        self.summary = {'rated_audio': len(ordered), 'neutral': sum(r['stars'] == 3 for r in ordered),
                        'liked': len(groups['liked']), 'disliked': len(groups['disliked']),
                        'active': all(groups.values()), 'maximum_points': 1}
        self.trees = {}
        if self.summary['active']:
            from scipy.spatial import cKDTree
            for name, examples in groups.items():
                self.trees[name] = (cKDTree([_shape(r) for r in examples]), examples)

    def predict(self, row, *, hold_out=False):
        if not hold_out and row['audio_id'] in self.rated:
            return 0.0, {'basis': 'explicit_rating'}
        if not self.trees:
            return 0.0, {'basis': 'missing_contrast'}
        point = _shape(row)
        neighbors, similarities = {}, {}
        for name, (tree, examples) in self.trees.items():
            # Only the nearest other example is used. The fixed feature
            # transform and kernel do not fit any parameters on held-out data.
            distances, indices = tree.query(point, k=2)
            for distance, i in zip(distances, indices):
                if i < len(examples) and examples[i]['audio_id'] != row['audio_id']:
                    neighbors[name] = {'audio_id': examples[i]['audio_id'], 'stars': examples[i]['stars'],
                                       'distance_db': round(float(distance), 4)}
                    similarities[name] = math.exp(-.5 * (distance / 3)**2)
                    break
            else:
                return 0.0, {'basis': 'missing_contrast'}
        points = similarities['liked'] - similarities['disliked']
        if abs(points) < .05:
            return 0.0, {'basis': 'inconclusive', **neighbors}
        return points, {'basis': 'closer_to_liked' if points > 0 else 'closer_to_disliked', **neighbors}


def evaluate_preferences(context):
    """Leave out each non-neutral response and assess the preference term alone."""
    rows, library = library_entries(context=context)
    model = _Preferences(rows)
    counts = model.summary
    correct = evaluated = missing = 0
    examples = []
    eligible = counts['liked'] + counts['disliked']
    for key in sorted(model.rated):
        row = model.rated[key]
        if row['stars'] == 3:
            continue
        points, evidence = model.predict(row, hold_out=True)
        missing += evidence['basis'] == 'missing_contrast'
        if points:
            evaluated += 1
            correct += (points > 0) == (row['stars'] > 3)
        if len(examples) < 8:
            examples.append({'audio_id': key, 'stars': row['stars'], 'points': round(points, 4),
                             'evidence': evidence})
    if counts['rated_audio'] < 3:
        status = 'insufficient_ratings'
    elif not counts['active'] or missing == eligible:
        status = 'insufficient_contrast'
    else:
        status = 'evaluated' if evaluated else 'inconclusive'
    return {'context': context, 'status': status, 'library': library, **counts,
            'eligible': eligible, 'evaluated': evaluated, 'correct': correct, 'incorrect': evaluated - correct,
            'abstained': eligible - evaluated, 'missing_contrast': missing,
            'accuracy': round(correct / evaluated, 4) if evaluated else None,
            'coverage': round(evaluated / eligible, 4) if eligible else None, 'examples': examples,
            'notes': ['Each test hides one distinct audio ID and all its copies. Only ratings in this context count.',
                      'Accuracy covers predicted likes (4–5) and dislikes (1–2). Check coverage and counts first.',
                      'This is a local consistency check. Small or one-sided samples can mislead.']}


def _candidate(row, terms, traits, target, weights, ref, model):
    words = _tokenize(Path(row['relative']).with_suffix('').as_posix())
    hits, avoided = [], []
    for token, negative in terms:
        # Don't confuse a position number with a partial model name.
        if any(token == w or (len(token) >= 3 and token in w) for w in words):
            (avoided if negative else hits).append(token)
    bands = row['bands_db']
    preference = {}
    for trait, sign in traits.items():
        band, direction = _TRAITS[trait]
        preference[trait] = sign * direction * math.tanh(_relative(bands, band) / 8)
    # A full recording is not a transfer function. Without a pre-cab take
    # only use a small tilt preference, never a direct spectrum-to-IR fit.
    hint = 0.0
    if ref and target is None:
        tilt = _relative(ref['bands_db'], 5)
        hint = math.tanh(tilt / 8) * math.tanh(_relative(bands, 5) / 8)
    error = _distance(bands, target, weights) if target is not None else None
    learned, evidence = model.predict(row)
    contributions = {
        'filename': 4.0 * (len(hits) - len(avoided)),
        'tone_words': 3.0 * sum(preference.values()),
        'listener': 1.5 * ((row['stars'] or 3) - 3),
        'learned_preference': learned,
        'reference_tilt': hint,
        'response_fit': -error if error is not None else 0.0,
    }
    return {**row, 'matched_terms': hits, 'avoided_terms_present': avoided,
            'score': round(sum(contributions.values()), 4),
            'preference_evidence': evidence,
            'score_components': {k: round(v, 4) for k, v in contributions.items()},
            'relative_db': {name: round(_relative(bands, band), 2)
                            for name, band in [('low', 0), ('body', 1), ('presence', 5), ('top', 6)]},
            'shape_error_db': round(error, 3) if error is not None else None}


def recommend_irs(query='', limit=5, context='', *, like=None, reference=None, start=None, end=None,
                  pre_cab=None, take_start=None, take_end=None):
    """Score only measured library files. Return evidence with each suggestion."""
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError('Choose a shortlist size from 1 to 20')
    terms, traits = _parse_query(query)
    if like is not None and reference is not None:
        raise ValueError('Choose a similar IR or a reference clip')
    if pre_cab is not None and reference is None:
        raise ValueError('A pre-cab take needs a reference clip')
    ref = _window(reference, start, end, 'reference')
    take = _window(pre_cab, take_start, take_end, 'pre-cab')
    mode, target, weights = _target(like, ref, take)
    rows, summary = library_entries(context=context)
    model = _Preferences(rows)
    candidates = [_candidate(row, terms, traits, target, weights, ref, model) for row in rows]
    candidates.sort(key=lambda c: (-c['score'], c['relative'].casefold(), c['relative']))
    seen = set()
    picks = []
    for row in candidates:
        if row['audio_id'] not in seen:
            picks.append(row)
            seen.add(row['audio_id'])
            if len(picks) == limit:
                break
    notes = [('Scores are relative ranking points. Cabinet gains use the peak band as 0 dB. '
             'Recording levels use total band energy as 0 dB.'),
             'Filename hints are unverified. Confirm the top choices on the same pre-cab take before preparing one.']
    if not rows:
        notes.append('No readable WAV cabinets. Check MG30_IR_LIBRARY and the skipped-file examples.')
    if model.summary['active']:
        notes.append('Unrated IRs can receive up to one point in either direction from nearby likes and dislikes.')
    if ref:
        notes.append('A mastered mix includes instruments, production and room sound. No cabinet identity is inferred.')
        if take is None:
            notes.append('Reference-only mode uses a weak presence tilt. Supply a pre-cab guitar take for a fit.')
        else:
            notes.append('Shape error assumes similar playing and a comparable amp tone. Smaller is closer.')
    return {'mode': mode, 'library': summary, 'preference_model': model.summary, 'band_edges_hz': list(BANDS),
            'tone_words': [k if sign > 0 else 'less ' + k for k, sign in traits.items()],
            'unmatched_terms': [t for t, neg in terms if not neg and not any(t in c['matched_terms'] for c in candidates)],
            'context': context, 'candidates': picks, 'reference': ref, 'pre_cab': take, 'notes': notes}


def _shortlist(candidates, count):
    """Keep the top pick. Prefer audible contrasts among similarly ranked alternatives."""
    remaining = list(candidates)
    chosen = []
    while remaining and len(chosen) < count:
        best = remaining[0]
        for item in remaining:
            if best['score'] - item['score'] > 3:
                break
            if all(_distance(item['bands_db'], c['bands_db'], _WEIGHTS) >= 1.5 for c in chosen):
                best = item
                break
        chosen.append(best)
        remaining.remove(best)
    return chosen


def match_tone(reference, start, end, pre_cab, take_start, take_end, output, query='', context='', count=3):
    """Render a blind comparison of measured candidates using only the player's take."""
    from .ir_audition import audition_irs
    from .ir_library import library_root

    if type(count) is not int or count not in range(2, 6):
        raise ValueError('Choose two to five cabinets')
    # A WAV recording mixed in with IRs could otherwise be selected as its own cabinet.
    for source in (reference, pre_cab):
        if Path(source).expanduser().resolve().is_relative_to(library_root().resolve()):
            raise ValueError('Keep recordings outside the cabinet library')
    ranking = recommend_irs(query, 20, context, reference=reference, start=start, end=end,
                            pre_cab=pre_cab, take_start=take_start, take_end=take_end)
    choices = _shortlist(ranking['candidates'], count)
    if len(choices) < 2:
        raise ValueError('Need at least two distinct usable cabinets. Check ir-index.')
    result = audition_irs(pre_cab, take_start, take_end, [c['path'] for c in choices], output,
                          expected_ids=[c['audio_id'] for c in choices])
    # Keep names, rankings and the association with blind letters out of this response.
    return {**result, 'mode': ranking['mode'], 'reference': ranking['reference'],
            'pre_cab': ranking['pre_cab'], 'unmatched_terms': ranking['unmatched_terms'],
            'distinct_audio': ranking['library']['distinct_audio'], 'notes': ranking['notes']}
