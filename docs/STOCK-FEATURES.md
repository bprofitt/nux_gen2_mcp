# Scissors features on stock GEN2

This comparison is for the original MG-30 running the stock v6.0.5 build.
The reference is [Scissors v0.3.0 at 29be9da](https://github.com/P13r00/scissors/tree/29be9dac86094f74d2c0a280065e42141ee80dbc).
The controller runs on Linux. It installs nothing on the pedal.
New 0.5.0 and 0.6.0 hardware behavior awaits [testing on slippy](SLIPPY-VALIDATION.md).

| Playing goal | Available approach | Boundary |
|---|---|---|
| See the chain, explore and edit a sound | [Terminal editor](EDITOR.md) shows chain, bypass, mapped knobs and saved differences. Existing CLI and MCP can also change qualified models and save a serial order. | The pedal screen, navigation gestures and redraw behavior stay stock. The terminal does not move blocks. |
| A/B compare | Compare any two stored exports or members of a bank with `preset-diff`. Build switchable [A/B profiles](PERFORMANCE.md) from two snapshots of the same active sound. | Profiles cover up to eight mapped differences with fixed models. Check all omissions. Changing stored presets can lose unsaved edits. |
| Switch several blocks together | Apply named profiles from CLI or MCP. A separate USB MIDI input on Linux adds tap, latch, hold, momentary and alternate long-press actions. | No interception or reassignment of the built-in DOWN, UP or CTRL switches. An external MIDI controller is only needed for hands-free operation. |
| Move several knobs with one pedal | One external CC can drive up to three ordinary controls with independent ranges and reversed travel. A profile is restricted to the specified preset, scene field and models. | The host stays connected. Changes are sequential and stepped. No programming of EXP1 or EXP2 or automatic scene following. |
| Use scenes | The stock pedal offers three scenes. Observe manual changes using `observe-scene`. Make a separate host configuration for each known field. | Controller scene switching remains disabled after a failed CC79 test. An incoming CC80 notification cannot establish a write command. |
| Put delay and reverb in parallel | Use the stock post-effects routing supported on the pedal. The host can switch the two blocks together or set mapped mix controls. | No free split/merge, independent lane gains or guarantee of a persistent non-adjacent join. Bypassing two blocks leaves the audio routing unchanged. |
| Keep the dry signal and mix in the loop return | Existing stock loop behavior stays intact. | No confirmed control for the Scissors return mix. Real-time parallel audio outside the pedal would need a separate audio processing path. |
| Combine two mic or cab sounds | [Blend two IRs](TONE-MATCHING.md) to one stock-length WAV offline, then prepare it like any other paired IR. | A fixed linear blend cannot put two amp or effect chains in parallel. |
| Protect a whole bank | `bank-backup` saves all 128 presets and their paired cabinets, supports ranges and verified resume. Inspect offline and recover individual components. | No bulk restore. A bank excludes the unsaved buffer, NAM models, COLLECTION slots, globals and firmware. |
| Load cabinet WAVs | Native preparation, search, backup, guarded replacement and full readback work with the preset's paired slot. Experimental COLLECTION audio comparison is opt-in. | COLLECTION has a separate address space. Its metadata, graph, selection and write path still need evidence. |
| Use NAM captures | NUX provides ten USER AMP slots with GEN2. The controller lists names, inspects and converts compatible A2-Lite sources locally and offers experimental readback. | Use the official editor for supported loading. No controller NAM write or selection. No slot has been authorized for testing writes. |
| Change the startup picture | NUX documents re-uploading a custom boot image with the official workflow. | No native image uploader. Custom main pages and changes to on-pedal controls are outside the stock controller. A firmware bypass gesture has no role here. |

The [offline pedalboard](PEDALBOARD.md) adds a visual layout and draft
editor. [USB reamping](REAMPING.md) can test temporary AMP settings.
Two separately recorded returns can be mixed offline. Neither operation
adds a real-time parallel lane to the pedal.

## Evidence

- [NUX original MG-30](https://nuxaudio.com/product/mg30/) describes movable blocks, post-effects parallel routing and Pro Scene Selection.
- [NUX GEN2 firmware information](https://www.nux.us/blogs/news/mg-30-firmware-updates) describes the ten NAM slots, matching QuickTone generation and boot image behavior.
- [Author's Scissors feature overview](https://www.reddit.com/r/NuxMG30/comments/1yrappj/nux_mg30_scissors_firmware/) and [community editor findings](../research/COMMUNITY-EDITOR.md) document external claims separately from [our hardware evidence](HARDWARE-TESTS.md).
