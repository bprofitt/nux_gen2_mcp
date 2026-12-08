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
- `ir_conversion.py`: bounded WAV preparation with explicit native policies.
- `nam.py`: separate bit codec, NAM metadata reads and limited binary inspection.
- `cli.py` and `server.py`: adapters sharing MG30; MCP serializes whole operations.

No background MIDI resync timer: it raced the new transaction transport and
port shutdown. Current state is polled in foreground operations instead.
Transport requests reject unrelated replies; stored reads match slot and part.
Preset writes validate all parts before sending, stop on missing ACK, commit,
and compare every payload. On failure, they report uncertainty instead of success.

Future work should split session/catalogue logic into dedicated modules as it
grows, and qualify asset transfer separately. Do not introduce a competing CLI
protocol implementation. Hardware probes use the same pure framing and transport.

Logs, original captures, purchased assets and extracted proprietary packages
stay private. Published tests contain synthetic GEN2 fixtures plus synthetic
malformed data. Original capture-derived tests remain on the private branch.
