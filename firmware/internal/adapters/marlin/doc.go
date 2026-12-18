// Package marlin drives the Marlin board over /dev/ttyS5: CRC framing, ringbuf
// pacing and response parsing. Spec: docs/marlin/anker-custom-mcodes.md.
//
// Rules learned on the printer (2026-12-11) that shape the Driver:
//   - one frame in flight; pace by +ringbuf, never by counting "ok";
//   - resend only when the board proves it discarded the frame;
//   - never repeat the last accepted payload (the board drops it silently);
//   - G4 is refused: on V3.1.25 a stop sent during a dwell waits for the
//     dwell to end, deaf to serial meanwhile, so dwells are timed on the host;
//   - Stop sends M2025 before M2024, because M2024 alone waits for any long
//     command (a dwell, M109 heating to its target) to end;
//   - after M2022 the board reads nothing until its planned moves finish.
package marlin
