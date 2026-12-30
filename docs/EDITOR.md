# MG-30 terminal editor

Use a Linux terminal with at least 76 columns and 18 rows. Connect the original
MG-30 running GEN2 v6.0.5. Select the preset on the pedal, then run
`mg30 editor` to inspect it. The editor starts in **read-only** mode.
Run `mg30 editor --edit` to allow temporary changes. Use a comfortable monitoring
level before toggling a block, especially a drive or amp.

The left pane shows the twelve positions in the reported chain. The right pane
shows controls for the highlighted block, initially AMP. The header shows the
preset and the raw scene field (0–2). The controller reads the corresponding
part. The physical scene relationship and parallel routing remain unqualified.

| Key | Action |
|---|---|
| Up / Down or `k` / `j` | Select a block in chain order |
| Left / Right or `h` / `l` | Select a control in the right pane |
| `r` | Read the currently active preset and scene field again |
| `c` | Compare with the stored part, or return to the live view |
| `+` / `-` | Raise or lower the selected control by 1 in edit mode |
| `]` / `[` | Raise or lower by 5 in edit mode |
| Space | Toggle the selected block in edit mode |
| `q` or Escape | Quit and print the verified change count |

Comparison is read-only. An asterisk marks a difference in the displayed block
or its chain position. The right pane shows live minus saved values for the same
model. The comparison covers the decoded controls in one part. It cannot certify
a complete backup or compare hidden fields. Selecting a row only moves the cursor.

## How to make a temporary change

1. Run `mg30 editor --edit`. Check the preset, amp model and selected control.
2. On an active mapped amp, press `+` once. Wait for the verified value.
3. Press `c` to inspect the stored value. Press `c` again to leave comparison.
4. To undo that one change, check the same control and press `-`. Quit with `q`.

The editor never saves. **Quitting leaves verified edits in the pedal's edit
buffer.** It does not roll them back. The keyboard cannot select another preset,
scene or model, alter routing, send arbitrary CCs, or write cabinet or NAM data.

The bundled controller map provides ordinary controls in AMP, COMP, NG, EFX,
EQ, MOD, DLY and RVB. A bypassed block can be toggled. Turn it on before changing
its controls. Selectors, unknown models, IR, WAH, the send/return loop and volume
are view-only. A visible label is not evidence that every model has been tested.

## When the display changes

Refresh with `r` after external changes. The editor checks the addressed preset,
scene field, model, bypass state and starting control value before sending an
edit. It verifies the change by reading the buffer again. If a check fails, the
screen shows **STALE** and blocks edits. Check the pedal and press `r` before
continuing. A timeout can occur after a change reached the pedal. The editor
does not retry the edit automatically.

Shrinking the terminal below the minimum disables editing until the window is
large enough. The standard Python `curses` module restores the terminal when
the editor exits. The CLI closes its MIDI connection. Use a real terminal with
a valid `TERM` setting and avoid redirecting the editor's input or output.
