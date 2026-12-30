# Hardware acceptance — 2026-12-08

Original MG-30, USB 1fc9:8260, internal firmware v6.0.5. Native RtMidi/ALSA,
no sudo on the host. Agent sandbox hides /dev/snd/seq, so host-level command
approval was needed; this is not a requirement for ordinary controller use.

| Test | Result | Private evidence |
|---|---|---|
| Isolate compatibility warning | Short 0x15 triggers; identity/0x0C do not | diagnostics/isolation-* |
| Recovered version negotiation | 0x62/01 acknowledged with status 1; user confirms no warning | diagnostics/version-negotiation, after-version-preset |
| Qualified connection | Firmware, negotiation, position and decode all pass | diagnostics/qualified-connect |
| All stored reads | 128 slots, 384 valid parts | backups/presets/gen2-initial.json |
| Gain edit + restoration | 15→16→15, readback matches | diagnostics/edit-tests* |
| Scratch save | Three ACKs, commit ACK, all payloads equal | diagnostics/scratch-save |
| Reload persistence | 01A→32D, all payloads equal | backups/presets/gen2-scratch-reloaded.json |
| Power-cycle persistence | User reboot; all payloads equal, no warning | backups/presets/gen2-scratch-powercycle.json, diagnostics/after-power-cycle |
| Actual model change | Dual Rect→Jazz Clean, model readback 1; saved 32D reloaded | diagnostics/model-change* |
| MCP core tools | 17 successful calls covering 14 requested operations; final regression passed | diagnostics/mcp-gen2-20261208-212513/result.json |
| CC79 scene 1 | FAILED: reported scene remained 0; switching disabled | diagnostics/scene1 |

MCP tested list_midi_ports, connect, device_state, preset_info, list_presets,
select_preset, set_model, set_block, set_knob, apply_patch, save_preset,
rename_preset, backup_presets, restore_preset. Scratch restored to GEN2-QUALIFY.

The first save test completed wire verification but hung in shutdown due to
upstream resync timer racing foreground reads. Process terminated after capture
confirmed all three payloads; timer removed. Subsequent CLI and MCP tests exited.
The first MCP test had a test-helper `name` argument collision; its finally
block restored scratch. Fixed helper and reran successfully.

Offline tests are supplemental. They do not prove physical model/selector/asset
compatibility. Additional catalogue, scene, IR and NAM tests remain necessary.

## Phase 2 asset qualification

| Test | Result | Private evidence |
|---|---|---|
| IR metadata enumeration | All128 slots respond | backups/ir-slot-catalogue.json |
| Complete IR backup | 64 main +10 auxiliary blocks | diagnostics/phase2-ir-backup |
| Synthetic IR upload | Distinct half-amplitude impulse, all bytes match | diagnostics/phase2-ir-delta-half |
| IR power cycle | Exact main/auxiliary checksum preserved | diagnostics/phase2-ir-powercycle |
| Purchased IR upload | Native preparation + exact readback | diagnostics/phase2-ir-purchased |
| IR model selection/save | Model20 in scratch32D, all preset parts verified | diagnostics/phase2-ir-save-selection |
| MCP IR tools | Enumeration/info/backup/upload passed | diagnostics/mcp-ir-20261208-220014 |
| NAM slot discovery | All10 metadata responses validated | diagnostics/phase2-nam-list |

First MCP IR test stopped before upload due to a test-helper argument collision;
fixed and reran successfully. The listening result was recorded separately.

| Test | Result | Private evidence |
|---|---|---|
| Purchased IR power cycle + listening | Exact bytes preserved; user reports normal cabinet-filtered sound | diagnostics/phase2-purchased-powercycle |
| Serial chain order | Swap delay/reverb; all parts + reload verified; original restored | diagnostics/phase2-chain |
| Physical CTRL press | No scene change; emitted 7E/02 button notifications, no CC79 | diagnostics/phase2-physical-scene |

Offline NAM conversion: synthetic fixture and MIT-licensed public A2 example passed the real Linux upstream converter and independent validation. 53 regression tests pass with MG30_NAM2NAMB set; default suite skips the optional converter integration. No NAM writes were performed.

## 0.3.0 checks still required on the original v6.0.5 unit

The 2026-12-30 tests used a real MCP client and converter with synthetic MIDI.
Earlier physical results above belong to previous builds. Do not mark the
following checks passed until they have been observed on the pedal.

1. Run `controller_info` in the MCP host and confirm the intended version,
   active restrictions, interpreter and library. Connect and check the warning,
   identity and decoded state. Confirm 0C responses echo the selected program.
2. Export the edit buffer. Take separate preset and IR backups of an authorized
   scratch pair outside this repository. Compare both without writing.
3. Check captured acknowledgements against the synthetic 13-byte envelopes,
   excluding F0 and F7. Confirm the actual lengths and address fields before
   relying on the stricter checks. Do not infer the meaning of unknown fields.
4. On that pair only, test an approved replacement and an identical repeat.
   Verify name, all three preset payloads, IR audio and graph. Change a cabinet
   control, save with the paired IR already enabled and check its value.
5. Reselect the preset and verify again. After a physical power cycle repeat
   the comparisons and audition. Restore the original occupied IR and preset
   separately and compare again. There is no qualified empty-slot clear.
6. If anything fails, stop and retain the stage and backup paths. Do not
   deliberately interrupt a physical write to reproduce a synthetic fault.

## 0.4.0 read-only qualification on stock v6.0.5

These checks remain pending. The default CLI connection does not run them.
Use a new private location for every capture and output. Run each step
separately so an unexpected response can be reviewed before proceeding.

1. Back up one known stored sound with `tone-backup`. Check the displayed
   name, paired IR slot and occupied status, then run `tone-compare`. Expect
   all three preset payloads, audio, graph and metadata to match. Compare
   also with an existing QuickTone export using `preset-diff` if available.
2. Run the [manual scene observation](USER-GUIDE.md#observe-a-scene-change)
   twice in opposite directions, recording the pedal's visible scene. Check
   CC80 values, position fields and changed parts. Keep the two captures
   separate and confirm the program remained fixed.
3. Choose an already populated USER AMP slot with a known local A2-Lite
   reference. Collect a private capture of `nam-backup` and compare offline
   with `nam-inspect`. Confirm both metadata replies and 61 addressed chunks.
   A timeout or header discrepancy is a finding. Do not fill the gap or try a
   different subcommand. No NAM writes are authorized.
4. Choose a known COLLECTION cabinet. Capture one `collection-read`, confirm
   64 distinct audio blocks and compare with its locally prepared source.
   Inspect the response. A resampling difference may prevent a byte match.
5. For each capture, run `mg30 analyze-capture DIRECTORY`. Review the
   aggregate report before sharing. Keep the original traffic, audio,
   preset archives, model files and photos private.

Optional display qualification requires a separate authorized paired IR
replacement. Verify the 600 values, the pedal display and audible behavior.
Retain the original archive. No firmware change is part of these tests.

## 0.5.0 validation pending on slippy

Use the [step-by-step Codex handoff](SLIPPY-VALIDATION.md). Prior hardware
success does not prove new behavior. Append a dated row for each tested
stage with the revision and sanitized observations. Leave raw evidence local.

| Stage | Status | Acceptance evidence |
|---|---|---|
| Connection and current buffer | Pending | Fresh traffic audit, no warning, stable program and all three parts |
| Stored pair and bank | Pending | Original pair comparison, verified resume, complete manifest, unchanged unrelated tones |
| Editor and A/B | Pending | Expected live values, heard change, exact recovery of original payloads |
| External MIDI | Pending | Tap, long press, latch, held release, timeout, measured sweep and latency |
| Manual scenes | Pending | Physical labels in both directions, stable program, event and field evidence |
| Optional NAM and COLLECTION | Pending | Known populated sources, two complete reads, correct addressing and local comparison |
| Local cabinet tools | Pending | Player's own library, chosen blind cabinet, matched playback, original files intact |
| Scratch pair | Pending | Guarded write and no-op, automatic backups, display and sound, reselect, reboot and verified recovery |

## 0.6.0 stock audio qualification pending

Follow [section 5A of the slippy handoff](SLIPPY-VALIDATION.md#5a-qualify-usb-audio-and-the-iterative-search-on-stock-firmware).
No software test establishes a physical route. Keep real material private.

| Physical observation | Status | Record separately |
|---|---|---|
| Original USB endpoint | Pending | 48 kHz duplex open, channels available, exact stock routing names, no warning |
| Dry guitar | Pending | Dry isolation by ear, headroom, noise, repeated baseline and second pickup |
| Reamp | Pending | Same dry file twice, no loopback, processed return, timing and level variation |
| Temporary knob fit | Pending | Recovery of a known two-unit adjustment, baseline and repeat distance, listening result |
| End state | Pending | Entire edit buffer, selected program, scene, physical routing and original sound restored |
| Controller integration | Pending | Confirmed live profile from the visual draft, verified real paired archive and setlist checks |
