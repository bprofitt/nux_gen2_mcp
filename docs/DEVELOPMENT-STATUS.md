# Development status — Phase 2

Baseline 176946d was checked against origin/main; no newer commits existed.
Work is on dedicated branch phase2-gen2-assets. Distribution is nux-gen2-mcp
0.2.0, with retained nux_mg30_mcp import and legacy command alias. Upstream MIT
attribution is preserved. Inherited PyPI publishing automation was removed;
server.json no longer advertises the upstream author's package or registry name.
No PyPI or MCP registry publication has occurred.

## Completed and physically tested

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

## Normal controller mode (offline implementation)

Explicit single-slot preset and IR writes now work without scratch environment
variables. Each preset write backs up its prior contents before transfer and
verifies all three readback parts. IR upload retains its full data/metadata
readback and occupied-slot backup. MCP exposes local recursive IR discovery,
inspection, matching, paired preset association and IR restoration. Scratch
restrictions remain available with `MG30_WRITE_MODE=scratch`. These changes
have offline regression coverage; physical writes with the updated server are
pending a server reload on slippy.

## Remaining work — not complete

- IR auxiliary response graph uses a neutral placeholder; native conversion is
  not claimed bit-identical to QuickTone's JUCE resampling/downmixing.
- Separate IR collection bank and transfer recovery need work. Raw occupied-IR
  restore is available; clearing an originally empty slot remains unqualified.
- Complete GEN2 catalogue/dispatch mapping, ranges/selectors/units, scene selection,
  relation to three parts and parallel routing remain unqualified. Serial block-order
  saves passed full readback and preset reload, then original chain was restored.
- NAM header inspection and slot discovery implemented; exact architecture parser,
  offline conversion is implemented; upload, selection and persistence are disabled.
  No NAM scratch slot is approved. No purchased NAM files were found.

Private archives, original assets, hardware captures and proprietary QuickTone
resources remain outside the public implementation repository. Public tests are
synthetic. No firmware, global-settings, bootloader or DSP modification occurred.

109 QuickTone panel control fact sets extracted without graphics/layout.
Model IDs remain unset until dispatch mapping is qualified; this file is not a
write allowlist. NAM inspection now checks recovered necessary lite-family
constraints, but does not claim converter or device compatibility.
