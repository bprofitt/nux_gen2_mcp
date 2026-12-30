# Tone history and rehearsal setlists

Keep a separate label for each revision of a stored tone. A version contains
the complete preset and its paired cabinet, a note and an optional recording
of the sound. History and setlist commands work offline. They never select,
edit or save anything on the MG-30.

## Keep a version

Choose a private location outside the source checkout and capture folder.
Start from an existing tone archive or a slot file from a bank backup.
Only the optional first command below needs the pedal.

```bash
mg30 tone-backup 07A /private/verse.json
mg30 history-add /private/history verse-v1 /private/verse.json --note "Smaller room" --sample /private/verse.wav
mg30 history-add /private/history verse-v2 /private/verse-revised.json
mg30 history-list /private/history
mg30 history-diff /private/history verse-v1 verse-v2
```

The history directory is created with owner-only permissions. An existing
directory must already be private. Each label is unique and case sensitive.
Use 1–64 ASCII letters, digits, spaces, hyphens or underscores, starting with
a letter or digit. Notes are optional single lines up to 512 characters.

Each entry has a `version-LABEL` directory with a standalone `tone.json`,
optional `sample.wav` and a `version.json` manifest. The source files are
unchanged and can be moved after import. A label cannot be overwritten.
A listing checks the manifest, archive and recording again, reporting
interrupted or damaged entries separately. Checksums detect accidental
changes. They cannot establish who recorded the audio or which pedal made it.

The diff compares all three preset payloads, including unmapped changes.
It reports cabinet audio, display graph and raw directory metadata
separately. Different destination addresses alone do not change the preset
payload comparison. If both recordings exist, positive dB differences mean
the second recording was louder by that measure.

## Check the running order

```bash
mg30 setlist-check /private/history verse-v1 chorus-v1 verse-v1 --jump-db 3
```

Give 1–128 labels in playing order. Repeating the same snapshot is fine.
The original slot of each snapshot is its intended destination. Two different
tone archives assigned to one slot conflict, even if they have different labels.

The command returns `ready: false` and exits with status 1 when a listed version
is missing or damaged, a paired IR is unusable, two conflicting versions need
the same slot, or an adjacent RMS change in either direction exceeds the
threshold. Empty IR slots are allowed for tones that never enable a custom IR.
Choose a positive threshold up to 120 dB. The default is 3 dB.

For a meaningful level comparison, record the same passage with the same
input gain, mic position, channel layout and duration. Supply a local mono or
stereo WAV up to 30 seconds and 16 MiB, at 8–192 kHz. Silent or non-finite
recordings are rejected. Measurements use whole-file RMS across channels
and the highest sample peak in dBFS. Silence counts. Opposite-polarity
channels do not cancel. A sample at 99.9% of full scale or above sets
`near_full_scale`. These figures cannot predict perceived stage loudness.

A recording omitted at creation gives an unknown level. Check
`levels_complete` even if `ready` is true. Unmeasured transitions stay blank
and never bridge a missing song. A recording removed after import invalidates
the version. The report cannot verify the actual contents of the pedal,
external NAM models or COLLECTION slots.

## Recover one component

Use the `archive` path returned by the listing. Compare with the real
destination first. Review any conflicts, choose an authorized slot and
restore one component at a time through the existing tone tools.

```bash
mg30 tone-compare /private/history/version-verse-v1/tone.json --target 07A
mg30 tone-restore /private/history/version-verse-v1/tone.json 07A preset
```

If the tone requires different custom IR audio, restore that IR separately
before the preset. An occupied IR replacement requires explicit authorization
and `--replace`. See [the tone recovery guide](USER-GUIDE.md). There is no
setlist deployment or bulk restore.

MCP exposes `history_add`, `history_list`, `history_diff` and `check_setlist`.
Pass an ordered list of labels to `check_setlist`. These tools return
summaries and local paths without embedding audio or preset payloads.
