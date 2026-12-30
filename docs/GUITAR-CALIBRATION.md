# Calibrate a guitar and pickup

Record a clean direct input (DI) for each guitar and pickup combination.
Keep the interface input, gain, guitar volume, picking strength and passage
consistent. Bypass effects, gates, compression and automatic level controls.
Include a few seconds with the strings damped and the input open. A muted
input cannot measure pickup hum.

Use a mono WAV or FLAC when possible. The local recording reader also accepts
supported video containers. Stereo channels are averaged to mono. Use a single
DI channel if the other channel carries a separate signal. Each interval must
last 0.25 to 60 seconds. Use seconds, `MM:SS` or `HH:MM:SS`, with optional
fractions. The quiet window is optional and must be separate from the playing
window in the same file.

## Make and compare two profiles

Run the following from a private recording directory outside the checkout,
capture folder and IR library. In this example the first two seconds are quiet
and playing starts at three seconds.

```sh
mg30 guitar-calibrate red.wav 3 19 "Red guitar" Bridge red.json --noise-start 0 --noise-end 2
mg30 guitar-calibrate blue.wav 3 19 "Blue guitar" Neck blue.json --noise-start 0 --noise-end 2
mg30 guitar-inspect red.json
mg30 guitar-compare red.json blue.json
mg30 guitar-match another-red-take.wav 0 15 red.json blue.json matched.wav
```

The first profile describes the instrument used in the take. The second is
the target. A positive `gain_db` raises the first DI. The comparison reports
the measured level difference in `level_delta_db` and caps the suggested
gain at ±12 dB. A large difference warrants checking the recording setup.

The match command applies one constant gain to the chosen window and writes
a new mono 48 kHz, 24-bit PCM WAV. After resampling, the loudest sample limits
the gain to leave at least 3 dB of digital headroom. Even a requested boost
can become attenuation. Check `requested_gain_db`, `gain_db` and
`peak_limited`. The output is read back and checked against the calculated
samples. The ceiling applies to sample peaks. Additional processing can still
clip. Existing clipping cannot be repaired by lowering gain.

The relative band differences suggest where to listen for changes in timbre.
They include the playing, pickup and recording chain. Matching gain leaves
the pickup response, dynamics and noise intact. This tool cannot isolate
pickup electronics or automatically reproduce another instrument.

## Read the measurements

| Field | Interpretation |
|---|---|
| `active_rms_dbfs` | RMS of overlapping 100 ms frames. Keep frames within 30 dB of the 95th percentile and 40 dB of the maximum, and at least 10 dB above measured noise. |
| `active_fraction` | Fraction of frames retained. Low values suggest a passage with fewer pauses. |
| `peak_dbfs`, `headroom_db` | Highest absolute mono sample and the remaining room to digital full scale. Check near-zero headroom for clipping. |
| `rms_dbfs`, `crest_db` | Full-window RMS and the difference between peak and RMS in dB. |
| `dynamic_range_db` | Difference between the 90th and 10th percentile levels of the reference analyzer's active frames. |
| `attack_db` | 95th percentile of the strongest 20 ms RMS relative to its 100 ms frame. Higher values indicate concentrated transients. This does not measure attack time. |
| `noise_dbfs`, `snr_db` | Quiet-window RMS and active level minus quiet level. Both are absent as measurements without a quiet range. The numerical floor is −150 dBFS. When `noise_floor_limited` is true the SNR is only a lower bound. |
| `bands_db` | Seven levels relative to total 80 Hz–10 kHz energy, using the same band edges as the reference analyzer. They describe the recorded DI, before amplification. |

## Keep ratings tied to your guitar

The normalized guitar and pickup labels determine a stable `profile_id`.
Case and spacing variations reuse the same identity. Choose distinct labels
for instruments you want to track separately. A new measurement changes
the profile checksum when the recorded values differ.

Copy the `context` value from `guitar-inspect` to group listening preferences
for this pickup. Replace the example paths and key with your own.

```sh
mg30 ir-rate /path/to/cabinet.wav 5 --context guitar-0123456789abcdef0123
mg30 ir-recommend warm --context guitar-0123456789abcdef0123
```

The JSON contains labels and aggregate measurements. It omits original audio,
source paths and frame histories. Inspection validates the checksum and field
ranges before reuse. A checksum detects accidental edits and cannot establish
who created a profile. Outputs use exclusive, owner-only creation. None of
these operations opens MIDI or changes the pedal.

The corresponding MCP tools are `calibrate_guitar`, `inspect_guitar`,
`compare_guitars` and `match_guitar`.
