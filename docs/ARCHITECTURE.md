# Architecture

The nested repository is the implementation source, preserved from upstream
f232231 on branch phase2-gen2-assets (based on origin/main in bprofitt/nux_gen2_mcp).
The private gen2-native-controller branch retains original capture-derived tests
and must not be pushed. Root repository holds orchestration,
hardware findings and user documentation. Reference clones are read-only sources.

- `transport.py`: dynamic matching bidirectional MIDI ports, serialized bounded
  queries, monotonic deadlines, timestamped JSONL and framed SysEx captures.
- `device.py`: qualified connection, session negotiation, preset operations,
  readback verification, patch validation and persistent destination guard.
- `protocol.py`: pure framing, identity, part validation and reused bitstream codec.
- `data/device_map.json`: inherited V5 catalogue; GEN2 additions remain unqualified.
- `assets.py`: read-only asset inspection.
- `ir.py`: pair codec, metadata/block reads, guarded backup/write/readback.
- `ir_conversion.py` and `ir_response.py` share one WAV conversion path.
  The offline response is evaluated from the actual reversed float32 samples.
- `ir_library.py` ranks WAV paths and compares candidate audio first, then
  graph bytes, using the existing block reader for every request.
- `nam.py` inspects plain and container models and reads device names.
  `nam_conversion.py` invokes the trusted converter and validates its output.
- `storage.py` bounds local JSON input, rejects duplicate fields and writes
  exclusive private files with a flush and fsync before a transfer.
- `write_policy.py` resolves normal mode or optional paired scratch limits.
- `patches.py` plans all block changes before execution. An offline proposal
  can omit disabled selectors only with a visible report. Live application
  refuses the original if any would need to be removed.
- `workflows.py` shares preset saves, paired selection, IR transfers and
  process diagnostics across both interfaces.
- `cli.py` and `server.py`: adapters sharing MG30; MCP serializes whole operations.

No background MIDI resync timer: it raced the new transaction transport and
port shutdown. Current state is polled in foreground operations instead.
Transport requests reject unrelated replies; stored reads match slot and part.
Preset writes validate all parts before sending, stop on missing ACK, commit,
and compare every payload. On failure, they report uncertainty instead of success.

Persistent transfers run with zero automatic retries. A dropped response can
leave a partially changed slot. Callers receive a recovery path, then choose
read-only comparison or explicit restoration. Preset and IR storage are
separate and cannot be treated as an atomic pair. A verified transfer says
nothing about power-cycle persistence.

Logs, original captures, purchased assets and extracted proprietary packages
stay private. Published tests contain synthetic GEN2 fixtures plus synthetic
malformed data. Original capture-derived tests remain on the private branch.

## GEN2 recovery and inspection in 0.4.0

- `tone_archive.py` combines an addressed preset and a raw paired IR under
  one checksum. It checks consistency across a read, computes a recovery
  plan and delegates each individual change to the existing guarded writer.
- `quicktone_patch.py` parses bounded local banks. `preset_diff.py` compares
  validated payloads across formats and brackets a manual action with
  position and edit-buffer reads.
- `catalogue.py` uses packaged control facts separately from the writable
  map. The extraction script records element types when available.
- `nam_readback.py` and `collection.py` provide experimental read paths
  with strict addressing and independent checksums. Neither exposes a write.
- `capture_analysis.py` reads bounded local MIDI event logs. It aggregates
  transaction results and passive control observations, without including
  addresses or payloads in the report.

The [external evidence and its limits](../research/COMMUNITY-EDITOR.md) are
tracked separately from the results of physical testing.

## Stock host workflows in 0.5.0

- `editor.py` draws a terminal view from a decoded part and the stored
  comparison. `performance.py` compiles guarded profile edits and serializes
  changes through existing controls. The MIDI callback only queues events.
  The foreground worker verifies readback and remembers observed model or
  position drift even during failures. Momentary cleanup can be blocked if
  the active sound changed.
- `qualification.py` separates current-buffer snapshots from one paired
  stored archive. It emits a stage report, with optional CLI analysis of
  a fresh capture. `bank.py` persists a bounded plan, individually checked
  tone archives and a sealed manifest. Resuming verifies the entire prefix
  against live reads.
- `reference.py` measures local windows and exposes aggregate features.
  `ir_catalogue.py` uses private SQLite storage for response measurements
  and explicit ratings keyed by normalized audio and context. `ir_recommend.py`
  ranks candidates from measured response shape, path terms and feedback.
  `ir_audition.py` renders a supplied take and checks the blind key against
  both renders and cabinet IDs. `ir_blend.py` writes a new 2,048-sample
  cabinet under the library's converted directory.
- `tone_cli.py` registers offline commands. MCP offers individual tools and
  the `match_guitar_tone` prompt. Neither path downloads remote media.
