# JARVIS OS: development progress

This file lets any future development session carry on without reconstructing context. Update it at the end of every working session. The full evidence is in the [final implementation report](docs/reports/final-implementation-report.md).

## Current phase

**Phases 0–10 are done in software, as far as is possible without hardware. Version 0.1.0, 4 December 2026.**

Phase 9 (hardware deployment) and phase 10 (the first stable release) are only partly done, because they need things the project didn't have: a physical Echo Dot, a microphone, an ARM computer and a Claude API key. The next stage is checking 0.1.0 on real hardware; see [Next steps](#next-steps).

Since 0.1.0, at the owner's request (unreleased, in the [changelog](CHANGELOG.md#unreleased)): an optional local AI model for everyday questions, evaluated on four models with SmolLM3-3B chosen as the default ([evaluation](docs/reports/local-ai-evaluation.md)), and a purple pulsing ring with *Thinking…* while JARVIS works out an answer.

## Completed

| Phase | What | Evidence |
|---|---|---|
| 0 | Hardware research, foundation choice (emOS + EchoMuse on the Dot, heavy work on a Linux host), stack, architecture, seven ADRs | `docs/research/`, `docs/architecture.md`, `docs/adr/` |
| 1 | Core: configuration, SQLite and migrations, users and roles, encrypted credentials, approvals, audit, rate limits, supervisor, tasks, event bus, REST and WebSocket API, the `jarvis` command | Tests |
| 2 | Voice: wake word, speech recognition and synthesis, voice activity detection, chimes, light ring, interrupt and mute, first-run training with corrections, vocabulary and accuracy, quiet mode | Tests; live with synthetic speech |
| 3 | Claude: provider, model registry and discovery, routing levels 1–4 (Haiku default), tools with permissions and approvals, spending cap, temporary conversations, memories, the extension interface for future Claude services | Tests against a simulated API |
| 4 | Weather, time, alarms, timers, reminders, news, look-ups, music (radio, local files, podcasts) | Tests; weather, news, look-ups and radio live |
| 5 | Control Centre (11 pages), restricted terminal, device management, voice-training dashboard, logs, AI settings, integrations | Tests; 21-step browser test against a real jarvisd |
| 6 | Home Assistant, ICS/Google/Microsoft calendars, email with approval, Spotify, search, the computer companion, OAuth with PKCE, per-person access to private data | Tests with stand-ins for the services |
| 7 | Routines (time, event and phrase triggers, conditions, builder), pairing, rooms, wake-word arbitration, multi-device alerts | Tests and simulated devices |
| 8 | Plugins with an SDK, signed updates with trial period and rollback, backups, the recovery command, developer docs | Tests; updates and rollback live with real processes |
| 9 | Installer (host, device, device-only, no-voice), systemd units, Docker image, Echo stage plan with an approval gate, hardware limits documented | Install and Docker checked in containers. **Nothing run on a Dot.** |
| 10 | End-to-end tests, bug fixing, benchmarks, recovery and offline tests, security and privacy reviews, installation docs, final report | See the reports. **No stable release yet.** |

## Outstanding

- Everything that needs hardware: checklist parts A (Linux computer with a microphone) and B (Echo Dot).
- Claude with a real API key.
- Real accounts: Home Assistant, Google, Microsoft, a mail server, Spotify Premium.
- Raspberry Pi install and benchmarks.
- Gaps against the brief: no pronunciation dictionary; no guided background-noise test; wake-word pronunciation can't be trained in JARVIS; routines can't be created by voice; plugins aren't sandboxed; no Bluetooth audio on the Dot. See [ROADMAP.md](ROADMAP.md).
- The first stable release, after checklist part A passes.

## Files

275 files are tracked. The main ones:

| Area | Where |
|---|---|
| Backend (`jarvisd`) | `backend/jarvis/` (115 files, besides the built Control Centre), `backend/jarvis_launcher/` |
| Control Centre | `frontend/src/` (source), `backend/jarvis/static/` (the committed build), `frontend/e2e/smoke.mjs` |
| Device agent, companion, command line | `device/agent/`, `companion/`, `cli/` |
| Plugins | `plugin-sdk/`, `plugins/unit_converter/` |
| Deployment | `deploy/install.sh`, `deploy/uninstall.sh`, `deploy/systemd/`, `deploy/docker/` |
| Scripts | `scripts/` (models, frontend build, benchmarks, security check, releases) |
| Tests | `tests/` (17 test files, `fakes.py`, `conftest.py`) |
| Docs | `README.md`, `ROADMAP.md`, `CHANGELOG.md`, `SECURITY.md`, `CONTRIBUTING.md`, `docs/` (architecture, ADRs, research, guides, deployment, reports, checklist, licensing) |

## Key decisions

All in `docs/adr/`.

1. **Device foundation:** the Dot runs emOS with the EchoMuse daemon; JARVIS implements EchoMuse's controller protocol (ADR-0001). Written against EchoMuse commit `044c34f`.
2. **Heavy work on an existing computer** (the JARVIS host); the Dot is a microphone, speaker and light ring (ADR-0002).
3. **Python, FastAPI and SQLite** for the backend (ADR-0003).
4. **Claude is the only cloud language model.** Disabled until the owner adds an API key; subscription sign-in isn't allowed for third-party apps (ADR-0004, amended by ADR-0008).
5. **A local intent parser before any model call**, so everyday commands work without Claude or the internet (ADR-0005).
6. **React, TypeScript and Vite** for the Control Centre, built into the backend (ADR-0006).
7. **Signed update packages** with release folders, a trial period and rollback (ADR-0007).
8. **A local model for everyday questions**, optional, openly licensed (no Llama or Gemma), run in-process by llama.cpp, with Wikipedia as a reference; Claude kept for big jobs. Chosen by the owner after hearing that the API is prepaid (ADR-0008). **SmolLM3-3B is the default**: of four models, it got the most answers right (154 of 162, marked by hand). SmolLM2-1.7B, two answers behind and faster, is the fallback for slower computers ([evaluation](docs/reports/local-ai-evaluation.md)).

Later decisions, recorded in the code and docs:

- Voice is never authentication. People near a microphone get a limited "voice" role.
- Members need the owner's per-person permission for the linked calendar and mailbox.
- Without Claude or the local model, simple factual questions are looked up on Wikipedia.
- The local model never answers sums, spellings, questions about the household's own lives or events after this year: JARVIS answers those itself. First-aid answers end with a 999/111 note.
- When the local model starts repeating itself, JARVIS stops it and keeps the answer up to where the repetition began.
- Wikipedia stays on for the local model, as the owner asked, although in the evaluation it fixed only as many answers as it broke.
- While JARVIS works out an answer, the light ring pulses purple and *Thinking…* is shown wherever there's a display. Voice training pulses white.
- Quiet mode ends by itself at `voice.quiet_until`; alarms and timers still ring.
- Future Claude services get an interface (`jarvis.ai.services`) and an empty registry until a supported API exists.

## Test results (4 December 2026)

- `pytest`: **334 passed**, 1 skipped (a llama.cpp test that needs a model file; it passes with SmolLM3), 1 deselected (the network test). 242 passed for 0.1.0.
- Network test (live Open-Meteo): passed at 00:04. It can hit HTTP 429 on a shared IP address.
- Browser test: **21 of 21 steps**.
- `ruff`: clean. `tsc --noEmit`: clean.
- `scripts/security_check.sh` (4 December, with the local AI packages): npm audit found nothing; bandit 0 high, 10 medium (reviewed), 32 low; pip-audit found one advisory in diskcache, which llama-cpp-python requires and JARVIS never uses ([details](docs/reports/security-privacy-review.md#tool-results)). It exits with an error until diskcache is fixed.
- Live checks, benchmarks and the real-process update: see the [final report](docs/reports/final-implementation-report.md#live-checks).

## Known bugs

- Memories are stored and shown in lower case.
- The live weather test fails when Open-Meteo rate-limits a shared IP address (JARVIS handles it; the test can't).
- The Vosk recogniser and podcast feeds have never been run or tested.

## External blockers

- **No physical Echo Dot.** Every Echo criterion is unproven.
- **The owner's Echo Dot is a 3rd Gen with Clock** (found 4 December 2026), not a 2nd Gen. No way is known to run other software on it, so the Echo stage can't be done with it. The owner can use `jarvis-device` with a microphone and speaker, the Dot as a Bluetooth speaker (untried), or a 2nd Gen Dot ([details](docs/research/hardware-compatibility.md#other-echo-dots-including-the-owners-3rd-gen-with-clock)).
- **No Claude API key.** It costs money; there is no legitimate free route. JARVIS will never buy credits.
- **The Echo unlock is the owner's decision** (firebreak/amonet, upstream tools). JARVIS will never automate it.
- **No microphone, speaker, ARM computer or booted systemd** in the development environment.
- **Owner accounts** are needed for Home Assistant, Google, Microsoft, email and Spotify.

## Next steps

1. Install on a Linux computer with a USB microphone and a speaker (`sudo deploy/install.sh --device`) and work through checklist part A. Fix what it finds.
2. With the owner's API key, check Claude: answers, streaming, model discovery, tool use, cost.
3. Install and benchmark on a Raspberry Pi 4 or 5, with the local AI model (checklist A12–A15); add the numbers to the benchmark and evaluation reports. If SmolLM3 is too slow there, evaluate SmolLM2 on the Pi too.
4. Link real accounts, Home Assistant first, and check each integration.
5. If the owner chooses, carry out the Echo stage and checklist part B.
6. Declare the first stable release in `CHANGELOG.md`.
7. Then the [roadmap](ROADMAP.md#planned): plugin isolation, passphrase-protected backups, two-factor sign-in, on-device wake word.

## How to resume

```bash
.venv/bin/python -m pytest -q
```

Read this file, then the [final report](docs/reports/final-implementation-report.md) and [CONTRIBUTING.md](CONTRIBUTING.md). Development happens on the `claude/zealous-mccarthy-acv872` branch.
