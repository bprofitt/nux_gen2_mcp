# Native Linux user guide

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
