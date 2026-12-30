# NUX GEN2 MCP and native Linux controller

Use the original NUX MG-30 on GEN2 firmware v6.0.5 from a Linux terminal or
through an MCP host. Browse models and cabinet impulse responses (IRs), check
tone recipes offline, audition edits over USB MIDI, and save one preset at a
time with an automatic backup and full readback.

Version **0.6.0** is a source development build. The new workflows have
offline tests. The [hardware record](docs/HARDWARE-TESTS.md) separates earlier
pedal results from checks still needed for this version.

Start with [the roadmap](docs/ROADMAP.md). For the new recording workflow,
[calibrate a guitar](docs/GUITAR-CALIBRATION.md), then
[record, reamp and compare the same take](docs/REAMPING.md).
Use [the offline pedalboard](docs/PEDALBOARD.md) to draft changes visually.
See [which Scissors features work on stock firmware](docs/STOCK-FEATURES.md),
[how to match a recording](docs/TONE-MATCHING.md) and the
[Codex hardware handoff for slippy](docs/SLIPPY-VALIDATION.md).

## Get started

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/mg30 doctor
.venv/bin/mg30 models amp --query clean
.venv/bin/mg30 patch-preview examples/patches/cob_rhythm.json
```

Use Python 3.10 or later. A source build of python-rtmidi on Debian or Ubuntu
needs a C++ compiler, pkg-config, ALSA and Python development headers.
Plug in the pedal and run `mg30 ports`, `mg30 connect` and `mg30 state` from
the activated virtual environment. Connection checks the MG-30 identity,
firmware, editor negotiation, position and decoded state.

USB audio is optional. On Linux with the PortAudio runtime available, install
with `python -m pip install -e '.[audio]'` and run `mg30 audio-devices`.
Read the [routing checklist](docs/USB-AUDIO.md) before playback. The
default installation supports offline EQ, calibration and listening tests.

For MCP, run the absolute path to `.venv/bin/nux-gen2-mcp` over stdio.
The command `nux-mg30-mcp` and Python import `nux_mg30_mcp` still work.
After upgrading, restart the host's server process once. Call `controller_info`
to confirm its version, Python interpreter, write policy and IR library.

## Choose a workflow

| Goal | CLI | MCP |
|---|---|---|
| Capture a dry guitar take | `audio-devices`, `record-di` | `list_audio_devices`, `capture_di` |
| Profile guitars and pickups | `guitar-calibrate`, `guitar-inspect`, `guitar-compare`, `guitar-match` | `calibrate_guitar`, `inspect_guitar`, `compare_guitars`, `match_guitar` |
| Reamp through the current sound and refine AMP settings | `reamp-run`, `reamp-fit` | `reamp_take`, `fit_reamp` and the `reamp_workflow` prompt |
| Fit EQ locally or blend recorded amp returns | `tone-refine`, `dual-amp` | `refine_tone`, `blend_amps` |
| Evaluate listening preferences | [`ir-preferences`](docs/IR-PREFERENCES.md) | `evaluate_preferences` |
| Keep [tone versions and setlists](docs/HISTORY.md) | `history-add`, `history-list`, `history-diff`, `setlist-check` | `history_add`, `history_list`, `history_diff`, `check_setlist` |
| Edit a visual draft offline | `pedalboard` | `render_pedalboard` |
| Match a local reference window to a pre-cab take | `tone-match`, `tone-analyze`, `tone-compare-audio` | `match_tone`, `analyze_tone_reference`, `compare_tone_audio` |
| Build a measured IR shortlist and learn preferences | `ir-index`, `ir-recommend`, `ir-rate` | `index_irs`, `recommend_irs`, `rate_ir` |
| Listen blind and mix two cabinets | `ir-audition`, `ir-reveal`, `ir-blend` | `audition_irs`, `reveal_irs`, `blend_irs` |
| Inspect the live chain and compare stored controls | [`editor`](docs/EDITOR.md) | CLI only |
| Build and trigger guarded groups of edits | [`performance-build`, `performance-preview`, `performance-apply`, `performance-live`](docs/PERFORMANCE.md) | `build_performance`, `preview_performance`, `apply_performance`. Live listening is CLI only. |
| Back up whole banks and check a stock device | `bank-backup`, `bank-inspect`, `qualify-stock` | `backup_bank`, `inspect_bank`, `qualify_stock`. Traffic audit is CLI only. |
| Inspect models and a tone recipe offline | `models`, `patch-preview` | `list_models`, `preview_patch` |
| Search GEN2 control labels offline | `gen2-catalogue` | `gen2_catalogue` |
| Review QuickTone banks and compare sounds | `quicktone-inspect`, `preset-diff` | `inspect_quicktone_patch`, `diff_presets` |
| Archive a preset with its paired IR | `tone-backup`, `tone-inspect`, `tone-compare`, `tone-restore` | `backup_tone`, `inspect_tone`, `compare_tone`, `restore_tone_component` |
| Observe a manual scene change and analyze traffic | `observe-scene`, `analyze-capture` | `observe_scene_change`, `analyze_capture` |
| Edit the current sound | `select`, `model`, `block`, `knob`, `patch` | `select_preset`, `set_model`, `set_block`, `set_knob`, `apply_patch` |
| Keep or move one preset | `preset --export`, `import`, `save` | `export_preset`, `import_preset`, `save_preset` |
| Protect and recover presets | `backup`, `verify`, `restore` | `backup_presets`, `verify_preset`, `restore_preset` |
| Find and compare cabinets | `ir-discover`, `ir-prepare`, `ir-response`, `ir-match` | `discover_irs`, `prepare_ir`, `ir_response`, `find_matching_ir` |
| Back up or change a cabinet | `ir-backup`, `ir-upload`, `ir-verify`, `ir-restore` | `backup_ir`, `upload_ir`, `verify_ir`, `restore_ir` |
| Save with a paired cabinet | `save --ir-slot` | `save_preset_with_ir` |
| Inspect or convert a NAM locally | `inspect-asset`, `nam-convert` | `inspect_asset`, `convert_nam` |
| Compare COLLECTION audio (experimental) | `collection-read` | `read_collection_ir` |
| Back up or compare NAM weights (experimental) | `nam-backup`, `nam-inspect`, `nam-verify` | `backup_nam`, `inspect_nam_backup`, `verify_nam` |

Use the MCP prompt `match_guitar_tone` to guide an assistant through a blind
comparison. Supply local audio or video and time ranges. YouTube links
provide timestamps only. The controller never downloads recordings.

**Writes are single-destination.** Normal mode accepts explicit slots without
changing environment variables. Preset writes replace the named destination.
Changing an occupied IR also requires `--replace` or `replace=true`.
A backup is written before each change. Keep the path returned by the tool.
A preset backup contains its three parts. Use `tone-backup` to include the paired IR.

Read the [user guide](docs/USER-GUIDE.md) for examples and the
[asset guide](docs/ASSETS.md) for IR matching, recovery and NAM conversion.
See [development status](docs/DEVELOPMENT-STATUS.md) for open hardware work.

| Environment variable | Purpose |
|---|---|
| `MG30_PORT` | Port-name substring for ambiguous discovery |
| `MG30_DATA_DIR` | Private backups, patches, IR cache and ratings, default `~/.nux-mg30-mcp` |
| `MG30_CAPTURE_DIR` | Optional private MIDI captures |
| `MG30_IR_LIBRARY` | WAV source directory, default `/home/barton/NUX-MG30/IRs` |
| `MG30_WRITE_MODE` | `normal` by default, or `scratch` for qualification |
| `MG30_SCRATCH_SLOTS` | Paired preset and IR allow-list in scratch mode, e.g. `32C,32D` |
| `MG30_SCRATCH_PRESET`, `MG30_SCRATCH_IR` | Separate legacy fallbacks when the paired list is unset |
| `MG30_NAM2NAMB` | Trusted local executable for A2-Lite conversion |

## Limits and testing

The default model catalogue comes from V5. Unqualified selector writes, scene
switching, parallel routing, COLLECTION changes, empty-slot clearing and
NAM loading remain disabled. The optional `ir-prepare --graph response` uses an
approximate native curve. The new NAM and COLLECTION read paths need physical
confirmation. See [community editor findings](research/COMMUNITY-EDITOR.md). V5.0.2 is a
codec target. GEN2 asset operations require the original MG-30 on v6.0.5.

Run `.venv/bin/python -m pytest -q`. Set `MG30_NAM2NAMB` for the optional
real converter integration tests. Keep presets, captures and paid assets
outside this repository. There is no PyPI or MCP registry release.

Based on [voronkovd/nux-mg30-mcp](https://github.com/voronkovd/nux-mg30-mcp)
through `f232231`. The MIT license and history are retained. The
[upstream README](docs/UPSTREAM-README.md) documents the V5 base.
This project is unofficial and has no affiliation with NUX or Cherub Technology.
