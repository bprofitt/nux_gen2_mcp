# MG-30 roadmap

The objective is to get from a sound in the player's head to a repeatable
tone on the original MG-30. A good result should survive a blind listening
test, a change of guitar and a reboot. Physical results are tracked
separately in [hardware tests](HARDWARE-TESTS.md).

## 0.6.0 · Record once, compare and refine

Development branch `codex/gen2-workflow-recovery`. Each row has an
implemented software path. Tests using a simulated pedal do not count as
physical qualification.

| Priority | Workflow delivered | Remaining evidence or boundary |
|---|---|---|
| 1 | [USB reamping](REAMPING.md) with one dry recording, explicit send and return, timing estimates and protected captures | Measure the real USB routes, signal levels, channel separation, latency and repeatability on slippy. Routing stays manual. |
| 2 | [Guitar calibration](GUITAR-CALIBRATION.md) with named pickup profiles, active level, attack, noise, headroom, spectral differences and conservative DI compensation | Compare multiple takes of the same playing through real pickups. A gain change cannot reproduce different pickup electronics. |
| 3 | [Iterative fitting](REAMPING.md) using repeated measurements, small bounded AMP changes, a repeat of the best pass, A/B listening and verified recovery. Offline five-band EQ fits are available without USB. | Check mapped AMP knobs on the pedal, restoration, listening preference and repeat stability. No automatic save. |
| 4 | [Preference learning](IR-PREFERENCES.md) from explicit IR ratings for a guitar or context, including held-out evaluation | Evaluate on the player's actual listening decisions and keep the evidence visible. |
| 5 | [Dual amp blend](REAMPING.md#blend-two-amp-returns) with timing and polarity checks, fixed mix and level-matched stems | Offline only. Real-time parallel DSP remains future work. |
| 6 | [Rehearsal setlist checks](HISTORY.md) for missing versions, competing slots, unavailable paired assets and volume jumps | A local setlist cannot establish current pedal contents. No automatic switching. |
| 7 | [Tone history](HISTORY.md) with checksummed versions, optional sample, notes, preset and cabinet differences | Keep actual samples and private archives local. Restore one component at a time. |
| 8 | [Visual pedalboard](PEDALBOARD.md) with drag and keyboard navigation, draft controls, A/B settings, exported performance profiles | The page edits an offline draft. Serial order is a visual plan. Live application is a separate guarded controller operation. |

The full [slippy handoff](SLIPPY-VALIDATION.md) includes the new audio
sequence. Keep work on the existing development branch until the owner
has reviewed the hardware results.

## 0.7 · Make a good match repeatable

- Use two independent real DI recordings for each guitar. Estimate how
  much input level and tone vary with playing before proposing compensation.
- Establish repeat variation across the same unchanged hardware sound,
  then test whether the winning fit also improves a held-out passage.
  Compare different control orders and paired moves on the synthetic
  [three-control benchmark](../tests/benchmark_reamp.py) before increasing
  the number of hardware passes. Track both distance and knob error.
- Compare listener choices against measured improvements. Add confidence
  intervals and retain abstentions when too few comparisons exist.
  Test a third cabinet suggested from two blind favorites against
  recommendations based solely on context ratings.
- Use qualified reamp timings to decide which controls can be safely
  tested together. Preserve per-pass recovery and source evidence.
- Finish GEN2 model, selector and scene field mapping using physical
  evidence. Keep unsupported NAM and COLLECTION writes disabled.

## 0.8 · Rehearsal and live work

- Add a live, locally connected pedalboard view after hardware timing and
  conflict recovery are established. Preserve offline drafts and keyboard access.
- Compare the setlist with a fresh bank, add per-song scene and transition
  notes, and test level consistency on stage at controlled monitor levels.
- Prototype two low-latency host audio paths only after measuring the full
  input and output route. Test independent muting, audio underruns and
  disconnect recovery before allowing performance use.

## Earlier milestones

[Development status](DEVELOPMENT-STATUS.md) preserves the 0.3–0.5
checkpoint results. [Stock feature coverage](STOCK-FEATURES.md) explains
the difference between controller operations and features of custom firmware.
