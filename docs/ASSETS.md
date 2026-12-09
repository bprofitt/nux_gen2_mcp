# GEN2 asset workflow (0.2.0)

## Qualified IR operations

The original MG-30 on firmware v6.0.5 has been tested with the native CLI and
actual MCP stdio server. All 128 per-preset IR metadata records were read.
Slot 127 was explicitly approved, backed up, written and fully read back.
A synthetic half-amplitude impulse survived a physical power cycle with exact
main/auxiliary bytes. A purchased 48 kHz mono PCM24 IR was prepared and uploaded
with exact readback. The purchased IR also survived reboot byte-for-byte, and the user confirmed
normal cabinet-filtered guitar sound.

```bash
mg30 ir-list
mg30 ir-info 127
mg30 ir-backup 127 /private/backups/ir127.json
mg30 ir-prepare /private/IRs/original/cab.wav /private/IRs/converted/cab.json
MG30_SCRATCH_IR=127 mg30 ir-upload 127 /private/IRs/converted/cab.json \
  --name 'My Cabinet' --backup /private/backups/ir127-before-upload.json
mg30 select 32D
mg30 ir-select 127
MG30_SCRATCH_PRESET=32D mg30 save 32D --name 'My Cabinet Tone'
```

Slot numbers are zero-based. QuickTone imports per-preset IRs using its current
program index; slot 127 corresponds to preset 32D. `ir-select` requires matching
current preset and occupied IR metadata. It selects model 20 (Third-party), then
checks readback. It does not silently save or assign a different preset's IR.
The separate QuickTone IR collection bank remains unqualified.

MCP tools: `list_ir_slots`, `ir_slot_info`, `backup_ir`, `prepare_ir`, `upload_ir`,
`select_custom_ir`. CLI and MCP share the same implementation. `backup_ir`
returns the complete JSON data; `ir-backup` writes an exclusive new local file.
Every upload saves an exclusive backup before sending any writes. ACKs are
insufficient: name/status, every audio byte and every auxiliary byte must match.
If a transfer fails, keep that backup; automatic rollback is not yet implemented.

## Conversion policy and limits

Native source formats: mono/stereo WAV PCM8/16/24/32 or float32/64, sample rates
8–384 kHz, file size at most 64 MiB. Stereo is averaged. SciPy polyphase resampling
produces 48 kHz; the first 2048 samples are retained and short inputs zero-padded.
Samples are reversed and serialized as little-endian float32 for the pedal.

Default spectral normalization follows the recovered QuickTone formula:
16384-point transform, magnitude extrema over bins 136..1023, gain equal to
`1/sqrt(min_magnitude * max_magnitude)`. `--normalization peak` and `none` are
explicit alternatives. Silence, non-finite data and unstable/excessive gain are
rejected. Native resampling/downmixing is not claimed bit-identical to JUCE.
Original files are never modified. The prepared JSON records policy and hashes.

**Graph limitation:** the 600 auxiliary uint16 values are currently a neutral
flat display placeholder. Audio data is converted; QuickTone's visual response
curve is not reproduced yet. No acoustic-equivalence claim follows from MIDI
readback. Device processing length may differ from the 2048 samples transferred.

## Wire evidence

QuickTone Windows 2.6.7.16, SHA256
`95990e1e57079439c89b13e16d19f17c1769ec0c60336b546bc7f43b4ee91f2a`.
Executable and extracted resources are not distributed.

- Pair codec VA 4a4910/4a4970: each two raw bytes form a big-endian uint16,
  emitted as 2+7+7 bits. This preserves the raw struct's byte order.
- Metadata: 09/00 + slot + seven zeros. Reply 09/02 + slot + 54 packed bytes,
  decoding to uint32 status and 32-byte name. Observed status 0 empty, 1 occupied.
- Main: 10/00 + packed `<HH` slot/offset + two zeros. Each 10/02 response has
  132 raw bytes: header plus 32 float32 values. Offsets 0..2016 step32.
- Auxiliary: 11/00 uses the same header; offsets 0..576 step64. Each response
  carries 64 uint16 values; only 24 values in the final block are retained.
- Writes use operation01 with the same block payload and operation03 ACKs.
  Import order recovered at VA58860c..58878e: main, metadata, auxiliary.
  Complete synthetic data persisted without a separate commit request.
  No additional checksum appears in these recovered frames; host SHA256 verifies
  prepared assets/backups but is not a device wire checksum.
- Conversion VA4aa4a0, normalization VA4aa290, transform setup VA4a47cb.
- Main read/write VA4ab340/4aa700; auxiliary VA4aaea0/4aaa40.

## NAM: read-only support

`mg30 nam-list` / MCP `list_nam_slots` read ten names and preserve raw metadata.
`inspect-asset` accepts JSON `.nam` and provides limited `.namb` header inspection.
Model conversion, upload, selection and persistence are **not implemented**.
No persistent NAM destination has been approved.

QuickTone VA4ae920 builds command58/00 with a 148-byte raw request: byte0 type0,
byte1 slot0..9, byte2 subcommand4, remaining bytes zero. It uses a different
little-endian continuous 8-to-7-bit codec (VA4a49e0/4a4a80). Hardware responses
contain 140 decoded bytes: a 12-byte header with payload length128 and names at
byte12 (32-byte field). All ten slots responded on the tested device.

The NAMB parser VA b250c0 requires at least32 bytes, version uint16LE at4 equal1,
weights offset uint32LE at12, count at16. It infers channels C in1..128 from
count `179*C*C+86*C+2` and loads float32 weights. This is only header inspection:
magic, architecture validation, conversion and device constraints remain open.
Generic LSTM/ConvNet classes elsewhere in QuickTone do not establish support.

## Native NAM conversion (offline qualified)

`mg30 nam-convert SOURCE.nam OUTPUT.namb --submodel 0` and MCP `convert_nam`
reuse TONE3000's MIT-licensed `nam2namb`, rather than reimplementing its converter.
Set `MG30_NAM2NAMB` to that trusted executable, or install it on PATH. The tool
selects a SlimmableContainer child by index, uses a temporary copy, preserves the
original and refuses to overwrite output. It requires the A2-Lite topology,
3 channels, 1,871 weights and 48 kHz. A2-Full and other architectures are rejected.
Output is independently checked for CRC32, complete supported topology, bounds,
finite weights, and exact float32 agreement with the source model.

Build the existing converter on Linux (g++ with C++20 required):

```
git clone https://github.com/tone-3000/nam-binary-loader.git
git clone --recurse-submodules https://github.com/sdatkinson/NeuralAmpModelerCore.git
g++ -std=c++20 -O2 -Inam-binary-loader -INeuralAmpModelerCore \
  -INeuralAmpModelerCore/Dependencies/nlohmann \
  -INeuralAmpModelerCore/Dependencies/eigen \
  nam-binary-loader/tools/nam2namb.cpp NeuralAmpModelerCore/NAM/activations.cpp \
  -o nam2namb
export MG30_NAM2NAMB="$PWD/nam2namb"
```

Tested revisions are recorded in tests/fixtures/NAM-PROVENANCE.md. For regression
including the actual converter, set MG30_NAM2NAMB when running pytest.

The published synthetic fixture and a public MIT-licensed NAMCore A2 example
converted successfully on Linux. No Windows application or service is required.
**NAM upload/selection remain disabled:** container conversion is not evidence
of pedal loading. Full model-weight backup/readback is still unresolved, and
no persistent NAM slot has been approved. The silent synthetic fixture is for
parser tests, not an audible amp test.
