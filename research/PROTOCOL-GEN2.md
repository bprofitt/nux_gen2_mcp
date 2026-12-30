# GEN2 protocol evidence

Target: original MG-30, internal v6.0.5. Upstream codec from f232231 reused.
V4 responses contain 218 framed bytes; GEN2 responses contain 222.
The reused V5 codec decoded names, models and chain permutations consistently
with physical readback. Private preset contents are not distributed.
V4 does not decode correctly with this layout and is rejected.

## Confirmed reads and writes

All data below exclude F0/F7. Header: `43 58 70`.

| Operation | Body after header | Evidence |
|---|---|---|
| Position read | `15 00` | 13 data-byte response; program at data[5], scene field data[8] |
| Stored preset read | `0B 00 program part 00×6` | All 128 × 3 parts read |
| Edit buffer read | `0C 00 program part 00×6` | Parts 0,1,2 read |
| Stored write | `0B 01 target part payload` | Scratch 32D only, all 3 ACKs |
| Commit | `07 01 target target 00×6` | ACK, all-part readback, switch and power-cycle persistence |

Read parts have exactly 220 data bytes. Validate command/op, requested stored
program, part index, seven-bit data, name and chain permutation. Payload
starts at data[7]. Slot bit offset `6 + 21*(slot//2) + 8*(slot%2)` remains
consistent with these captures. Preserve unknown bits and all three parts.
Payload equality verified after reload and reboot; ACK alone is insufficient.
Commit can select the destination preset (observed Program Change 127).

## Live controls and unresolved semantics

CC24 amp gain 15→16→15 read back correctly. AMP switch CC3 selects Jazz Clean
1 and Dual Rect 16 with readback. DLY toggle and multi-setting patch were
tested through MCP. Current values are refreshed from the pedal, not inferred
from sent CCs. Protocol support means these qualified operations; it is not a
claim that every model/selector/asset format is implemented.

Reference CC79 scene 1 did NOT change the reported scene from 0. Scene switching
is disabled; captures `diagnostics/scene1` and `scene0`. Interpretation of
the position scene field and scene-part relationship needs a physical scene
change capture. Do not silently assume every part has identical semantics.

The device map is still the upstream V5 catalogue for known models. Unknown
model numbers remain visible as #N; unknown writes and selector writes are
restricted. Embedded QuickTone JSON resources contain new effects and knob
metadata, but duplicate display numbers exist (e.g. FULL-OD HP 15/16), so UI
order must not be blindly converted into wire IDs. Next work: resolve model
dispatch tables, validate ranges, scene selection and chain-edit commands.

Portable fixtures in the nested repository replace private preset names.
Original captures and backups remain private and excluded from root Git.

### Comparing stock model numbers across MG-30 variants

The [Scissors QuickTone notes](https://github.com/P13r00/scissors/blob/29be9dac86094f74d2c0a280065e42141ee80dbc/tools/data/model_ids.md)
distinguish the original MG-30 editor list (type 1, 38 amps) from the MKII
list (type 7, 44 amps). The notes also cite firmware 1.0.5. Our target is the
original pedal running GEN2 6.0.5. These comparisons suggest what to verify
on that pedal and grant no additional write access.

| Block | Evidence and limits |
|---|---|
| EFX and DLY | QuickTone list A and the [firmware table](https://github.com/P13r00/scissors/blob/29be9dac86094f74d2c0a280065e42141ee80dbc/tools/data/block_models.tsv) agree on Touch Wah at 15, Full-OD through Turbo OD at 16–20, Duotime at 7 and Phi Delay at 8. List B omits Touch Wah and Duotime, moving Full-OD to 15 and Phi Delay to 7. |
| AMP and MOD | Amps 36–38 repeat or vary earlier names. MOD 15 reads SUOCTAVE in the editor and MONO OCT in the table. The labels alone cannot identify the model reliably. |
| WAH | The table numbers the five effects from 0, while the editor starts at 1 after bypass. |
| IR | The [reference preset parser](https://github.com/P13r00/scissors/blob/29be9dac86094f74d2c0a280065e42141ee80dbc/tools/preset.py) uses six model bits and bit 6 for bypass. Its hypothetical cabinet permutation assigns Swamp Thang to 9, whereas our inherited map uses 21. |

## Host checks added in 0.3.0

The controller matches the requested program and part even for 0C data.
It rejects mixed-source snapshots. Every stored write uses a bounded query
without automatic retries, followed by a comparison of all three payloads.
The accepted ACK length of 13 data bytes is based on the synthetic fixtures.
Confirm that length and the 0C program echo against physical captures.
Commit ACK payload fields beyond the command and operation remain uninterpreted.

An already active model 20 is kept when saving a paired IR, avoiding a switch
that might reset cabinet level and filters. The check uses the existing
current-buffer read path and makes no additional scene-equivalence claim.

## Offline comparison and scene observation in 0.4.0

A GEN2 QuickTone file is interpreted as 1–128 distinct 9902-byte records,
based on the [community editor](COMMUNITY-EDITOR.md). Offsets are bytes
from the start of each record. Programs are zero-based.

| Start | Length | Interpretation |
|---|---|---|
| 0 | 4 | Little-endian program |
| 4 | 426 | Three 142-byte preset parts, converted to 213-byte payloads with the pair codec |
| 430 | 36 | Little-endian IR status followed by 32 name bytes |
| 466 | 44 | Opaque |
| 510 | 8192 | Cabinet audio |
| 8702 | 1200 | Cabinet graph |

The parser checks every record before filtering. The format has no trusted
firmware identity or independent checksum. Input digests identify local files.
Comparisons use raw parts and report any changed payload offsets left after
masking explained controls. Part numbers are kept separate from scene labels.

The external editor reports incoming CC80 during manual scene changes.
Observe it passively alongside CC79 and 7E notifications. Each snapshot
reads the position, three 0C parts and the position again. Reject a snapshot
whose program or scene field changes during that read. A new program
between snapshots confounds interpretation. No outgoing scene CC is enabled.

## Controller guards and local mappings in 0.5.0

Current exports bracket three reads with position checks and retain the
raw scene field. The editor and performance controls use the existing
ordinary mapped CCs and compare live readback after each edit. External
CCs are consumed locally. In particular, external CC80 in a sample mapping
does not send CC80 to the MG-30. Scene changes and free routing remain
unqualified. See [the stock comparison](../docs/STOCK-FEATURES.md).

## AMP guard for USB fitting in 0.6.0

The reported model number is the live AMP switch masked with 0x3F.
Reamping introduces no MIDI commands. The search uses only existing
mapped ordinary AMP controls. Each trial compares all three parts to the
expected buffer with just the intended knob bits changed. A different
program, scene field, model or unrelated change stops the run. Identical
bytes cannot establish which audio channel passed through the amp.
