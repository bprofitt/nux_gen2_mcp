# Native Linux user guide

Install the source distribution with `python -m pip install -e '.[dev]'` in a
virtual environment. Commands are `mg30` and `nux-gen2-mcp` (MCP stdio).
Legacy command `nux-mg30-mcp` and Python module `nux_mg30_mcp` remain supported.
For an MCP host use the absolute virtualenv Python executable with arguments
`-m nux_mg30_mcp.server`. Do not send MCP logs to stdout.

```bash
mg30 ports
mg30 connect
mg30 state
mg30 preset current --export /private/current.json
mg30 list --first 0 --last 7
mg30 select 32D
mg30 knob amp gain 35
MG30_SCRATCH_PRESET=32D mg30 save 32D --name 'My Tone'
```

Connection verifies firmware, version negotiation and decoded hardware state.
Persistent preset writes require `MG30_SCRATCH_PRESET`; every part is read back.
`--capture /private/capture-directory` records timestamped MIDI traffic.
Use `mg30 --help` for the full command list. Unknown selector/scene operations
remain disabled. Serial chain saves update all three parts and preserve other
bits; parallel routing is not exposed:

```bash
MG30_SCRATCH_PRESET=32D mg30 save-chain 32D \
  ng wah comp efx amp ir eq sendreturn mod dly rvb vol
```

See [asset workflow](ASSETS.md) for WAV conversion, IR upload/backup/selection,
slot numbering, explicit `MG30_SCRATCH_IR` guard and conversion limitations.
`mg30 nam-list` reads ten NAM names; `mg30 inspect-asset model.nam` reports
necessary static constraints. NAM conversion/upload remain unavailable.

Keep originals, backups and captures outside the public source repository.
The public fixtures are synthetic; hardware results are documented separately
in [the qualification matrix](HARDWARE-TESTS.md).
