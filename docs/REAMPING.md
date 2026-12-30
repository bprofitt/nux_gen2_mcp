# Reamp, compare and refine

**Physical MG-30 validation is still required.** The controller can replay
one dry performance, capture the processed return and search a small set of
temporary AMP settings. It never writes a preset, changes routing, selects a
program or loads a model in this workflow.

## Choose a recording

| Recording | What to use |
|---|---|
| Clean direct guitar input before any effects, known as DI | `reamp-run`, `reamp-fit`, `guitar-calibrate` |
| Amp output with the cabinet bypassed | `tone-match` and `ir-audition` for [cabinet selection](TONE-MATCHING.md) |
| Complete processed sound with the cabinet enabled | `tone-refine` and `tone-compare-audio` for final comparisons |
| Two processed returns of the same DI take | `dual-amp` for an offline blend |

Keep the dry and processed channels separate. A stereo file with dry left
and wet right will be averaged, so export only the channel you intend to use.
Put recordings in a private folder outside the controller checkout and IR
library. Each output must be new. Use paths available to the MCP process.
Use only supplied recordings. YouTube share links may provide timestamps
but the controller never retrieves their audio.

## Try a fit without a pedal

For a player who already has a recording, this is the quickest path.
The input is a finished guitar take. The reference is measured locally.

```bash
mg30 tone-refine reference.mp4 01:34 01:44 my-tone.wav 0 10 comparison-01
```

Open `comparison-01/listen.html` in a browser. Switch A and B during playback
to compare the original and the candidate at the same time position.
The chart shows relative energy in seven bands. Inspect the search history
in the page or open `session.json`. Both listening WAVs use a common RMS
target with at least 3 dB of peak headroom. The recording used as the
reference is never rendered into the listening files.

The local process fits peaking filters centered on 180, 480, 1,000, 2,200
and 4,500 Hz with Q 0.8. Each gain stays within ±6 dB. It starts flat and
tries both directions with 4, 2 and 1 dB steps. Every trial starts from the
original file. The result is a reproducible local EQ suggestion. These dB
values do not correspond to the pedal's 0–100 control units.

## One USB pass

Use the optional audio dependencies on Linux. Read the
[USB audio checks](USB-AUDIO.md) before opening a stream. The original
pedal's [USB routing controls](https://nux.cherubtechnology.com/download/Manual/Effects/Multi_Effects/MG30/NUX_MG30_UserManual_German.pdf)
and [an original-model recording demonstration](https://www.youtube.com/watch?v=yLsbKSE30nc)
are background only. Confirm the settings on the actual stock device.

```bash
python -m pip install -e '.[audio]'
mg30 doctor
mg30 ports
mg30 state
mg30 audio-devices
```

Use the selected PortAudio index and one-based channel numbers. The shell
variables below stand for values **observed on this unit**. Do not copy
numbers from other interfaces. Use the same physical pedal for MIDI and
audio. Stop if multiple pedals make the association uncertain. Connect
directly and close other audio clients using the endpoint. Disable software
monitoring and loopback. Start with low monitoring levels. Avoid routing a
return back to the input.

1. Select the physical dry recording route and identify its input. Record
   the same short test for each pickup. Allow two seconds of damped strings
   at the start, then play normally. Check that the selected channel is dry.

   ```bash
   mg30 record-di bridge.wav --device "$AUDIO" --channel "$DRY" --seconds 12 --dry-confirmed
   mg30 guitar-calibrate bridge.wav 3 11 "My guitar" Bridge bridge.json --noise-start 0 --noise-end 2
   ```

2. Select the physical reamp route. Confirm the output sent to the
   effects and the processed return. Run a short pass before any search.

   ```bash
   mg30 reamp-run bridge.wav 3 6 pass-01 --device "$AUDIO" --send "$SEND" --receive "$RETURN" \
     --profile bridge.json --ceiling-dbfs -24 --routing-confirmed
   ```

3. Check `pass-01/return.wav` and the diagnostics in `session.json`.
   Confirm that the return is processed, includes the correct performance,
   and has no doubling, clipping or unexpected noise. Verify the scene
   and all three parts stayed unchanged. Review the timing estimate and
   any suspected dry return. An unchanged waveform needs investigation.

A DI input must be a local WAV or FLAC lasting 0.5 to 30 seconds in the
selected window. Playback defaults to a peak ceiling of −18 dBFS, adjustable
from −36 through −12 dBFS. A ceiling alone never boosts a quiet take.
An optional `--profile SOURCE.json --target TARGET.json` pair applies
measured input compensation before the ceiling. Check the applied gain in
the report. Do not also compensate an already matched DI. Keep the same
source, gain and ceiling for comparisons. The digital ceiling alone says
nothing about actual speaker volume or the pedal's analog input level.

## Fit the current AMP on the pedal

First verify the route, current controls and recording quality as described
above. The player must be comfortable with **temporary AMP edits**. Use
`mg30 state` for `preset`, `scene` and `blocks.amp.model_number`. These
are guards. A mismatch stops the run. The controller does not select them.

```bash
mg30 reamp-fit bridge.wav 3 6 search-01 --device "$AUDIO" --send "$SEND" --receive "$RETURN" \
  --routing-confirmed --edits-confirmed --ceiling-dbfs -24 --profile bridge.json \
  --reference reference.mp4 --ref-start 01:34 --ref-end 01:37 \
  --preset "$PRESET" --scene "$SCENE" --amp "$AMP" --controls bass --step 2 --rounds 1
```

That first search normally makes four passes. It records a baseline, tests
two nearby values and repeats the best measured setting. An endpoint may
remove one trial. If this succeeds, try bass, middle and treble together
with two rounds. Presence and gain are optional and must be named. Only use
controls verified on the active model. The inherited map may label a
control differently from your physical model. Never rely on a QuickTone
display index as a model number.

- One to three rounds are allowed. The first step is 1–8 units and halves
  in subsequent rounds. No control can move farther than 12 units from the
  original or leave the 0–100 range. Output, master, selectors, switches,
  routing, scenes and model changes are excluded.
- Total planned playback is capped at 180 seconds including the repeat,
  plus guard intervals, MIDI checks and stream setup. Use short takes for
  multi-control runs. Leave the pedal untouched while it runs.
- The system evaluates the original and changes one control at a time,
  trying both directions from the current best. It skips duplicate settings.
  Scores are relative distances. A lower value means a closer measured
  match. The score discounts weak reference bands, removes overall level
  and combines the spectral error with smaller crest and dynamics terms.
- Pick a representative guitar-dominant reference and a comparable take.
  Bass, cymbals and mastering can bias the fit. A successful repeat means
  both readings beat this one baseline. It cannot establish that the player
  will prefer the result or that it generalizes to other passages.
- Only a repeat improvement produces `profiles.json`. Review the original
  and candidate in the [performance preview](PERFORMANCE.md). Listen to
  `listen.html` first. The controller leaves the original settings in place.

## Failure and recovery

A private `original.json` captures the complete current buffer before the
first pass. Individual trial WAVs and JSON records are kept for diagnosis.
On completion the controller checks all three parts against the original.
On a failure it attempts recovery only while the live buffer is consistent
with its own changes. If a disconnection, model change, scene change or
unrelated edit makes recovery unsafe, it stops. An abrupt process kill
cannot guarantee recovery. Leave the pedal unsaved and inspect the state.

```bash
mg30 state
mg30 preset current --export check-now.json
mg30 preset-diff search-01/original.json check-now.json
```

Require matching program and scene field plus `preset_payloads_equal=true`.
A valid diff can exit successfully with differences. Never import an
unsaved snapshot into a stored slot as automatic recovery.

## Blend two amp returns

Reamp the same DI through two selected tones in separate passes. Use the
same duration and preferably the same gain and routing. Once both recorded
files are available, work offline.

```bash
mg30 dual-amp pass-01/return.wav pass-02/return.wav 0 3 mix-01 --second-percent 35
```

Automatic alignment searches for a delay up to 100 ms in either direction
and rejects weak matches. Shared timing is trimmed to the overlap. The
first and second inputs are RMS matched before a 65/35 amplitude mix.
Listen to `first.wav`, `second.wav` and `mix.wav`. Check the reported
correlation and interaction level. Use `--no-align` for a deliberately
aligned pair and `--invert-second` for a polarity comparison. Severe
cancellation stops output. This creates a mixed recording and keeps
the pedal's DSP and routing unchanged.

## From MCP

Use the `reamp_workflow` prompt. The corresponding tools are
`list_audio_devices`, `capture_di`, `calibrate_guitar`, `reamp_take`,
`fit_reamp`, `refine_tone` and `blend_amps`. Use a long enough host timeout
for the whole session or use the foreground CLI. A host timeout can leave
an operation running. Check that the original process has finished before
considering another pass.
