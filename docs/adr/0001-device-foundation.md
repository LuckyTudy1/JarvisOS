# ADR-0001: Echo Dot device foundation = emOS + EchoMuse device firmware; JARVIS is the controller

- Status: Accepted (3 Dec 2026)
- Context: see `docs/research/foundation-comparison.md`.

## Decision
Use EchoMuse's emOS userspace and its unmodified device daemon as the Echo Dot 2's device
operating environment and hardware layer. The JARVIS host implements EchoMuse's
device↔controller wire contract ("Echo Link"), so the Dot connects straight to JARVIS.

## Consequences
- No Python, no Android and no Alexa on the device; hardware support is maintained upstream.
- JARVIS owns everything above the hardware: wake-word decision, voice pipeline, LED states,
  button meanings, intelligence, scheduling and the user experience.
- Risks: vendor 3.18 kernel (keep the device on a trusted LAN); WPA2 only; protocol has no
  version field (JARVIS negotiates by capability and pins the revision it was written
  against: EchoMuse `044c34f`, re-checked against `45263e3` on 14 Dec 2026); firmware/emOS OTA
  stays with EchoMuse's own tooling in v0.1.
- Alternatives retained as documented migration paths: LibreEcho (Linux 6.1),
  postmarketOS (mainline; could run the JARVIS device agent natively), TECHO5 Dot.
