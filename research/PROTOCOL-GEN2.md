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
