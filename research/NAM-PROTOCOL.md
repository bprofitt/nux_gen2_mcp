# NAM protocol

`mg30 nam-list` and MCP `list_nam_slots` read ten names and preserve raw
metadata. Offline inspection reports necessary constraints separately from
A2-Lite conversion eligibility. A SlimmableContainer includes a summary for
each child and the indices of candidates. The pinned NAMCore A2 example
produced byte-identical converted child 0 output using the installed
controller on Python 3.10 and 3.13. Its A2-Full child was excluded.
These are host-side results only. Upload, selection and persistence remain
disabled. No persistent NAM destination has been approved.

QuickTone VA4ae920 builds command58/00 with a 148-byte raw request: byte0 type0,
byte1 slot0..9, byte2 subcommand4, remaining bytes zero. It uses a different
little-endian continuous 8-to-7-bit codec (VA4a49e0/4a4a80). Hardware responses
contain 140 decoded bytes: a 12-byte header with payload length128 and names at
byte12 (32-byte field). All ten slots responded on the tested device.

The NAMB parser VA b250c0 requires at least32 bytes, version uint16LE at4 equal1,
weights offset uint32LE at12, count at16. It infers channels C in1..128 from
count `179*C*C+86*C+2` and loads float32 weights. Header inspection alone
cannot establish compatibility. The independent converter validation is
described below. Generic LSTM and ConvNet classes elsewhere in QuickTone
do not establish support.

## Necessary JSON constraints recovered with Ghidra

Parser b24470 selects a WaveNet or a WaveNet submodel from SlimmableContainer.
Validator b23840 checks the first layer group: kernel sizes are fourteen6s,
two15s and seven6s. Dilations are
`1,3,7,17,41,101,239,1,3,7,17,41,101,239,1,13,1,3,7,17,41,101,239`.
The head requires kernel16/output1/bias true; layer1x1 active, head1x1 inactive,
bottleneck equal to channels. Activation validator b2ee30 checks LeakyReLU with
negative_slope0.01. JSON weights are converted to float32 without proving that
this is the final device transfer representation. These necessary checks are
implemented in inspection; passing them never enables model upload.

Private decompilation project remains under research/quicktone/ghidra-project.
Import parser: b24470/b250c0; transfer4ae040. Earlier conversion candidates were not sufficient to establish a converter.
No speculative model writes or fabricated NAMB headers have been sent.

## Independent format reference and conversion

The recovered kernel/dilation pattern is A2-Lite (3 channels, 1871 weights),
independently corroborated by NAMCore's A2 example and TONE3000's embedded reader:
https://github.com/tone-3000/embedded and
https://github.com/tone-3000/nam-binary-loader.
Both are MIT licensed; their source remains in private local research checkouts.
The shared library now wraps the upstream Linux converter and independently
validates the resulting NAMB. Public fixtures are locally generated silence.
NAMB magic is uint32LE 0x4E414D42 (on-disk bytes 42 4d 41 4e); CRC32 covers the
whole file with bytes24..27 omitted. Model metadata and complete A2-Lite topology
are validated before an output file is created. This does not enable uploads.

QuickTone UI import at5a4fd2 splits raw float32 weights across two zero-initialized
4096-byte buffers. Transfer4ae040 uses command58/01, a 12-byte raw header with
kind/slot/subcommand/model type at0..3, offset at4 and total length8192 at8.
Helper4a4b10 packs at most136 payload bytes plus header into continuous7-bit
encoding. Metadata writes4ae580 use subcommands3/5; reads4ae2c0 use4/2.
No wire checksum is established; NAMB's file CRC is not a proven transfer CRC.
The earlier QuickTone analysis only established metadata reads. A metadata
response cannot verify the weights.
5a6900 is a path comparison utility, not a model converter.

## Experimental full readback in 0.4.0

The [public Linux editor](COMMUNITY-EDITOR.md) documents a distinct
subcommand 0 weight read. The controller sends only read operation 00 on
command 58. One 148-byte decoded request holds kind 0, slot 0..9, subcommand
0, type 0, a little-endian uint32 byte offset, uint32 total 8192 and 136
zeros. The same continuous 8-to-7-bit LSB codec is used as for metadata.

The host requires data operation 02, a matching kind, slot, subcommand,
offset and total, canonical packing and the same response type throughout.
These are acceptance conditions pending a real stock capture. It requests
60 full 136-byte blocks and the remaining 32 bytes at offset 8160. A fixed
final buffer must have zero padding. Skipped offsets, changing metadata or
malformed replies abort the backup. There is no implicit zero fill for data
that never arrived. Separate metadata reads bracket all 61 chunks.

Comparison to a model takes the 1871 selected float32 weights in little-endian
order and 708 trailing zeros. It excludes NAMB file headers. Backup-to-backup
comparison also checks the item type and metadata, allowing the slot address
to differ. A silent all-zero payload is possible and is flagged. Neither a
match nor the local SHA-256 digest proves a playable or persistent model.
There is no selection, upload or restoration operation for NAM slots.

## Optional read audit in 0.5.0

The stock qualification command can compare two full snapshots of one
known populated slot. The expected request counts for these passes are
four metadata reads and 122 model reads. Inspect the final block length,
padding and local weight comparison independently. Source checks remain
optional, and results without a reference cannot qualify compatibility.
There is no NAM write operation.

## Recording workflows in 0.6.0

Reamping uses the current sound. A recorded return cannot establish the
architecture, source or compatibility of a loaded model. Automatic search
does not load or choose a NAM or alter its stored data. The existing
experimental reads remain separate from audio qualification.
