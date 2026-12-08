# NAM protocol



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
Further conversion entry points: b22d00, b23250, b23750, 5a6900; transfer4ae040.
No speculative model writes or fabricated NAMB headers have been sent.
