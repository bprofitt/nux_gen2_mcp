# Hardware acceptance — 2026-12-08

Original MG-30, USB 1fc9:8260, internal firmware v6.0.5. Native RtMidi/ALSA,
no sudo on the host. Agent sandbox hides /dev/snd/seq, so host-level command
approval was needed; this is not a requirement for ordinary controller use.

| Test | Result | Private evidence |
|---|---|---|
| Isolate compatibility warning | Short 0x15 triggers; identity/0x0C do not | diagnostics/isolation-* |
| Recovered version negotiation | 0x62/01 acknowledged with status 1; user confirms no warning | diagnostics/version-negotiation, after-version-preset |
| Qualified connection | Firmware, negotiation, position and decode all pass | diagnostics/qualified-connect |
| All stored reads | 128 slots, 384 valid parts | backups/presets/gen2-initial.json |
| Gain edit + restoration | 15→16→15, readback matches | diagnostics/edit-tests* |
| Scratch save | Three ACKs, commit ACK, all payloads equal | diagnostics/scratch-save |
| Reload persistence | 01A→32D, all payloads equal | backups/presets/gen2-scratch-reloaded.json |
| Power-cycle persistence | User reboot; all payloads equal, no warning | backups/presets/gen2-scratch-powercycle.json, diagnostics/after-power-cycle |
| Actual model change | Dual Rect→Jazz Clean, model readback 1; saved 32D reloaded | diagnostics/model-change* |
| MCP core tools | 17 successful calls covering 14 requested operations; final regression passed | diagnostics/mcp-gen2-20261208-212513/result.json |
| CC79 scene 1 | FAILED: reported scene remained 0; switching disabled | diagnostics/scene1 |

MCP tested list_midi_ports, connect, device_state, preset_info, list_presets,
select_preset, set_model, set_block, set_knob, apply_patch, save_preset,
rename_preset, backup_presets, restore_preset. Scratch restored to GEN2-QUALIFY.

The first save test completed wire verification but hung in shutdown due to
upstream resync timer racing foreground reads. Process terminated after capture
confirmed all three payloads; timer removed. Subsequent CLI and MCP tests exited.
The first MCP test had a test-helper `name` argument collision; its finally
block restored scratch. Fixed helper and reran successfully.

Offline tests are supplemental. They do not prove physical model/selector/asset
compatibility. Additional catalogue, scene, IR and NAM tests remain necessary.

## Phase 2 asset qualification

| Test | Result | Private evidence |
|---|---|---|
| IR metadata enumeration | All128 slots respond | backups/ir-slot-catalogue.json |
| Complete IR backup | 64 main +10 auxiliary blocks | diagnostics/phase2-ir-backup |
| Synthetic IR upload | Distinct half-amplitude impulse, all bytes match | diagnostics/phase2-ir-delta-half |
| IR power cycle | Exact main/auxiliary checksum preserved | diagnostics/phase2-ir-powercycle |
| Purchased IR upload | Native preparation + exact readback | diagnostics/phase2-ir-purchased |
| IR model selection/save | Model20 in scratch32D, all preset parts verified | diagnostics/phase2-ir-save-selection |
| MCP IR tools | Enumeration/info/backup/upload passed | diagnostics/mcp-ir-20261208-220014 |
| NAM slot discovery | All10 metadata responses validated | diagnostics/phase2-nam-list |

First MCP IR test stopped before upload due to a test-helper argument collision;
fixed and reran successfully. Audio audition remains a separate acceptance step.

| Purchased IR power cycle + listening | Exact bytes preserved; user reports normal cabinet-filtered sound | diagnostics/phase2-purchased-powercycle |
| Serial chain order | Swap delay/reverb; all parts + reload verified; original restored | diagnostics/phase2-chain |
| Physical CTRL press | No scene change; emitted 7E/02 button notifications, no CC79 | diagnostics/phase2-physical-scene |

Offline NAM conversion: synthetic fixture and MIT-licensed public A2 example passed the real Linux upstream converter and independent validation. 53 regression tests pass with MG30_NAM2NAMB set; default suite skips the optional converter integration. No NAM writes were performed.
