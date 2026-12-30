# USB audio on the original MG-30

The Linux backend records a dry guitar take or sends one bounded take to a
confirmed reamp channel while capturing the return. It uses the optional
Python `sounddevice` package and the system PortAudio runtime. The audio
backend sends no MIDI, configures no routing and makes no preset changes.
An automated fit is a separate operation with its own edit confirmation.

**Hardware qualification is pending.** Simulated streams exercise channel
isolation, timing, clipping, cancellation and timeouts. They cannot establish
which channel is dry, which channel feeds the effects, or which channel
returns the processed sound on a particular pedal.

## Identify the endpoint

Enumerate audio devices in the same environment as the controller. No
recording or playback starts during enumeration. A result with
`available: false` includes a reason. An available backend can still report
an empty device list.

The filter looks for a direct PortAudio ALSA device with an MG-30 label
and a hardware address of the form `(hw:C,D)`. The kernel's
`/proc/asound/cardC/usbid` must match the original hardware's USB product
ID, `1fc9:8260`. The transient `usbbus` address must also be readable.
This rejects system defaults, software mixers, unrelated USB devices,
MKII labels and routes that cannot be checked. The bus address stays local
and is rechecked before a stream starts. The identity check cannot establish
installed firmware or distinguish the player's intended route.

Use the listed **PortAudio device index**, which can be zero. Channel
numbers are **one-based** within each direction. The send is a computer
output and the receive channel is a computer input. Their numbers may
coincide. Choose the exact same physical pedal for MIDI and audio if
several devices are connected. Enumerate again after reconnecting.

Every stream requests 48 kHz float32 at the listed native channel counts.
The backend checks the requested settings and the actual opened stream.
A listed endpoint can still be busy or reject simultaneous input and output.
Close conflicting audio clients and check ordinary device permissions.
There is no automatic fallback to desktop speakers or a default microphone.

## Confirm the route first

1. Start with monitor and headphone levels down. Disable software monitoring,
   loopback and any external route that could feed the captured return back
   into the pedal. The application cannot disable external routing for you.
2. Verify the dry computer input independently. Record with dry confirmation
   only when the selected input contains the unprocessed guitar signal.
   The input-only stream has no output. Use a new WAV filename in an existing
   private directory outside the source checkout, MIDI capture and IR library.
3. Before any playback, confirm on the pedal which USB input feeds its
   processing chain and which computer input carries the result. If the
   route is uncertain, stop here. A channel count does not identify a route.
4. Try a short, low-level single pass before attempting any search. Leave
   quiet space around the phrase and let prior effects decay. Keep the
   instrument quiet during playback. Inspect the returned audio and
   diagnostics before using it as a reference.

## Bounds and failure behavior

| Check | Behavior |
|---|---|
| DI recording | 0.5–30 seconds, mono 48 kHz float WAV with the original captured level, exclusive creation and owner-only permissions |
| DI playback | 0.5–30 seconds, one finite mono array at 48 kHz, peak at or below −12 dBFS |
| Playback isolation | Only the requested output receives the supplied DI. Every other channel and unused frame is zero. Captured input never feeds an output. |
| Guard intervals | 250 ms of silence before the DI and 500 ms after it. A selected return above 0.1 absolute amplitude in the leading interval aborts playback. |
| Signal checks | Reject non-finite data, input peaks at or above 0.99 full scale, AC RMS below −70 dBFS and returns with less than three times the leading interval's AC RMS. |
| Stream failures | Abort on callback flags such as overflow or underflow. Reject incomplete captures. The completion wait allows the audio duration including guards plus three seconds. |

There is no automatic retry. An audio error can occur after some of the
take has played. Stop and inspect the physical route, signal level and
other audio clients before repeating. The completion deadline applies
after the native stream starts. Driver initialization and cleanup are
outside that wait.

## Read the timing report

The returned clip has exactly the source frame count. A pass records the
whole take plus both guards. For trimming, the initial round-trip estimate
is the sum of PortAudio's reported input and output latency. The backend
rejects estimates over 450 ms. It looks for a distinct correlation peak
between the DI and captured signal within the guard. A clear match within
30 ms before or 80 ms after the estimate can refine the start point.
Ambiguous peaks fall back to the reported host estimate.

| Field | Interpretation |
|---|---|
| `input_latency_ms`, `output_latency_ms` | Host estimates for the open stream |
| `alignment` | `waveform` for a distinct nearby match or `host_estimate` for the fallback |
| `latency_frames`, `latency_ms` | Offset used after removing the leading silence |
| `correlation` | Absolute waveform similarity at the strongest candidate lag |
| `possible_dry_return` | Similarity above 0.999. Check for direct loopback or bypass before continuing. |
| `peak_dbfs`, `rms_dbfs` | Levels of the retained return |

Processing, phase changes, repeated notes and echoes can make a timing
estimate misleading. These numbers do not establish sample-accurate
alignment. The fixed-length result omits effects tails extending beyond
the aligned take. Include room for desired tails in the source window.
Near-identical waveforms can also result from a transparent effect.

Implementation references include the
[PortAudio stream interface](https://python-sounddevice.readthedocs.io/en/latest/api/streams.html),
[device and settings checks](https://python-sounddevice.readthedocs.io/en/latest/api/checking-hardware.html)
and [Linux ALSA USB card information](https://kernel.googlesource.com/pub/scm/linux/kernel/git/torvalds/linux.git/+/refs/heads/master/sound/usb/proc.c).
