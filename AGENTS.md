# MG-30 native Linux controller

## Scope and hardware
Original MG-30 (not MKII), USB 1fc9:8260, on native Linux.
Installed GEN2 reports v6.0.5. Discover MIDI ports; never hardcode ALSA numbers.
Native Python controller and MCP share `src/nux_mg30_mcp`.
Upstream f232231 is preserved. Phase 2 development branch: phase2-gen2-assets,
based on origin/main at git@github.com:bprofitt/nux_gen2_mcp.git.
The original repository is remote upstream. Local gen2-native-controller contains
private capture-derived fixture history: NEVER push that branch or use --all/--mirror.
Published fixtures are synthetic; private evidence remains in the workspace.
Reference clones already exist under research/.

## Boundaries
No flashing, bootloader work, firmware/DSP modifications, or purchases.
Use passive evidence and source-derived reads before exploratory commands.
Do not fabricate handshakes or brute-force commands. Reversible edit-buffer tests
are authorized. Persistent writes require validated framing, an explicit
destination, automatic backup and readback; no bulk writes. Scratch restrictions
are optional qualification mode. NAM writes remain unavailable.
Keep purchased IR originals unchanged; conversion goes in IRs/converted/.
Never publish private presets, purchased assets, captures or device identifiers.

## Implementation and evidence
Reuse upstream functionality. Separate transport, session, protocol, codec,
catalogue, assets, CLI and MCP. Connection must identify firmware, validate
responses and decode state, not just open a port. Timeouts must be bounded and
reported. Validate writes through readback of every part, not just ACKs.
Use recorded fixtures and malformed-response tests. Mock tests do not establish
hardware support. Document confirmed facts separately from hypotheses.
Maintain research/{PROTOCOL-GEN2,QUICKTONE-HANDSHAKE,IR-PROTOCOL,NAM-PROTOCOL}.md
and docs/{ARCHITECTURE,USER-GUIDE,HARDWARE-TESTS,DEVELOPMENT-STATUS}.md.
Ask for exact physical observations when needed. GLOBAL dismisses the warning.

## Fork identity and current qualification
Distribution: nux-gen2-mcp, Python import: nux_mg30_mcp. Retain the MIT license
and upstream attribution. Do not publish to PyPI or register an MCP package.
server.json is draft source metadata: no published distribution is advertised.
Preset 32D and IR slot 127 were approved for Phase 2 testing; the user also
authorized replacing 32C and paired IR slot 126 for Glass Beams. No NAM slot
is approved. Normal mode permits one explicit destination per operation;
MG30_WRITE_MODE=scratch enables MG30_SCRATCH_SLOTS restrictions for development.
Never treat ACKs alone as success. Read back complete payloads and separately
qualify persistence. Preserve backups before writes and reject accidental file
overwrite. IR backups and user assets belong outside this public repository.
Do not infer wire model IDs from numbered QuickTone UI resource labels.
Never advertise an architecture as NAM compatible merely because generic parser
classes exist in QuickTone. Keep unqualified conversion and selection explicit.
