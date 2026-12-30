# External footswitches and expression pedals

Use a second USB MIDI controller and a Linux host to change several effects
on the active MG-30 sound. The host can alternate two profiles, apply a
different profile while you hold a switch, or move up to three knobs together.

These are temporary edits on the original MG-30 with stock GEN2 v6.0.5.
There is no firmware install, preset selection, hardware scene command, model
change, IR transfer or automatic save. The host must stay connected for live
mapping. Tests used synthetic MIDI. Check timing, sound levels, bypass behavior
and releases on your own rig before using it on stage.

## Generate profiles for your own preset

Keep exports and generated configurations in a private directory outside the
controller source checkout. The builder checks its output location.
On the pedal, select the sound you want to use. Check the current preset
and scene field and leave them unchanged while taking these snapshots.

```bash
mg30 state
mg30 preset current --export /private/start.json
mg30 performance-build /private/start.json /private/ambience.json
mg30 performance-preview /private/ambience.json
```

One export gives you a dry/wet switch on external CC80 and a return to the
original delay and reverb bypass settings on CC81. Existing knob settings
are untouched. An unmapped delay or reverb model is reported and skipped.
The first tap goes dry if either supported effect is enabled, otherwise wet.

To make an A/B switch, adjust knobs or bypass states by hand without
changing the preset, scene or models. Capture the second sound and compare.

```bash
mg30 preset current --export /private/changed.json
mg30 performance-build /private/start.json /private/ab.json --alternate /private/changed.json
mg30 performance-preview /private/ab.json
```

The first tap on external CC80 applies A from the first export. The next
applies B from the second. You can also audition a profile directly with
`mg30 performance-apply /private/ab.json A`. Only the supported differences
are included. Check the builder's `omitted` list before using the profiles.
When `complete` is false the profiles capture a subset of the differences.
Knobs on blocks bypassed in either snapshot, selectors, inactive parts,
unmapped fields, names, routing and edits beyond eight are skipped. The
builder rejects mismatched active model numbers, different programs or
scene fields, and pairs with no usable changes.

The builder runs offline and creates a new private file. It validates all
three current-buffer parts and uses the reported scene field as the active
part index, following the controller's existing readback convention. Older
current exports without `scene_field` require `--scene 0`, `--scene 1` or
`--scene 2` from the state observed when exporting. This cannot override a
recorded field. MCP exposes `build_performance(export, output, alternate, scene)`
with optional `alternate` and `scene`.

## Try a profile

1. Close other editors. Connect the MG-30 and the external MIDI controller
   to the computer. Disable direct MIDI routing from the controller to the
   MG-30. An external switch number can mean something else on the pedal.
2. Select your sound manually. Run the following commands from the repository.

   ```bash
   mg30 ports
   mg30 state
   mg30 models dly
   mg30 performance-preview examples/performance/stomps.json
   mg30 performance-preview examples/performance/expression.json
   ```

3. Copy an example to a private file. Replace `preset`, `scene` and every
   expected model with the values from `mg30 state`. Both examples assume
   07A and scene field 0. Check the names and ranges of your knobs against
   `mg30 models BLOCK`. The scene field is a guard only. No correspondence
   with a hardware scene button is assumed.
4. Keep any unsaved settings you need by exporting the current buffer to a
   new file. Lower your monitoring level and try one profile. Adapt the
   example paths to a private directory you own.

   ```bash
   mg30 preset current --export /private/before-performance.json
   mg30 performance-preview /private/stomps.json
   mg30 performance-apply /private/stomps.json dry
   mg30 state
   ```

5. Configure the external switches to send a CC value of 127 on press and
   0 on release on MIDI channel 1. Use the switch numbers in the table
   below. Start with all switches released. Replace the quoted controller
   name with its exact entry in the `inputs` list from `mg30 ports`.

   ```bash
   mg30 performance-live /private/stomps.json --controller 'External MIDI pedals' --seconds 60
   ```

   Wait for the listening prompt. The external input must be unique and
   separate from the MG-30. Use the global `--port` option before the
   command if you also need to identify the MG-30. The default live window
   is 60 seconds. Choose a whole number of seconds from 1 to 3600.

MCP supports `preview_performance(source)` offline and
`apply_performance(source, profile)` for a single named edit. Use the CLI
for the live session.

## Example mappings

| File | External CC | Gesture | Result |
|---|---:|---|---|
| [stomps.json](../examples/performance/stomps.json) | 80 | Tap | Alternate wide and dry delay/reverb settings, starting with wide |
| stomps.json | 80 | Hold for 650 ms | Apply wash once, leaving the next tap unchanged |
| stomps.json | 81 | Hold | Enable compression and modulation, restore the original switches on release |
| stomps.json | 82 | Press | Apply the rhythm gain and drive bypass settings |
| stomps.json | 83 | Press | Apply the lead gain and drive settings |
| [expression.json](../examples/performance/expression.json) | 11 | Move heel to toe | Raise gain from 20 to 50, reduce echo from 40 to 16, raise reverb level from 15 to 35 |

The CC numbers in the table belong to the **external input**. The host
sends only edits resolved from its bundled controller map. It ignores
program changes, notes, SysEx, unrelated CCs and other channels.

## Build a configuration

Use a JSON object up to 64 KiB. Duplicate fields or unsupported settings
reject the entire configuration, even in an unused profile.

- `preset` accepts a slot label or program number. `scene` is the current
  reported integer 0 through 2. `models` maps each block you use to its
  expected controller model. All declared models must already match.
- `profiles` maps up to 32 names to block objects like those inside a
  [patch recipe](USER-GUIDE.md). For example,
  `{"dly":{"on":true,"knobs":{"echo":28}},"rvb":{"on":false}}`
  enables the current delay, sets echo and bypasses reverb. Unmentioned
  controls keep their current values. Each profile allows one to eight
  edits. Only `on` and `knobs` are accepted in a block.
- Use boolean switch values and ordinary knob values from 0 to 100. A
  bypassed block must first be enabled, either in the same profile or
  manually before the session. A profile cannot bypass a block and turn
  its knobs together. Selectors such as delay subdivision, wah, send/return
  and IR blocks, raw output numbers and altered controller mappings are
  excluded.
- Optional `channel` sets the external MIDI channel from 1 to 16. The default
  is 1. This is separate from the MG-30 output channel.
- Optional `bindings` maps up to 16 distinct external CCs from 0 to 119.
  Omit bindings for one-shot use. Expression-only setups can use
  `"profiles": {}`.

| Binding mode | Required fields besides `cc` and `mode` | Behavior |
|---|---|---|
| `press` | `profile` | Apply the named profile on a rising edge |
| `latch` | `profiles` | Alternate the two distinct names in list order |
| `momentary` | `profile` | Remember the actual controls changed and restore them on release |
| `expression` | `targets` | Map 0 through 127 linearly to one to three named knobs |

Switch values 64 through 127 mean pressed. Repeated values on the same
side of the threshold do nothing. On `press` or `latch`, add `long_press`
with a profile name to defer a short action until release. A hold fires
once after `hold_ms` (200 to 3000 ms, default 650) and suppresses the tap.
Latches restart from the first profile in each new session.

Each expression target has `block`, `knob`, `min` and `max`. Endpoints are
distinct integers from 0 to 100. Set `min` higher than `max` for reverse
travel. Use enabled blocks. A momentary or expression binding reserves its
controls against other bindings, including conflicting bypass switches.

## Timing and recovery

The MIDI input callback timestamps switch edges and keeps the latest
expression value per pedal. The foreground loop starts at most eight
expression updates per second across the session. Switches have priority.
An overflow of the 64-edge queue stops the session. The MG-30 transaction
delay and synchronous position and value checks make actual updates slower.
Expect stepped sweeps, especially with several targets. Edits take effect
one at a time. An action already in progress and momentary cleanup may
complete after the listening window.

Each action checks position, models and target controls before sending
changes. Each sent edit is read back. The result counts verified writes
and coalesced expression events. A matching value needs no write.
Press, latch and expression changes stay in the unsaved buffer after exit.
A failure can leave a partly applied profile. Check `mg30 state` before
continuing.

Release, timeout, errors and Ctrl+C trigger an attempt to restore held
momentaries. If the preset, scene field, model or a held value changed
unexpectedly, recovery can stop to avoid overwriting the new state. Keep
hands off other controls while listening. A disconnect, power loss or
abrupt process termination can prevent cleanup. Inspect the buffer before
saving or discarding any edits.
