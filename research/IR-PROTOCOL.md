# GEN2 IR protocol evidence

## Qualified IR operations

The original MG-30 on firmware v6.0.5 has been tested with the native CLI and
actual MCP stdio server. All 128 per-preset IR metadata records were read.
Slot 127 was explicitly approved, backed up, written and fully read back.
A synthetic half-amplitude impulse survived a physical power cycle with exact
main/auxiliary bytes. A purchased 48 kHz mono PCM24 IR was prepared and uploaded
with exact readback. The purchased IR also survived reboot byte-for-byte, and the user confirmed
normal cabinet-filtered guitar sound.

Slot numbers are zero-based. QuickTone imports per-preset IRs using its current
program index; slot 127 corresponds to preset 32D. `ir-select` requires matching
current preset and occupied IR metadata. It selects model 20 (Third-party), then
checks readback. It does not silently save or assign a different preset's IR.
The separate QuickTone IR collection bank remains unqualified.

## Host behavior in 0.3.0

See the [asset guide](../docs/ASSETS.md) for updated commands and conversion
policy. The new host compares reversed audio blocks starting at sample offset
2016. Only a complete comparison of all 8192 audio bytes and 1200 auxiliary
bytes counts as a payload match. Raw restore preserves all 36 metadata bytes.
Host-side SHA-256 covers both payloads and an additional digest also covers
the original slot and metadata. No extra checksum is transmitted.

Write acknowledgements are checked against the 13-byte synthetic envelopes
excluding F0 and F7. The physical ACK lengths need confirmation. Unknown
status or address fields inside the ACK have no inferred semantics. A full
readback confirms the result. Transfers never resume automatically from an ACK.

The SVG and JSON response are computed offline from the transferred samples.
They leave the auxiliary values unchanged. The native WAV converter still
uses 600 repetitions of 152 for the graph. The original QuickTone graph
mapping remains unknown.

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

## Optional display curve and COLLECTION audio in 0.4.0

The [community editor reference](COMMUNITY-EDITOR.md) describes 600 logarithmic
columns from 20 Hz to 22050 Hz over a 60 dB range, with a peak of 305.
The opt-in native implementation uses a 524288-point FFT of the final float32
samples. For each column it takes the largest magnitude, expresses it relative
to the global in-band peak and rounds the top 60 dB into 0..305. The result
uses 600 little-endian uint16 values. This approximation is labeled
`native-response-v1`. Loading a prepared file recomputes the curve and checks
its bytes. The neutral default and existing files remain supported.

Separate bank reads use command 6A, read operation 00 and the same paired
address codec as command 10. Slots 0..63, sample offsets 0..2016 step 32.
Each response must have operation 02, an exact address and a canonical
128-byte decoded payload. One complete read takes 64 replies. Snapshots
bind the slot and audio with a host checksum. Collection metadata, graph
readback, selection and writes remain unqualified. Never treat an audio-only
snapshot as a restorable paired IR. No stock hardware test of 6A is recorded.

## Offline ranking and capture checks in 0.5.0

Matching and auditions use a peak-normalized 2,048-tap fingerprint to
group WAVs. This is separate from the exact prepared audio and graph used
for device readback. The bank reader uses the existing paired-slot backup
path. An audited qualification expects two stored snapshots totaling four
metadata reads, 128 audio blocks and 20 graph blocks. A separately requested
COLLECTION comparison adds 128 audio blocks across two passes. These are
test expectations. No new IR write framing has been inferred.

## Listener preferences and recorded comparisons in 0.6.0

Shape-based recommendations use normalized library responses and explicit
ratings from the same pickup context. They change ranking only. History
compares paired cabinet audio, graph and metadata separately. A measured
tone match never authorizes selecting or replacing a cabinet.
