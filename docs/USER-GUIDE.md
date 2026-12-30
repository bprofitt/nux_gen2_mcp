# Native Linux user guide

## Choose your starting point

- [Capture a dry guitar and reamp it](REAMPING.md). Choose an explicit
  USB route for physical tests. Use `tone-refine` for offline EQ.
- [Calibrate a pickup](GUITAR-CALIBRATION.md) and reuse its context in
  [cabinet preference learning](IR-PREFERENCES.md).
- [Edit a visual draft](PEDALBOARD.md) in a browser and preview the
  downloaded profile before trying any changes on the connected pedal.
- [Keep tone history and check a rehearsal order](HISTORY.md).

- [Match a recording](TONE-MATCHING.md) with local audio or video time
  windows, measured IR recommendations and blind listening tests.
- [Open the terminal editor](EDITOR.md) to compare the live chain with the
  stored sound. Enable temporary edits explicitly with `mg30 editor --edit`.
- [Build host profiles](PERFORMANCE.md) from your own exports and use a
  separate USB MIDI input for multi-block switches and expression controls.
- [Check stock feature coverage](STOCK-FEATURES.md) and [validate hardware](SLIPPY-VALIDATION.md)
  before relying on new controller behavior.

## Back up presets and paired IRs as a bank

Choose a new private directory outside the checkout. The default inclusive
range is 0 through 127. Keep the pedal connected and idle. An entire bank
needs more than ten thousand reads and can take several minutes.

```bash
mg30 bank-backup /private/my-bank --first 124 --last 127
mg30 bank-inspect /private/my-bank
mg30 bank-backup /private/my-bank --first 124 --last 127 --resume
mg30 tone-compare /private/my-bank/32D.json
```

The first command writes a plan, one checked tone archive per program and
a final manifest. Inspection verifies all available files offline and returns
a private index. Incomplete runs exit nonzero. Resume checks the same range
and compares every saved tone with the pedal before adding missing ones.
A mismatch stops the operation. Start a new bank after intentional changes.
Keep the original. Use the same physical unit because identical firmware
strings cannot establish device identity.

Bank files contain the three stored parts and paired IR audio, graph and
metadata. Use a separate export for unsaved work. NAM, COLLECTION and global
settings are excluded. Recover individual components using `tone-restore`
after checking the plan from `tone-compare`. There is no bulk write.

## Check the active controller

Follow the [installation instructions](../README.md) and activate the virtual
environment. Run `mg30 doctor` or call `controller_info` **in the MCP host**
to see which interpreter, version, library and write policy that process uses.
These checks work without the pedal. A running server loads code at startup.
After upgrading it, restart that server once. Normal use needs no restart when
switching destinations. MCP host approvals are separate from controller policy.

```bash
mg30 doctor
mg30 ports
mg30 connect
mg30 state
mg30 list --first 124 --last 127
```

If more than one device matches, use `mg30 --port 'unique name' connect`.
The controller requires a matching input and output and validates firmware,
editor negotiation, position and a decoded edit buffer. For private diagnostics
use `mg30 --capture /private/new-capture connect`. Avoid concurrent editors
and avoid moving controls during a multi-part save or backup.

## Review a recipe before changing the edit buffer

```bash
mg30 models amp --query clean
mg30 models ir --query 1960
mg30 patch-preview examples/patches/cob_rhythm.json --output /private/reviewed.json
```

Use a private directory you own for the example paths. `patch-preview` and
MCP `preview_patch` report the planned controls, any omitted selectors and a
`proposed_patch`. Supply a model in each block with knobs for offline checks.
Live patches can also reference a current model. An original recipe with
`applicable=false` is rejected before the first edit. Review the omissions,
especially mic, cabinet position and subdivisions, before using the proposal.
The proposal preserves mapped edits and may sound different from the recipe.
The original file remains intact. Unknown controls, duplicate aliases and
invalid values stop validation.

Selecting a preset discards unsaved edits. Export the current buffer first
to keep them. The following is an example of auditioning a reviewed patch.

```bash
mg30 preset current --export /private/before-audition.json
mg30 select 32D
mg30 patch /private/reviewed.json
mg30 knob amp gain 35
mg30 state
```

Applying a patch edits the current buffer. It does not save to a slot.
Live changes are individually checked. If communication fails after some edits,
inspect the buffer before continuing. Selecting the original stored preset
again discards all unsaved changes.

## Save, compare and recover

Normal mode allows a single explicit destination per operation. When you
intend to replace 32D, use `mg30 save 32D --name 'My Tone'`. A commit can
select its destination and discard other unsaved edits. The result includes
the path of the original backup. Acknowledgements alone cannot produce a
verified result. All three stored payloads must match.

| File type | Create | Use |
|---|---|---|
| Individual export with device identity and decoded settings | `mg30 preset 32D --export /private/tone.json` | `mg30 import /private/tone.json 32D` |
| Backup keyed by preset label | `mg30 backup /private/bank.json --first 124 --last 127` | `mg30 verify /private/bank.json 32D` or `mg30 restore /private/bank.json 32D` |
| Automatic backup before a change | Returned as `backup` | Same verify and restore commands as a bank backup |

**Import and restore replace a stored preset.** Import checks the model and
firmware and uses the raw parts. Editing the decoded JSON has no effect.
Restore defaults to the backed-up source slot. Specify `--target 32C` to
restore just that entry to 32C. Both operations back up the destination first.
All outputs must use new filenames.

`mg30 verify` is read-only. Differences produce exit status 1 and
`mismatched_parts` in stdout. An operation error produces status 1 and a JSON
error on stderr. MCP `verify_preset` returns `verified` and the different part
indices. Use the same backup with `restore_preset` to undo a change.
A verified preset comparison covers only the three preset parts.
Custom IR samples belong to the destination's paired IR slot. Check and back
up that IR separately, especially when copying tones between presets.

If a write is interrupted, keep the backup path from the error. Reconnect and
compare with the backup before deciding whether to restore. The controller
never automatically retries an uncertain persistent write. Use
[IR verification and recovery](ASSETS.md) for cabinet assets.

## Back up a whole preset and its paired cabinet

`tone-backup` reads one stored sound, including the IR slot with the same
program number, whether or not that cabinet is enabled. It excludes unsaved
edits, COLLECTION audio and NAM models. Back up external dependencies separately.

```bash
mg30 tone-backup 32C /private/original.json
mg30 tone-inspect /private/original.json
mg30 tone-compare /private/original.json
mg30 tone-compare /private/original.json --target 32D
```

Only `tone-inspect` works offline. Comparison reports differences in each preset
part, the IR audio, graph and metadata. The CLI exits 1 on differences.
Review the plan before changing anything. To recover the original 32C after
a change, use only the command for the component that needs recovery.

```bash
mg30 tone-restore /private/original.json 32C ir --replace
mg30 tone-compare /private/original.json
mg30 tone-restore /private/original.json 32C preset
mg30 tone-compare /private/original.json
```

The first command authorizes replacing the occupied IR. Each change creates
its own backup. A preset enabling custom IR model 20 requires the archived
audio in the target's paired slot first. If it differs, restore the IR,
then compare again. Empty IR archives cannot clear an occupied slot.
A change to the cabinet can affect the sound even if the preset stays intact.
Recovery is never automatic. After a failure, keep both the original archive
and the returned backup path. In MCP, use a bare backup filename or an
absolute archive path. Use absolute paths when sharing files between tools.

## Inspect and compare sounds offline

```bash
mg30 gen2-catalogue efx --query 'FULL-OD HP' --details
mg30 quicktone-inspect /private/bank.mg30patch
mg30 quicktone-inspect /private/bank.mg30patch --preset 32C
mg30 preset-diff /private/bank.mg30patch /private/original.json --before-preset 32C
mg30 preset-diff /private/bank.json /private/bank.json --before-preset 32C --after-preset 32D
```

The catalogue shows QuickTone panel names, controls, ranges and duplicate
labels. A missing unit or type means the source did not establish it.
Use `models` to see the controller map. A numbered panel cannot select a model.

QuickTone inspection checks every record and decodes the chosen program.
This reader never imports QuickTone data to the pedal. Comparisons accept
a controller export, bank backup, tone archive or QuickTone file on either
side. Pick a program for each multi-slot bank. `preset-diff` compares all
three preset payloads, including model numbers, bypass state, control values,
chain order and changes in unmapped bits. Control values include selector
flags. A matching preset may sound different if external cabinets or models
differ. The diff reports changes in JSON and exits 0 on a valid comparison.

## Observe a scene change

Use the pedal's own scene control when the command prompts you. Change scenes
once and leave the program and other controls alone. Keep the capture private.

```bash
mg30 --capture /private/scene-test observe-scene --seconds 12
mg30 analyze-capture /private/scene-test --output /private/scene-summary.json
```

The observer reads the position and all three edit-buffer parts before and
after a passive listening window. It sends no scene CC. Record the scene
shown on the pedal at each end. A program change can invalidate the comparison.
The live diff may include preset names. Only the offline capture summary
omits names, addresses, paths and payloads. It counts CC79 and CC80, reported
field changes, reply lengths and matched reads, and checks recorded transfers.
A missing event does not establish that the switch did nothing.

## Advanced operations

To reorder serial blocks in all three stored parts, specify each name exactly
once. This command writes a preset and preserves unknown routing flags.

```bash
mg30 save-chain 32D ng wah comp efx amp ir eq sendreturn mod dly rvb vol
```

For restricted qualification, set `MG30_WRITE_MODE=scratch` and
`MG30_SCRATCH_SLOTS=32C,32D`. This permits presets 32C and 32D and IR slots
126 and 127. An explicitly empty list denies all destinations. When the paired
list is absent, separate `MG30_SCRATCH_PRESET` and `MG30_SCRATCH_IR` lists
apply. `MG30_WRITE_MODE=normal` ignores all scratch variables.

Use `mg30 --help` for the command list. Scene switching, parallel routing,
unqualified selector writes and NAM loading remain unavailable. Read the
[hardware record](HARDWARE-TESTS.md) for the limits of testing.
