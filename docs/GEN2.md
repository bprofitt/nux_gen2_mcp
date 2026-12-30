# GEN2 qualification notes

Target: original MG-30, USB VID:PID 1fc9:8260, internal firmware v6.0.5.
Hardware testing took place on Linux Mint using native RtMidi/ALSA.

## Compatibility warning and connection

Isolated tests found that identity `F0 43 58 00 F7` and short/full current-state
reads did not trigger the warning. Current-preset-number `F0 43 58 70 15 00 F7`
did trigger it before editor negotiation. GLOBAL dismissed it.

The official [MG-30 downloads](https://nuxaudio.com/product/mg30/) listed
QuickTone V2.6.7.16. The downloaded Windows ZIP had SHA256
`95990e1e57079439c89b13e16d19f17c1769ec0c60336b546bc7f43b4ee91f2a`.
Static analysis of its PE32 executable, function VA 0x4a5a60, showed command
62/01 built from four decimal version components, four zero bytes and F7.

```
TX F0 43 58 70 62 01 02 06 07 10 00 00 00 00 F7
RX F0 43 58 70 62 03 01 00 00 00 00 00 00 00 F7
```

After this exchange, the same preset-number read no longer triggered the warning.
The user also confirmed warning-free reconnection after a power cycle. This is
protocol compatibility negotiation; the controller does not claim to be QuickTone.

Implemented sequence: open matching ports → identity → supported firmware →
accepted editor negotiation → position → validated current-state decode.
Closing releases ports. No termination command has been established or invented.
Close/reopen and reboot/reconnect passed. Reads still worked with the warning;
untested writes without negotiation must not be assumed safe or functional.

## Preset protocol

Reuse the [V5 framing and bitstream codec](PROTOCOL.md). GEN2 replies contain
220 data bytes excluding F0/F7, and all 128 presets returned three parts each.
V4 responses contain 216 data bytes and are rejected by this codec.

Read `43 58 70 0B 00 program part 00×6` for stored presets and command 0C for
the edit buffer. Validate size, command/op, slot, part, seven-bit encoding,
name and chain permutation. Preserve unknown payload bits and all parts.
Writes use command 0B/op 01, followed by commit
`43 58 70 07 01 target target 00×6`. Every part and commit must acknowledge;
then every stored payload must match. Commit may select the destination preset.

All 14 core MCP operations passed live tests: list_midi_ports, connect,
device_state, preset_info, list_presets, select_preset, set_model, set_block,
set_knob, apply_patch, save_preset, rename_preset, backup_presets, restore_preset.
Live model changes, knob readback, scratch persistence after switching and after
power cycling were confirmed. Original evidence is retained privately.

CC79 scene 1 did not change the reported scene field. Scene selection and the
relationship between scene state and the three parts need further qualification.
Do not infer identical semantics from identical lengths or similar payloads.

## Architecture and remaining work

`transport.py` owns bounded MIDI requests/logging; `device.py` owns session and
validated operations; `protocol.py` owns pure framing/codec; `assets.py` owns
file inspection. CLI and MCP share this implementation. A background resync
timer was removed after a live shutdown race; operations refresh in foreground.

Embedded QuickTone UI resources contain new effects and parameter metadata,
but duplicate display numbering requires dispatch-table validation before
mapping new wire IDs. [Phase 2 results](HARDWARE-TESTS.md) cover per-preset
IR enumeration, backup, transfer and model 20 selection on v6.0.5. The native
transfer contains 2048 samples. The product page's 1024-sample specification
does not establish which of the transferred samples the DSP uses.
QuickTone contains NAM WaveNet/SlimmableContainer/lite-family parser diagnostics
and binary .namb handling, so arbitrary .nam byte uploads must not be assumed.
