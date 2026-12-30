# GEN2 QuickTone session qualification

Confirmed on the original MG-30, internal firmware v6.0.5, 2026-12-08.
Latest user-observed warning required QuickTone newer than v2.4.3.20.

## Isolated hardware observations

Starting from a normal preset screen, user confirmed:

| Request, including framing | Response bytes | Yellow warning |
|---|---:|---|
| `F0 43 58 00 F7` | 45 | No |
| `F0 43 58 70 15 00 F7` | 15 | Yes; dismissed with GLOBAL |
| `F0 43 58 70 0C 00 00 00 00 00 00 00 00 00 F7` | 222 | No |
| `F0 43 58 70 0C 00 F7` | 222 | No |

Evidence: private `diagnostics/isolation-*` directories. Identity and preset
responses arrived in approximately 11 ms (polling granularity 10 ms).

## Recovered negotiation, not a guessed command

Official product page: https://nuxaudio.com/product/mg30/
Windows package: https://nux.cherubtechnology.com/download/Software/Effects/QuickTone/NUX_QuickTone_V2.6.7.16_Windows.zip
Downloaded 2026-12-08; page lists V2.6.7.16, dated 2026-07-24.
Archive SHA256: `95990e1e57079439c89b13e16d19f17c1769ec0c60336b546bc7f43b4ee91f2a`.
Original ZIP and extracted PE32 executable archived under `research/quicktone/`.
Executable contains version string `2.6.7.16` and is dated 2026-07-23.

Static analysis with objdump: function VA `0x4a5a60` splits the application's
version on `.` and builds a 15-byte message. Instructions at `0x4a5b32` and
`0x4a5b39` set the header and command; four parsed components go to offsets
6–9, offsets 10–13 are zero, offset 14 is F7. It sends length 0x0F.
Callback VA `0x4a5da0` checks command 0x62, op 3 and the status byte.
Disassembly is archived in `research/quicktone/extracted/version-function.asm`.

```
TX F0 43 58 70 62 01 02 06 07 10 00 00 00 00 F7
RX F0 43 58 70 62 03 01 00 00 00 00 00 00 00 F7
```

After this exchange, repeating the exact 0x15 request produced NO warning,
confirmed by the user. Repeating the connection after a power cycle also
produced no warning. The implementation uses this compatibility version as
the wire protocol version; it does not claim to be the QuickTone application.

## Implemented sequence and remaining scope

Open matching bidirectional MIDI ports → identity → verify supported firmware
→ editor-version negotiation/accepted status → current position → validated
edit-buffer decode. Closing releases both ports. No termination message has
been established; ordinary close/reopen and reboot/reconnect succeeded.
No speculative termination command is sent.

The warning does not prevent the tested reads. Its effect on writes without
negotiation was not tested; all persistent write tests used negotiation.
Do not characterize it as cosmetic for every operation.

## Transport regression checks

The 0.3.0 host retains this negotiation sequence. It bounds pending-message
draining and keeps foreground monitoring separate from active transactions.
Offline replay verifies stale-reply rejection, timeouts and decode failure.
A real-device reconnection check for this build is still pending.

## Capture review in 0.4.0

No handshake commands have changed. The new offline analyzer pairs requests
with fresh responses in the local traffic log. It counts editor-version
ACK lengths excluding F0 and F7, checks addressed preset and cabinet replies
and separates stale traffic. An ACK alone cannot confirm stored payloads.
Summary files exclude the original identifiers, paths and MIDI payloads.

## Fresh-session capture audit in 0.5.0

`qualify-stock --audit` checks the existing identity and editor sequence
through the normal fresh CLI connection. The independent capture analysis
expects one editor request and its 13-byte ACK, two initial position reads
and one active part on connection. The qualification itself adds four
position reads and six current parts. These counts describe the client
implementation and synthetic fixtures. A retry or framing discrepancy
requires review alongside a physical display check.

## USB audio and MIDI in 0.6.0

Audio endpoint identity does not qualify a MIDI session. Each new reamp
session still requires the existing original-model and v6.0.5 checks.
Audio routing is selected by the player. No extra negotiation frame is
sent. Audio latency must be measured independently of MIDI response time.
