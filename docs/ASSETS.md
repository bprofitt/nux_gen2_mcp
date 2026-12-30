# GEN2 asset workflow

For measurements, listener ratings, local reference windows, blind auditions
and fixed two-cab blends, start with the [tone matching guide](TONE-MATCHING.md).
An `audio_id` identifies peak-normalized cabinet samples for ranking. Use
`ir-match` on a prepared file for actual pedal bytes and graph equality.

## Choose a cabinet offline

```bash
mg30 ir-discover '4x12 V30 SM57' --limit 8
mg30 inspect-asset /private/IRs/original/cab.wav
mg30 ir-prepare /private/IRs/original/cab.wav /private/IRs/converted/cab.json
mg30 ir-response /private/IRs/converted/cab.json --output /private/cab.svg
```

Set `MG30_IR_LIBRARY` to the directory containing your WAVs. Search ranks
distinct terms in folder and file names, ignoring separators such as the dash
in SM-57. Filename hits break ties. Results show which terms matched.
A name match alone says nothing about the sound or validity of the file.
MCP `inspect_ir_candidate` checks a file inside the library.
For an in-library source, omitting the preparation output creates a new file
under `converted/`, mirroring the source folders and including normalization
in its filename. Both interfaces return the output path.

`ir-response` and MCP `ir_response` accept a source WAV, a prepared JSON file
or an occupied raw backup. They also accept a tone archive, a COLLECTION
audio snapshot or a QuickTone file. For a multi-record file, use
`mg30 ir-response /private/bank.mg30patch --preset 32C`. They return 8 to 2048 logarithmically spaced
measurements from 20 Hz to 20 kHz and an optional SVG. The curve shows
magnitude in dB relative to a unit impulse, floored at −180 dB. WAV analysis
uses the native conversion with no normalization. Prepared files include
their actual conversion gain. The curve describes the 2048 samples sent. A speaker, room and the pedal's DSP
can all change the sound you hear.

## Check the paired slot and save

On the original v6.0.5 pedal, each preset's program number is also its
zero-based custom IR slot. For example, 32C uses 126 and 32D uses 127.
Start with a read-only comparison.

```bash
mg30 ir-match /private/IRs/converted/cab.json --preset 32D
mg30 ir-info 127
mg30 ir-backup 127 /private/backups/ir127.json
```

`find_matching_ir` accepts the same optional `preset`. Omit it to check a
range. Comparisons start with the first audio taps, which are at the end of
the reversed wire buffer. A different block rules a slot out immediately.
A match requires all audio and auxiliary bytes, regardless of the IR name.

| Paired action | Meaning |
|---|---|
| `reuse` | Audio and graph bytes match. No upload is needed. |
| `reuse_audio_different_graph` | Audio matches. Reuse it if the graph difference is acceptable. |
| `upload` | The paired IR slot reports empty. Its preset may still contain a valuable tone. |
| `replacement_requires_approval` | The paired slot contains different audio. Changing it affects that preset. |

Only upload if needed. The following example changes slot 127 and saves 32D.
`--replace` explicitly permits replacing an occupied IR. Leave it off when
targeting an empty slot. Select the destination before editing the tone.
Selection discards unsaved edits.

```bash
mg30 ir-upload 127 /private/IRs/converted/cab.json --name 'My Cabinet' --replace
mg30 select 32D
mg30 ir-select 127
mg30 save 32D --ir-slot 127 --name 'My Cabinet Tone'
```

MCP `upload_ir` uses `replace=true` for authorized replacements. Providing
`backup_file` is optional. Exact content and metadata are reused without a
write. `select_custom_ir` edits the active buffer. `save_preset_with_ir` saves
one preset and verifies the paired model. If the custom cabinet is already
enabled, the controller skips reselecting it to preserve level and filter
edits. The collection bank and cross-slot references remain unqualified.

## Verification and recovery

A transfer first saves an exclusive backup in `MG30_DATA_DIR/backups` or at
the chosen new path. New backups include a second checksum covering the slot,
raw metadata, audio and graph. Legacy v1 backups remain readable. An explicit
MCP `backup_ir` call with `output` writes a private file and returns a summary.
Omit `output` only if returning the complete raw data to the client is intended.
MCP accepts a bare backup filename in the backup directory or an absolute path.
Use an absolute path for prepared files if names overlap.

After a timeout, stop and retain the reported stage and backup path. Reconnect
and compare before deciding whether to restore. The verification commands
do not change the pedal. CLI verification exits 1 on a mismatch.

```bash
mg30 ir-verify 127 /private/IRs/converted/cab.json
mg30 ir-verify 127 /private/backups/ir127.json
```

The result separates audio, graph and metadata. A prepared file checks
occupancy because the name is assigned on upload. A raw backup checks all
36 metadata bytes. To put the old **occupied** slot back, run
`mg30 ir-restore 127 /private/backups/ir127.json --replace` or call
`restore_ir` with `replace=true`. This also backs up the current slot.
Restoration preserves raw name bytes, padding and graph data. Clearing a
previously empty slot is unqualified. There is no automatic rollback.
Power-cycle persistence needs a separate verification after reconnecting.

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

Use `mg30 ir-prepare /private/IRs/cab.wav --graph response` or MCP
`prepare_ir(graph="response")` for an approximate 600-column frequency
display. This creates a separate `.response.json` in the configured library.
The default `neutral` preserves previous behavior. Both policies produce
identical samples for the same source and normalization. The display curve
is checked against the audio on load. The local SVG is independent of the
display policy. Neither the pedal display nor the effective processing
length has been verified for this new curve.

## Check COLLECTION audio

```bash
mg30 collection-read 0 --output /private/collection0.json
mg30 collection-read 0 --source /private/collection0.json
mg30 ir-response /private/collection0.json --output /private/collection0.svg
```

This experimental read accesses one zero-based COLLECTION slot (0..63).
It compares all 8192 audio bytes with a previous snapshot, a prepared IR,
or an occupied per-preset IR backup. It cannot determine the cabinet name,
occupancy or display graph. The snapshot is suitable for analysis only.
No collection selection or replacement is enabled.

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

## NAM inspection and read-only device access

`mg30 nam-list` and MCP `list_nam_slots` read ten names and preserve raw
metadata. `inspect-asset` and `inspect_asset` inspect JSON NAM and binary NAMB.
For a SlimmableContainer, use `offline_conversion_candidates` and the per-child
errors to choose a `--submodel`. Static checks do not enable device loading.
NAM upload, selection and persistence are disabled.

QuickTone VA4ae920 builds command58/00 with a 148-byte raw request: byte0 type0,
byte1 slot0..9, byte2 subcommand4, remaining bytes zero. It uses a different
little-endian continuous 8-to-7-bit codec (VA4a49e0/4a4a80). Hardware responses
contain 140 decoded bytes: a 12-byte header with payload length128 and names at
byte12 (32-byte field). All ten slots responded on the tested device.

The NAMB parser VA b250c0 requires at least32 bytes, version uint16LE at4 equal1,
weights offset uint32LE at12, count at16. It infers channels C in1..128 from
count `179*C*C+86*C+2` and loads float32 weights. This describes the recovered
header reader. Independent validation of an offline A2-Lite container also
checks magic, CRC32, section layout, topology, sample rate and weights.

## Native NAM conversion (offline qualified)

`mg30 nam-convert SOURCE.nam OUTPUT.namb --submodel 0` and MCP `convert_nam`
use TONE3000's MIT-licensed `nam2namb` converter.
Set `MG30_NAM2NAMB` to that trusted executable, or install it on PATH. The tool
selects a SlimmableContainer child by index, uses a temporary copy, preserves the
original and refuses to overwrite output. It requires the A2-Lite topology,
3 channels, 1,871 weights and 48 kHz. A2-Full and other architectures are rejected.
Output is independently checked for CRC32, complete supported topology, bounds,
finite weights, and exact float32 agreement with the source model.

Build the existing converter on Linux (g++ with C++20 required):

```
git clone https://github.com/tone-3000/nam-binary-loader.git
git -C nam-binary-loader checkout 92c9e85bb7903ccbfd3264d3f7bcb5fee6c0892d
git clone https://github.com/sdatkinson/NeuralAmpModelerCore.git
git -C NeuralAmpModelerCore checkout 91d7a1391d01f7081c055560393658828ba825ce
git -C NeuralAmpModelerCore submodule update --init Dependencies/eigen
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
**NAM upload and selection remain disabled.** The silent synthetic fixture
only tests parsing. No persistent NAM slot has been approved.

## Compare a NAM slot with a local model

```bash
mg30 nam-list
mg30 nam-backup 0 /private/amp0.json
mg30 nam-inspect /private/amp0.json --source /private/model.nam --submodel 0
mg30 nam-verify 0 /private/model.namb
mg30 nam-verify 0 /private/amp0.json
```

Slot 0 is the first of ten USER AMP locations. Full readback is experimental.
The backup includes metadata and all 8192 bytes. The controller checks that
the slot metadata is stable throughout the read. Missing, truncated or
misaddressed chunks cannot produce a backup. `nam-inspect` is offline.
`nam-verify` reads the pedal. Either command accepts a backup, validated A2-Lite
NAMB or eligible 48 kHz NAM as the reference. Comparisons with a model cover
1871 little-endian float32 weights and all 708 zero padding bytes. Comparisons
with a backup include the item type and metadata apart from the slot address.
A byte match does not establish whether the pedal can load or play a model.
An all-zero snapshot is flagged separately. Never publish model backups.
