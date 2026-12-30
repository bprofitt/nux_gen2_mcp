# Learn from cabinet ratings

Give cabinets a score after listening at matched levels on the same take.
Choose a context that separates your instruments or use cases. A
[guitar profile](GUITAR-CALIBRATION.md) supplies a stable `context` for one
guitar and pickup. You can also use your own label.

```sh
mg30 ir-rate /path/to/favorite.wav 5 --context "Bridge DI"
mg30 ir-rate /path/to/other.wav 1 --context "Bridge DI"
mg30 ir-recommend warm --context "Bridge DI"
mg30 ir-preferences "Bridge DI"
```

Use paths inside the configured IR library. Repeating `ir-rate` replaces
your previous score for that audio and context. Use zero to forget a score.
The private catalogue stores ratings by normalized audio ID. A copy or rename
retains a rating without adding another vote. A replacement with different
audio gets its own ID. Only usable audio currently in the library can
contribute to suggestions. Context matching ignores case and outer spaces.

## How a suggestion is scored

The direct `listener` score gives a rated cabinet 1.5 points per star above
three or subtracts 1.5 points per star below three. Three stars are neutral.
An explicitly rated cabinet never receives an inferred preference score.

For unrated audio the model needs at least one rating of 4–5 stars and one of
1–2 stars in the same context. It compares seven bands of measured cabinet
response, subtracting the overall level difference. The distance in dB is a
weighted root mean square across the bands. The same weights as the standard
cabinet shape comparison emphasize mids over the outermost bands.

The nearest liked and nearest disliked shapes each contribute a similarity
of `exp(-0.5 * (distance_db / 3)^2)`. Subtracting the disliked similarity from
the liked one gives at most one ranking point in either direction. A difference
below 0.05 in magnitude contributes zero. This also suppresses weak evidence
when both neighbors are distant. The 3 dB scale and 0.05 threshold are fixed
heuristics. They do not measure a listener's probability of liking a cabinet.

Inspect `score_components.learned_preference` and `preference_evidence` on each
candidate. The evidence gives the two neighbor IDs, their explicit stars and
distance where available. Filename, requested traits, explicit ratings and
reference fit have separate score components. The model never changes a rating
or writes to the pedal.

## Check the predictions

Run `mg30 ir-preferences "Bridge DI"` or call the MCP tool
`evaluate_preferences` with that context. Rate at least three distinct cabinets
to begin a check. Two or more likes and two or more dislikes let every test
retain contrasting examples.

Each test hides one rated audio ID including all copies, then predicts its
like or dislike from the remaining ratings. Neutral items are excluded. The
test uses only the learned preference term. It ignores filenames, reference
audio and the held-out cabinet's explicit score.

| Result | Meaning |
|---|---|
| `eligible` | Distinct current non-neutral ratings |
| `evaluated` | Held-out examples with a prediction |
| `abstained` | Missing contrast after exclusion or weak similarity evidence |
| `coverage` | Fraction of eligible examples with predictions |
| `accuracy` | Fraction of predictions that agreed with the held-out rating |
| `examples` | Evidence for up to eight tests |

A fraction with no denominator is `null`. For example, with two likes and one
dislike the test must abstain on the only dislike. Perfect accuracy on the two
likes leaves the model's treatment of disliked cabinets untested. Check the
counts and coverage, listen to the candidates and add contrasting ratings.
The results describe consistency within your own current library.
