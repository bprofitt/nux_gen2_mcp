# Codex handoff for slippy

## Paste into Codex on slippy

> Validate nux-gen2-mcp 0.6.0 on my original NUX MG-30 running stock GEN2
> v6.0.5. Use bprofitt/nux_gen2_mcp branch codex/gen2-workflow-recovery.
> Read AGENTS.md and docs/SLIPPY-VALIDATION.md. Preserve my working
> copies and unsaved sound. Work locally in an isolated checkout.
> Prioritize section 5A after the base read-only audit and buffer checks.
> Verify dry recording, calibration, two identical reamp passes and
> recovery of a known two-unit knob change. Use the existing software
> results. Run the environment checks and inspect the audit, then run
> reversible checks with me at the pedal. Ask for the exact physical
> observations you need. Use the existing Phase 2 test authorization only
> for 32D and its paired occupied IR 127 under the gates below. Leave 32C
> and IR 126 untouched. Stop on any unexpected reply or change. No firmware
> work, raw probes, NAM or COLLECTION writes, bulk writes, CI or publishing.
> Restore any changed scratch contents, compare all bytes and check after
> reboot. Keep evidence private. Record sanitized observations locally in
> docs/HARDWARE-TESTS.md and docs/DEVELOPMENT-STATUS.md. Report passed,
> failed, blocked and untested items separately.

Run steps one at a time. A nonzero result, unexpected pedal warning,
unexpected position or unplanned difference means stop that test. Preserve
the entire run directory. Diagnose with reads before considering any
recovery. Never retry a write on timeout. A test failure can leave a
partial change even when no acknowledgement arrived.

## 1. Prepare an isolated checkout

Use a normal Linux Mint terminal as Barton. Keep this shell for the run.
Close QuickTone and the running pedal MCP connection before opening MIDI.
Keep unrelated applications and any working copies intact.

```bash
umask 077
BASE="$HOME/.local/share/nux-gen2-qualification"
mkdir -p "$BASE"
RUN="$(mktemp -d "$BASE/run.XXXXXXXX")"
printf '%s\n' "$RUN"
git clone --branch codex/gen2-workflow-recovery --single-branch \
  https://github.com/bprofitt/nux_gen2_mcp.git "$RUN/controller"
cd "$RUN/controller"
git rev-parse HEAD | tee "$RUN/revision.txt"
cat AGENTS.md
python3 -m venv "$RUN/venv"
source "$RUN/venv/bin/activate"
unset MG30_CAPTURE_DIR MG30_PORT MG30_DEBUG_TOOLS MG30_DEVICE_MAP
unset MG30_SCRATCH_PRESET MG30_SCRATCH_IR MG30_CHANNEL
export MG30_DATA_DIR="$RUN/data" MG30_IR_LIBRARY=/home/barton/NUX-MG30/IRs
export MG30_WRITE_MODE=scratch MG30_SCRATCH_SLOTS=''
export OPENBLAS_NUM_THREADS=1
python -m pip install -e '.[dev,audio]'
mg30 doctor
python -m pytest -q -rs > "$RUN/tests.txt" 2>&1
test_status=$?
tail -n 15 "$RUN/tests.txt"
printf 'pytest exit %s\n' "$test_status"
```

Check the revision against the handoff commit. If the branch advanced,
inspect changes or check out that commit detached in this **new** clone.
Confirm version 0.6.0, the private paths and empty scratch allow-lists.
Scratch policy blocks persistent saves here. It still permits temporary
edits and program selection, which can discard the current buffer.
Do neither during read-only checks.

The repository software checks already ran on three Python versions.
This local test invocation is an installation check. Optional browser
tests require Playwright, Node and `MG30_TEST_CHROMIUM` pointing to an
actual Chromium binary. Missing optional software on slippy does not
invalidate the offline results. Prioritize the hardware path.
Use the existing trusted executable for `MG30_NAM2NAMB` if available.
FFmpeg is optional for video. Record skipped tests and their dependencies.
Do not install firmware, change system permissions or use sudo. For a missing
build dependency, use existing local Python wheels or an appropriate user
environment if available. Resolve failing software tests before live work.

## 2. First read-only run

Confirm the physical unit is the original stock model, USB 1fc9:8260.
Observe the screen during connection. Keep feet and hands off controls.

```bash
test -r /dev/snd/seq && test -w /dev/snd/seq
mg30 ports
mg30 --capture "$RUN/wire" qualify-stock 32D "$RUN/receipt" --audit
```

If the sequencer is hidden, run the checks in the normal slippy host session.
Use the same unprivileged user. For ambiguous ports pass `--port` and the
unique name from discovery before the subcommand. Never guess ALSA numbers.

This one command checks device identity and negotiation, reads the current
edit buffer without selecting 32D, snapshots stored 32D with its paired
IR and compares a full second read. It rechecks position and all three
current parts. It also analyzes the fresh wire capture independently.
Give every new run a **new pair of sibling paths**. Never reuse an earlier
capture. Keep all files outside the controller checkout.

| File under the run directory | What to check privately |
|---|---|
| `receipt/audit.json` | Require top-level `passed`, no traffic issues and all requested stages passed. A `review` is a nonzero exit even when the snapshot succeeded. |
| `receipt/summary.json` | Check the first failing stage. `not_requested` and `not_run` give no evidence of support. |
| `receipt/traffic-summary.json` | One accepted 13-byte editor ACK excluding F0/F7, six position reads, seven current parts including connection, twelve stored parts, four metadata replies, 128 audio and 20 graph blocks. Review retries, stale replies and address discrepancies. |
| `receipt/current.json` | All three unsaved parts, decode and scene field for the actual active program. |
| `receipt/tone.json` | Stored 32D and IR 127 with name, graph, audio and raw metadata. They may differ from the current sound. |
| `wire/` | Private traffic.jsonl and SysEx. Check that 0C responses echo the requested program and part. If connection failed before a transaction there may be no traffic summary. |

Ask Barton whether an editor compatibility warning appeared and whether
the displayed program changed. GLOBAL dismisses the known warning. Record
it and stop if it appeared. Do not send diagnostic probes.

```bash
mg30 tone-inspect "$RUN/receipt/tone.json"
mg30 tone-compare "$RUN/receipt/tone.json"
mg30 state
mg30 editor
```

Check chain order, displayed models, active switches, scene field and
saved comparison with `c`. Quit with `q`. No `--edit` yet. If a local
QuickTone bank is available, use `quicktone-inspect` and `preset-diff` for
a known matching program. Explain each difference. Do not import the bank.

## 3. Bank and local tone tools

```bash
mg30 bank-backup "$RUN/pair" --first 126 --last 127
mg30 bank-inspect "$RUN/pair"
mg30 bank-backup "$RUN/pair" --first 126 --last 127 --resume
mg30 tone-compare "$RUN/pair/32D.json"
mg30 preset-diff "$RUN/pair/32C.json" "$RUN/pair/32D.json"
mg30 ir-index
mg30 ir-recommend 'warm smooth' --limit 3 --context clean-bridge
```

The pair check reads 32C without modifying it. Expect two live comparisons
and zero additions on resume. Check the original files remain unchanged.
Run `mg30 bank-backup "$RUN/full"` and `mg30 bank-inspect "$RUN/full"` for
01A–32D with the pedal idle. Allow several minutes. Use the same range and
`--resume` only after a clean interruption on the same unit. An incomplete
index is useful for diagnosis but exits nonzero. After unexpected changes
retain the old files and start fresh. Never bulk restore.

Check the IR index against known library folders and originals. Repeat
`ir-index` and check reuse. With Barton's own local reference and pre-cab
recording, try [tone matching](TONE-MATCHING.md) and a blind listening
test. Confirm the player can hear useful differences. Get an actual choice
before revealing the key. Keep ratings in the intended environment only
when requested. The test data directory is isolated from normal use.

## 4. Optional read-only asset tests

Use only slots already known to contain the corresponding model or cabinet.
Use a separate run for each. Set shell variables from known local records,
never by guessing, bulk probing, or loading assets for a test. Omit a case
if the required slot or reference is unknown. A precise source comparison
requires an A2-Lite .nam or validated .namb and a prepared cabinet JSON
respectively. NAM indices are 0–9 and COLLECTION indices are 0–63.

```bash
mg30 --capture "$RUN/nam-wire" qualify-stock 32D "$RUN/nam-check" --audit \
  --nam-slot "$NAM_INDEX" --nam-source "$NAM_SOURCE"
mg30 --capture "$RUN/cab-wire" qualify-stock 32D "$RUN/cab-check" --audit \
  --collection-slot "$CAB_INDEX" --collection-source "$CAB_JSON"
```

For a .nam container, add `--submodel` with the known child index. For
each NAM pass check two metadata replies and 61 blocks including final
padding. For each COLLECTION pass check 64 audio blocks. Each case runs
twice. Distinguish a source mismatch from inconsistent repeated reads.
Keep raw files private and preserve exact failed stages. A successful read
does not qualify loading or selection.

## 5. Physical scenes and temporary edits

Start only with the player's unsaved work protected. An export alone
does not guarantee lossless restoration to a live edit buffer. If the
current sound has unsaved changes Barton needs, leave it intact and defer
any action that could discard it. Use a known clean stored sound and
comfortable monitoring level. Have the player change one scene manually
after each prompt, then return to the original scene on the second run.

```bash
mg30 --capture "$RUN/scene-out" observe-scene --seconds 12
mg30 --capture "$RUN/scene-back" observe-scene --seconds 12
mg30 analyze-capture "$RUN/scene-out" --output "$RUN/scene-out.json"
mg30 analyze-capture "$RUN/scene-back" --output "$RUN/scene-back.json"
```

Record visible scene labels before and after each press, program stability,
incoming CC80 or 7E notifications, field and changed parts. If the button
has a different function, document it and stop that test. Never transmit
scene CCs or infer a mapping from one observation.

```bash
mg30 preset current --export "$RUN/start.json"
mg30 performance-build "$RUN/start.json" "$RUN/ambience.json"
mg30 performance-preview "$RUN/ambience.json"
mg30 editor --edit
```

Check the active model and mapped knob. Change one ordinary active amp
control by one step, check readback and sound, then undo the same step
and quit. Inspect a fresh export with `preset-diff` against start.json.
Require `preset_payloads_equal=true` across all three parts, even though a
valid diff also exits zero on a difference.

For a supported ambience profile, inspect the preview and omitted list.
Test a profile that changes a bypass state, starting with dry if appropriate.
Check the sound and restore original before checking the entire buffer.

```bash
mg30 performance-apply "$RUN/ambience.json" dry
mg30 state
mg30 performance-apply "$RUN/ambience.json" original
mg30 preset current --export "$RUN/after.json"
mg30 preset-diff "$RUN/start.json" "$RUN/after.json"
```

For an A/B test, follow the [profile guide](PERFORMANCE.md) to create a
second export after one small edit, then apply A, B and finally A. Verify
the last export matches the first. With a separate USB MIDI input, check
the adapted external profiles for tap, hold, release, timeout cleanup,
coalesced expression changes, audible steps and latency. Do not route the
external input directly to the pedal. Skip missing accessories. After a
failed edit, drift or disconnect, review actual state before any further
action. Exiting the editor or listener can leave temporary changes.

## 5A. Qualify USB audio and the iterative search on stock firmware

This is the priority hardware work for 0.6.0. It can run independently
of optional NAM, COLLECTION and external footswitch tests. It requires
the base audit, a clean buffer and the player at the pedal. This section
never enables persistent writes. Complete it before the scratch save tests.

### Confirm the physical route

1. Read [USB audio](USB-AUDIO.md) and [reamping](REAMPING.md). Use one
   original MG-30. Note the existing routing, monitor, input trim, USB
   levels, scene and output settings so the player can put them back.
   Record the stock labels exactly. Do not copy MKII settings. Close any
   application holding the USB ALSA endpoint. Keep monitors low and
   disable loopback and all input monitoring in other programs.
2. Run `mg30 audio-devices` and `mg30 state`. Verify the audio and MIDI
   endpoint are the same physical unit. A successful backend with no
   approved device is a discovery issue. Inspect ALSA card information
   locally. Keep identifiers out of reports. Do not substitute default
   input/output or bypass checks. Use 48 kHz on this build. If the stock
   endpoint cannot open at this rate, preserve its actual capabilities.
3. Identify the dry recording input, reamp send and processed return from
   observed routing and isolated channel meters. Record the evidence
   privately. Never scan output channels with a test signal. Enter the
   actual PortAudio index in AUDIO and the one-based channel numbers in
   DRY, SEND and RETURN. Set PRESET, SCENE and AMP from `mg30 state` using
   `preset`, `scene` and `blocks.amp.model_number`. Verify the active AMP
   model, enabled state and controls on the physical pedal. Do not infer
   wire numbers from the QuickTone UI.

### Capture and calibrate

Choose the physical dry input mode with Barton. Ask for two seconds of
damped strings, one second to prepare, then an eight-second passage with
light and strong attacks. Use real instrument and pickup labels with no
identifiers. The following file labels are examples.

```bash
mg30 record-di "$RUN/bridge.wav" --device "$AUDIO" --channel "$DRY" --seconds 12 --dry-confirmed
mg30 guitar-calibrate "$RUN/bridge.wav" 3 11 "Guitar A" Bridge "$RUN/bridge.json" --noise-start 0 --noise-end 2
mg30 guitar-inspect "$RUN/bridge.json"
```

Check dry signal by ear, headroom, noise with an open input, attack and
active level. Repeat with the same pickup and with a second pickup on the
same input settings. Compare profiles. Report measured level variability
and whether a gain-adjusted take sounds closer at the same monitoring level.
Do not classify a gated or muted input as a noise measurement. Do not
change the guitar or input trim between takes except as recorded.

### Reamp a single take twice

Have Barton change to the stock reamp route. Confirm the processed
return and isolated send again. No playing during reamp. Let old tails
decay. New MIDI sessions still perform the normal identity and handshake.

```bash
mg30 preset current --export "$RUN/pre-audio.json"
mg30 reamp-run "$RUN/bridge.wav" 3 6 "$RUN/pass-a" --profile "$RUN/bridge.json" \
  --device "$AUDIO" --send "$SEND" --receive "$RETURN" --ceiling-dbfs -24 --routing-confirmed
```

Check `return.wav` and `session.json`. Ask whether the player hears
exactly one processed performance without dry leakage, feedback or
distortion from clipping. Confirm duration, noise, peak level, timing,
`possible_dry_return=false` and `original_verified=true`. If acceptable,
repeat to a new directory `$RUN/pass-b`. Compare the two returns with
`tone-compare-audio` and record their level, spectral and latency spread.
This is the reference for normal hardware variation. Check the original
program, scene and buffer after both passes.

### Validate the search with a known target

Use one verified AMP tone knob with room to move in both directions. The
example assumes bass. Start from the baseline export. Move that physical
control exactly two units, verify the expected change, and record a new
single pass to `$RUN/known` using the identical DI, window and ceiling.
Restore the original control immediately, export to a new file and verify
all three parts against pre-audio.json. If uncertain, stop here.

Ask Barton to confirm the temporary search and the physical route.
The saved recording of the known adjustment is now the reference.

```bash
mg30 reamp-fit "$RUN/bridge.wav" 3 6 "$RUN/search" --profile "$RUN/bridge.json" \
  --device "$AUDIO" --send "$SEND" --receive "$RETURN" --ceiling-dbfs -24 \
  --reference "$RUN/known/return.wav" --ref-start 0 --ref-end 3 \
  --preset "$PRESET" --scene "$SCENE" --amp "$AMP" --controls bass --step 2 --rounds 1 \
  --routing-confirmed --edits-confirmed
mg30 preset current --export "$RUN/post-audio.json"
mg30 preset-diff "$RUN/pre-audio.json" "$RUN/post-audio.json"
mg30 state
```

Require the original program, scene, AMP and all three original payloads
afterward. Inspect trial settings, both best readings, normal variation
and `listen.html`. Report whether the known adjustment was recovered.
Record the target value, chosen value and absolute knob error separately
from the listening result. In simulation, different settings
could produce similar scores. A smaller distance alone cannot establish
recovery of the target control or an audible improvement. If the
differences are below measured variability, call the outcome inconclusive.
Only try more controls once one is validated.
Do not save a result. On any failure keep the private session folder,
especially original.json, and inspect live state before further action.

Restore the previous physical USB routing and levels. Check the original
sound with the player. Keep hardware observations separate from the
offline browser, stream contract and simulation results already recorded.

## 6. Restricted Phase 2 persistence and recovery

This section changes stored data. Proceed only under the existing Phase 2
authorization for **32D and paired IR 127**, with intact confirmed backups,
known write framing and a clean, expendable scratch sound. Inspect previous
local successful captures for the actual ACK lengths, addresses and readbacks.
A paired slot must be occupied, with no restore blocker. There is no
qualified IR clear. If this scratch pair now holds work that must be kept,
or the evidence is missing, defer the affected writes and report the gap.
Never use 32C or 126 as a fallback. No NAM or COLLECTION writes.

1. With unsaved work protected, manually select 32D and confirm program
   127. Take a fresh baseline. Compare it with the original 32D archive
   and check all three live parts against stored 32D. Take separate backups.

   ```bash
   mg30 state
   mg30 tone-compare "$RUN/receipt/tone.json"
   mg30 tone-backup 32D "$RUN/baseline.json"
   mg30 tone-inspect "$RUN/baseline.json"
   mg30 preset current --export "$RUN/scratch-live.json"
   mg30 preset-diff "$RUN/scratch-live.json" "$RUN/baseline.json"
   mg30 backup "$RUN/preset-before.json" --first 127 --last 127
   mg30 ir-backup 127 "$RUN/ir-before.json"
   mg30 ir-verify 127 "$RUN/ir-before.json"
   ```

2. Use a known local cabinet already approved for testing. Keep originals
   unchanged. Prepare a new file under IRs/converted/ with `mg30 ir-prepare
   "$TEST_WAV" --graph response`, then set `PREPARED` to its actual output
   path. Inspect the response and compare it with the paired slot. If the
   audio and graph already match, preserve them and record the reuse.

   ```bash
   mg30 ir-match "$PREPARED" --preset 32D
   MG30_SCRATCH_SLOTS=32D mg30 doctor
   ```

3. Confirm only 32D and 127 are allowed by the per-command override.
   If a replacement is needed for this authorized test, execute the next
   upload once and check its stage, automatic backup and complete readback.
   Check the display curve, name and audio separately. Repeat with the same
   name and file only after success, with a different capture path. Expect
   a no-op on identical contents. Never retry a failed write.

   ```bash
   MG30_SCRATCH_SLOTS=32D mg30 --capture "$RUN/upload-wire" ir-upload 127 "$PREPARED" --name 'Cab Test' --replace
   mg30 ir-verify 127 "$PREPARED"
   ```

4. Verify 32D is still active. Test saving the paired custom IR selection.
   Inspect each part and commit ACK plus all three readbacks. Save a snapshot
   of this verified test state, then compare after reselecting and again
   after Barton power-cycles the pedal with all transfers finished. Listen
   for normal cabinet filtering, volume jumps and warnings at both stages.

   ```bash
   MG30_SCRATCH_SLOTS=32D mg30 --capture "$RUN/save-wire" save 32D --ir-slot 127 --name 'Cab Test'
   mg30 tone-backup 32D "$RUN/test-sound.json"
   mg30 tone-compare "$RUN/test-sound.json"
   mg30 analyze-capture "$RUN/save-wire" --output "$RUN/save-summary.json"
   ```

   If an upload ran, also analyze `upload-wire` with a separate output.
   Test the already-enabled case with a small reversible mapped cabinet
   change only if qualified. Confirm the setting survives. Keep a separate
   test snapshot for any changed result. Do not infer persistence from an ACK.

5. Restore only differing components in the order reported by the baseline
   comparison. An expected difference exits 1 with a comparison plan.
   Inspect that plan before executing **each** applicable line. If blocked,
   retain all evidence and stop. A successful IR recovery may be needed
   before the preset becomes eligible for restore.

   ```bash
   mg30 tone-compare "$RUN/baseline.json"
   MG30_SCRATCH_SLOTS=32D mg30 tone-restore "$RUN/baseline.json" 32D ir --replace
   mg30 tone-compare "$RUN/baseline.json"
   MG30_SCRATCH_SLOTS=32D mg30 tone-restore "$RUN/baseline.json" 32D preset
   mg30 tone-compare "$RUN/baseline.json"
   mg30 verify "$RUN/preset-before.json" 32D
   mg30 ir-verify 127 "$RUN/ir-before.json"
   mg30 tone-compare "$RUN/pair/32C.json"
   ```

   Reselect 32D to refresh the live buffer. After a final reboot compare
   again, check the original sound with Barton and verify the scratch
   allow-list is empty in `mg30 doctor`. Confirm unrelated bank contents
   with `mg30 bank-backup "$RUN/full" --resume` if a complete bank exists.

## 7. Record results and check MCP

Keep the existing installation until the tested version is ready. Test a
separate stdio process from `$RUN/venv/bin/nux-gen2-mcp` with explicit
environment values and empty scratch lists. Confirm `controller_info`,
`match_guitar_tone`, `recommend_irs` and `preview_performance`. After
closing other MIDI clients, verify `list_audio_devices`, the `reamp_workflow` prompt, read-only `connect` and `device_state`.
Do not leave a real MCP client dependent on a disposable venv. If installing
into the intended persistent environment, restart its MCP process once and
check its own reported interpreter, version, library and write policy.

Record the revision, Python version, software results, pedal build, audit
outcome, test scope, expected and actual responses, display observations,
listening notes, recovery and reboot outcome. Keep private paths, raw
transactions, model and preset names, photos, user audio, identifiers and
asset checksums out of public reports. Preserve the private run and tell
Barton where the evidence is. Leave any documentation changes local for
review. Never push the private history.
