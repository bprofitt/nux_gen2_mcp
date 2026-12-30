# Development status

## 0.5.0 development build, 2026-12-30

Continues `0d4ab74` on `codex/gen2-workflow-recovery`. **509 tests passed
on each of Python 3.10, 3.12 and 3.13**, with FFmpeg and the optional real
A2-Lite converter available. Tests include a real stdio client, a simulated
pedal, three known synthetic cabinet responses and a complete synthetic
128-slot bank. Physical 0.5.0 results are pending. Start with the
[slippy handoff](SLIPPY-VALIDATION.md).

| Area | Implemented | Still to verify |
|---|---|---|
| Stock controls | [Terminal editor](EDITOR.md), exported A/B, temporary profiles, separate MIDI input for grouped stomps and expression | Audible changes, switch latency, physical scene correspondence, releases and timing on real controllers |
| Tone matching | [Time windows, blind shortlist, preference ratings, measured IR search, two-IR blend](TONE-MATCHING.md) | Test on the player's own recordings and library. Compare the chosen cabinet through the physical unit. |
| Protection | Resumable bank reads, complete tone checksums and optional independent traffic audit | Original stock pedal response counts, timeouts, recovery and power cycling |
| Firmware boundary | [Scissors comparison](STOCK-FEATURES.md) and local host equivalents | No change to pedal firmware, routing engine, USER AMP loading or COLLECTION writes |

## Suggested next experiments

1. **Calibrate each guitar.** Capture the same short test with neck and
   bridge pickups at known input levels. Store per-guitar gain and EQ
   starting points. Test whether switching instruments preserves headroom
   and pick dynamics.
2. **Learn by listening.** Use paired blind choices to propose a third
   cabinet between two favorites. Hold back earlier comparisons to test
   whether recommendations improve over simple context ratings.
3. **Repeat a take through the rig.** Explore a low-level reamp workflow on
   slippy with verified USB channel routing, loop prevention and automatic
   level matching. Compare every revision against the same dry performance.
4. **Build a rehearsal set list.** Flag missing cabinets, changes requiring
   a different scene or model, and volume jumps measured from actual
   recordings. Keep all transitions manual until switch timing is qualified.

These are proposed experiments. Existing hardware research tasks remain below.

## 0.4.0 development build, 2026-12-30

Continues the controller branch at `fd84b20`. The [user guide](USER-GUIDE.md)
covers the new operations. The [community editor review](../research/COMMUNITY-EDITOR.md)
records the external sources and separates them from physical pedal evidence.

| Area | Implemented | Qualification |
|---|---|---|
| Recovery | One checksum-bound archive for a stored preset and its paired cabinet, comparison and individual component recovery | Synthetic device including failures, occupied slots and scratch restrictions |
| Presets | Inspect QuickTone banks and compare raw parts across file types, including otherwise unexplained changes | Offline synthetic files. QuickTone import remains disabled. |
| Catalogue | Search 109 panels and 466 controls. Flag ambiguous labels, missing units and selector candidates. | Read-only facts. No new writable model IDs. |
| Scenes and diagnostics | Observe a manual action and analyze private capture files for ACKs, scene fields, CC80, transferred payload matches and rejected NAM replies | Synthetic traffic. No scene selection. |
| Cabinets | Native response curve option, analysis of backed-up audio and separate COLLECTION audio snapshots | Offline analysis tested. COLLECTION reads and the optional display need hardware confirmation. |
| NAM | Back up one slot and compare its full 8192 bytes with local A2-Lite weights or a saved backup | Read protocol tested with simulated replies. No NAM writes. |

**318 tests passed on each of Python 3.10, 3.12 and 3.13** with
`MG30_NAM2NAMB` set. Coverage includes real MCP stdio calls, upstream
conversion, all 61 NAM model blocks, malformed and stale replies,
private file creation and the exact `--replace` flag. No physical MIDI
device, private recording, paid asset or firmware image was used.
See the [hardware checklist](HARDWARE-TESTS.md) for the next qualification steps.

## 0.3.0 source build, 2026-12-30

Based on `phase2-gen2-assets` at `5e49abe`, three commits ahead of the
`176946d` main baseline. This is a development build. No package or registry
publication has taken place. Upstream history and MIT attribution remain intact.

The review found that all eight example recipes were rejected at the metadata
field and requested one or more disabled selectors. The former IR search read
every occupied slot in full. Backup labels could overwrite files and raw IR
restore reconstructed metadata from a decoded name. The diagnostic monitor
slept without polling the MIDI input. These paths now have regression tests.

| Area | Implemented and tested offline |
|---|---|
| Setup | `mg30 doctor` and `controller_info` expose the current interpreter, version, library and effective write policy. |
| Tone editing | Browse controller mappings. Preview a recipe, list omitted controls and save a separate proposal. All eight bundled examples pass proposal validation. |
| Presets | Exclusive private exports and backups, exact firmware checks on import, single-slot restore and read-only comparison across all three parts. |
| Cabinets | Ranked library lookup, automatic conversion paths, local 20 Hz–20 kHz plots, early mismatch detection and a per-preset reuse decision. |
| IR recovery | Explicit replacement of occupied slots, no-op for identical content, raw metadata preservation, failure stage and backup path, read-only verification and explicit restore. |
| NAM | Per-child diagnostics and A2-Lite preflight before running the upstream converter. Device model loading remains disabled. |
| Transport | Bounded history and stale-message draining, private capture files, live foreground polling and no raw payloads in timeout errors. |

**Offline verification** passed 182 tests on each of Python 3.10, 3.12 and
3.13 with the pinned `nam2namb` build. This included a real MCP stdio client,
synthetic MIDI responses, dropped acknowledgements and recovery, file failures
and independent conversion. The [hardware checklist](HARDWARE-TESTS.md)
covers the remaining physical checks. No pedal or private assets were accessed
in this review.

## Earlier Phase 2 results

- Purchased IR survived power cycling byte-for-byte; user confirmed normal cabinet-filtered guitar sound.
- Native A2-Lite conversion reuses upstream nam2namb; CRC, topology and weights verified.
- Existing qualified GEN2 connection and preset control preserved.
- 128 per-preset IR names/status records enumerated.
- Raw IR backup: 8192 audio bytes plus 1200 auxiliary bytes and metadata.
- Slot127 explicitly approved, backed up and used for synthetic/purchased IR tests.
- Synthetic half-amplitude impulse, metadata and graph survived power cycling.
- Purchased WAV converted locally, uploaded, and every byte verified.
- Actual MCP stdio IR enumeration/info/backup/upload passed on the physical pedal.
- Custom IR model20 selected and saved in scratch32D, full preset readback passed.
- All ten NAM slot names read with the recovered bit-packed metadata request.
- Prior offline regression: 53 tests passing; these supplement physical evidence.

## Remaining work

1. Confirm the new controller on a physical v6.0.5 unit. Check response
   framing and program addressing, then use an authorized scratch pair to
   confirm save, reselect, recovery, reboot and audio. Keep independent
   evidence for each observation.
2. Resolve the GEN2 model dispatch tables, selector ranges, units and the
   relationship between the reported scene field and the three parts.
   Serial order has earlier hardware evidence. Parallel routing is unqualified.
3. Compare the native graph to a QuickTone reference and the pedal display.
   Confirm COLLECTION audio read framing, then establish metadata, graph and
   selection behavior. Empty-slot clearing remains unqualified.
4. Confirm the full NAM model read and exact A2-Lite comparison on an already
   populated slot. Model selection, loading and persistence remain unresolved.
   No NAM destination has been approved.
5. Check offline QuickTone inspection against known local originals. Preserve
   the 44 opaque bytes and confirm variant and record layout before considering
   any round trip.

Private archives, original assets, hardware captures and proprietary QuickTone
resources remain outside the public implementation repository. Public tests are
synthetic. No firmware, global-settings, bootloader or DSP modification occurred.

The 109 extracted QuickTone panel control fact sets contain no graphics or
layout. Their display order cannot establish wire IDs. Keep this research
separate from the controller's writable map.
