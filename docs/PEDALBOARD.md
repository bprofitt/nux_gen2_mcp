# Offline pedalboard

Explore the controls of a current MG-30 sound in a local web page. You can
compare a draft against the exported values, try a different visual order
and download a guarded performance profile. The page has no audio engine,
MIDI connection, network requests or background server.

## Open your sound

Select a preset manually on the original MG-30 with GEN2 v6.0.5. Use new
paths in a private directory you own outside the controller checkout.

```bash
mg30 preset current --export /private/current.json
mg30 pedalboard /private/current.json /private/board.html
```

Only the first command needs the pedal. The second command also works via
MCP as `render_pedalboard(source, output)`. Open `board.html` in a browser
with local JavaScript enabled. Keep the HTML private because it contains
your settings.

The renderer checks the device identity, all three current-buffer parts
and the recorded scene field. It decodes the part at that index using
the controller's existing readback convention. It ignores cached display
text in the export. An older export without a scene field needs a fresh
capture. A stored preset, bank or tone archive cannot replace this input.

## Edit a draft

- **B Draft** starts with the exported values. Select any pedal to inspect
  the current model. Switch eligible blocks on or off and move sliders
  between 0 and 100. Focus a slider and use the arrow keys for fine changes.
- **A Original** shows the unchanged export. Switch back to **B Draft** to
  resume editing. A/B compares settings visually. It does not audition or
  switch the hardware.
- **Earlier** and **Later** move the selected block. You can also drag a
  block to another position or use Alt+Left and Alt+Right on a focused
  pedal. Read the numbered positions in order or expand the text sequence
  below the board. This serial layout cannot reproduce parallel routing.
  The order stays in the page and is excluded from profile downloads.
- **Reset block** restores one block's controls. **Reset draft** also resets
  the order. Closing or reloading the page loses unsaved draft changes.

The bundled controller map and performance checks determine which controls
are available. Unknown models, selectors, out-of-range controls, WAH, IR,
send/return and volume are view-only. A bypassed block must be enabled to
adjust its knobs. If you bypass it after editing knobs, re-enable it or
return those knobs to their original values before downloading.

## Review a profile

Change one to eight eligible controls in **B Draft**, then choose
**Download profile**. An on/off change counts as one edit. The download
contains only changed controls and their preset, scene and model guards.
A reordered chain alone has no downloadable edits. Move the JSON into
private storage and use its actual filename.

```bash
mg30 performance-preview /private/MG30-07A-draft.json
```

Review the preview before deciding whether to apply it. The preview
validates the file offline. It cannot confirm what is currently on the pedal.
If the preset, scene field, models or controls have changed since export,
make a fresh export. To try the profile on a matching sound, use the
[performance workflow](PERFORMANCE.md).

```bash
mg30 performance-apply /private/MG30-07A-draft.json draft
mg30 state
```

This last step sends temporary edits one at a time with readback. A failure
can leave a partial edit. Inspect the active buffer before continuing.
Neither the page nor these commands save a preset.
