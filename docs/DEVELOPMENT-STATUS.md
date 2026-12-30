# Development status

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
3. Establish the auxiliary graph encoding, separate collection bank and
   empty-slot clearing protocol. A local response plot is available.
   Transfers stop on uncertainty and require explicit recovery.
4. NAM model selection, loading and persistence require a reliable full-weight
   readback and separate destination approval. No slot has been approved.

Private archives, original assets, hardware captures and proprietary QuickTone
resources remain outside the public implementation repository. Public tests are
synthetic. No firmware, global-settings, bootloader or DSP modification occurred.

The 109 extracted QuickTone panel control fact sets contain no graphics or
layout. Their display order cannot establish wire IDs. Keep this research
separate from the controller's writable map.
