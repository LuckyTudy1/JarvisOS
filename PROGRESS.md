# JARVIS OS — development progress

This file lets any future development session resume without reconstructing context.
Update it at the end of every working session.

## Current phase
Phase 0 — research and architecture: **complete**. Starting Phase 1.

## Key decisions (see `docs/adr/`)
1. Device foundation: emOS + EchoMuse device firmware on the Echo Dot; JARVIS implements the
   EchoMuse device↔controller wire contract (ADR-0001). Written against EchoMuse commit
   `044c34f` (3 Dec 2026).
2. Heavy processing on an existing computer, the "JARVIS host" (ADR-0002).
3. Python 3.11+ / FastAPI / SQLite backend (ADR-0003).
4. Claude is the only language model; provider disabled until an owner-supplied API
   credential exists; subscription OAuth is not permitted for third-party apps (ADR-0004).
5. Deterministic local intent parser before any model call (ADR-0005).
6. React + TypeScript + Vite dashboard served by jarvisd (ADR-0006).
7. Signed update packages with A/B release directories and rollback (ADR-0007).

## Completed
- Phase 0 research: `docs/research/*.md` (foundation comparison, hardware compatibility,
  speech engines with measured container figures, Claude access findings).

## External blockers
- **No physical Echo Dot** available to the project: all hardware paths are validated only
  against a simulated device.
- **Claude**: no legitimate £0 route. Needs an owner-supplied Claude API credential (paid).
- **Echo unlock** requires the owner to choose to run an upstream bootrom-exploit tool
  (firebreak/amonet). JARVIS will not automate it.
- Open-Meteo returned HTTP 429 from the shared development egress IP on 3 Dec 2026.

## Next steps
Phase 1: core backend (config, storage, auth/RBAC, secrets, events, services, tasks, API,
terminal, CLI).
