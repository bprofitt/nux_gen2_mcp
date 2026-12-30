# Community editor findings for the original MG-30

Reviewed on 2026-12-30 against
[P13r00/scissors at 29be9da](https://github.com/P13r00/scissors/tree/29be9dac86094f74d2c0a280065e42141ee80dbc).
The [author's announcement](https://www.reddit.com/r/NuxMG30/comments/1yrappj/nux_mg30_scissors_firmware/)
describes an unofficial beta initially tested on the author's own device.
The project includes custom firmware and a Linux editor. Its firmware
extensions include free parallel routing, groups of footswitch actions
and configurable expression mappings. They provide no evidence that
stock v6.0.5 implements those extensions.

## What the public editor contributes

The controller implements the following file and protocol observations
independently. The linked GPLv3 code is an external reference. No Scissors
source, software or firmware artifacts are packaged or executed here.

| Reference | Use in this project | Limit |
|---|---|---|
| [Preset records](https://github.com/P13r00/scissors/blob/29be9dac86094f74d2c0a280065e42141ee80dbc/tools/preset.py) | Offline QuickTone inspection, diff and IR analysis | Synthetic records only. File structure cannot prove device identity. |
| [NAM read operation](https://github.com/P13r00/scissors/blob/29be9dac86094f74d2c0a280065e42141ee80dbc/tools/mg30_nam.py) | Experimental read of a complete slot and comparison with local A2-Lite weights | Confirm the complete response header, final length and padding on a stock pedal. |
| [Collection and display observations](https://github.com/P13r00/scissors/blob/29be9dac86094f74d2c0a280065e42141ee80dbc/tools/mg30_ir.py) | Read-only COLLECTION audio and an optional native display curve for prepared paired IRs | Unknown COLLECTION metadata and graph readback. The curve is an approximation. |
| [Terminal editor](https://github.com/P13r00/scissors/blob/29be9dac86094f74d2c0a280065e42141ee80dbc/tools/mg30tui.py) | Observe incoming CC80, compare manual changes with position reads, constrain COLLECTION reads to 64 addresses | A notification does not establish a command or a part mapping. |
| [QuickTone model lists](https://github.com/P13r00/scissors/blob/29be9dac86094f74d2c0a280065e42141ee80dbc/tools/data/model_ids.md) | [Catalogue discrepancies](PROTOCOL-GEN2.md) | Different device variants and ambiguous labels. |

## Hardware boundary

Use the original stock unit for [read-only qualification](../docs/HARDWARE-TESTS.md).
Full NAM and COLLECTION reads are opt-in operations. Normal connection,
preset browsing and IR management do not run them. Identification checks
the returned model and version strings. They cannot establish firmware
provenance if a modified device returns the same strings. There is no
firmware installation, custom firmware support or new asset write protocol.

The [stock feature comparison](../docs/STOCK-FEATURES.md) maps Scissors
v0.3.0 goals to 0.5.0 controller operations, stock pedal features and
unsupported changes. The external MIDI gestures are interpreted on Linux.
They provide no evidence for a new command on the MG-30.
