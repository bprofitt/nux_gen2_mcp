# NUX GEN2 MCP and native Linux controller

Native Python CLI and MCP server for the **original NUX MG-30 running GEN2
firmware v6.0.5**. Based on [voronkovd/nux-mg30-mcp](https://github.com/voronkovd/nux-mg30-mcp),
preserving its MIT license and history through `f232231`.

## Install and run

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/mg30 ports
.venv/bin/mg30 connect
.venv/bin/mg30 state
.venv/bin/mg30 preset current --export current.json
.venv/bin/mg30 list --first 0 --last 7
.venv/bin/mg30 select 32D
.venv/bin/mg30 knob amp gain 35
MG30_SCRATCH_PRESET=32D .venv/bin/mg30 save 32D --name 'My Tone'
```

Connect the pedal through USB MIDI. ALSA ports are discovered dynamically.
No Windows, Wine or VM is needed. If python-rtmidi must build from source on
Debian/Ubuntu, install the ALSA development headers and a C++ build toolchain.

Run the MCP stdio server with `.venv/bin/nux-mg30-mcp`, or configure an MCP host
to run the absolute `.venv/bin/python` path with arguments
`["-m", "nux_mg30_mcp.server"]`. Optional environment variables:

| Variable | Purpose |
|---|---|
| `MG30_PORT` | Port-name substring when discovery is ambiguous |
| `MG30_DATA_DIR` | Backup and patch directory |
| `MG30_CAPTURE_DIR` | Private timestamped MIDI captures |
| `MG30_SCRATCH_PRESET` | Single permitted persistent-write destination, e.g. `32D` |

## Qualified functionality

- Identity, firmware identification, editor-version negotiation and decoded state
  are required for a successful connection. Port-open success alone is insufficient.
- Current and stored preset reads; enumeration; full backups; individual raw/JSON
  export/import; naming; known-model, block and ordinary knob edits.
- Patch validation before edits; readback after changes; save/rename/restore with
  all three payloads verified. Persistent writes require an explicit scratch slot.
- Bounded transactions, explicit errors, timestamped JSONL and binary SysEx logging.
- Read-only WAV IR and JSON NAM metadata inspection.

Live hardware acceptance on v6.0.5 covered all 14 requested core MCP operations.
A scratch save survived preset switching and a physical power cycle with identical
payloads. The compatibility warning was resolved by recovering QuickTone's editor
negotiation from static analysis. See [GEN2 protocol notes](docs/GEN2.md).

## Current limits

The model catalogue is inherited from V5. GEN2 additions and selector ranges are
not fully qualified. Selector writes and scene switching are disabled; the
reference scene command failed live readback. Signal-chain editing is not exposed.
IR/NAM conversion, slot listing and upload remain unfinished; inspection does not
mean an asset is device-compatible. V4 and unknown firmware are rejected.
V5.0.2 is retained as a codec target but was not hardware-tested in this work.

Run `.venv/bin/python -m pytest -q` for offline tests. Distributed preset fixtures
are synthetic; private hardware captures, presets, IRs, NAM files and proprietary
QuickTone packages are not included. Do not treat simulated tests as hardware proof.

This project is unofficial and is not affiliated with NUX or Cherub Technology.
[Original upstream documentation](docs/UPSTREAM-README.md) describes the V5 base;
its broader write/selector claims do not override the restrictions above.
