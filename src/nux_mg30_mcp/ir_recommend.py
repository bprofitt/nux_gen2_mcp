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


def _candidate(row, terms, traits, target, weights, ref):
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
    contributions = {
        'filename': 4.0 * (len(hits) - len(avoided)),
        'tone_words': 3.0 * sum(preference.values()),
        'listener': 1.5 * ((row['stars'] or 3) - 3),
        'reference_tilt': hint,
        'response_fit': -error if error is not None else 0.0,
    }
    return {**row, 'matched_terms': hits, 'avoided_terms_present': avoided,
            'score': round(sum(contributions.values()), 4),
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
    candidates = [_candidate(row, terms, traits, target, weights, ref) for row in rows]
    candidates.sort(key=lambda c: (-c['score'], c['relative'].casefold(), c['relative']))
    seen = set()
    picks = []
    for row in candidates:
        if row['audio_id'] not in seen:
            picks.append(row)
            seen.add(row['audio_id'])
            if len(picks) == limit:
                break
    notes = ['Scores are relative ranking points. Cabinet gains use the peak band as 0 dB. '
             'Recording levels use total band energy as 0 dB.',
             'Filename hints are unverified. Confirm the top choices on the same pre-cab take before preparing one.']
    if not rows:
        notes.append('No readable WAV cabinets. Check MG30_IR_LIBRARY and the skipped-file examples.')
    if ref:
        notes.append('A mastered mix includes instruments, production and room sound. No cabinet identity is inferred.')
        if take is None:
            notes.append('Reference-only mode uses a weak presence tilt. Supply a pre-cab guitar take for a fit.')
        else:
            notes.append('Shape error assumes similar playing and a comparable amp tone. Smaller is closer.')
    return {'mode': mode, 'library': summary, 'band_edges_hz': list(BANDS),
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
