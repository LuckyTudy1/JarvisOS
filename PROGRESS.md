# JARVIS OS: development progress

This file lets any future development session carry on without reconstructing context. Update it at the end of every working session. The full evidence is in the [final implementation report](docs/reports/final-implementation-report.md).

## Current phase

**Phases 0–10 are done in software, as far as is possible without hardware. Version 0.1.0, 4 December 2026.**

Phase 9 (hardware deployment) and phase 10 (the first stable release) are only partly done, because they need things the project didn't have: a physical Echo Dot, a microphone, an ARM computer and a Claude API key. The next stage is checking 0.1.0 on real hardware; see [Next steps](#next-steps).

Since 0.1.0, at the owner's request (unreleased, in the [changelog](CHANGELOG.md#unreleased)): a purple pulsing ring with *Thinking…* while JARVIS works out an answer, exact sums and spellings, and better Wikipedia matching. A local AI model was also added (ADR-0008) and then removed on 14 December 2026, when the owner got Claude Max, whose monthly API credit pays for Claude (ADR-0009). The design is back to the original one: Claude, on the owner's existing computer, with no local model and no Raspberry Pi.

Also on 14 December 2026: the owner has a tall Echo (1st Gen) too. JARVIS can't be installed on it (Amazon locks it, and the project doesn't bypass device protections), so any Echo can now be JARVIS's **speaker over Bluetooth** instead: `install.sh --device-desktop` runs `jarvis-device` in the desktop session where Bluetooth audio lives, `jarvis-device --list-devices` shows the sound devices, and [an Echo as JARVIS's speaker](docs/guides/echo-speaker.md) is the owner's step-by-step setup guide. Untried with a real Echo.

The owner may buy an Echo Dot 2nd Gen. The Echo link was re-checked against EchoMuse as of 14 December 2026 (`45263e3`): the protocol is compatible, but upstream's setup wizard now gives the Dot link credentials, after which it only dials `wss://` to a server with the EchoMuse controller's certificate. JARVIS now offers that encrypted link (port 8770) once the owner copies the controller's `server.pem` and `server.key` ([step 4](docs/deployment/echo-dot-2.md#4-give-jarvis-the-echomuse-controllers-certificate)), and remembers an approved Dot's token. [Buying one](docs/deployment/echo-dot-2.md#buying-one) says what to check. Tested with a simulated Dot only.

Then the owner asked for the Dot to **replace the Echo software, not just be a connector**, and chose "the Dot is JARVIS, the computer thinks". After the Echo stage Amazon's software is gone from the Dot (emOS and EchoMuse replace it), and the Dot now **listens for "Jarvis" itself** (EchoMuse's private listening), sending no audio until it hears it, while the JARVIS computer does speech recognition, Claude and the voice (`jarvisd` needs 590–680 MB; the Dot has 512 MB). This is the default for any Dot that can do it (`devices.echo_listening`, Settings → Security); a Dot without its wake-word files is button-only and never streams. While checking against upstream, a real bug turned up: `owwOnDevice` was sent as `true` instead of `"on"`, which makes the Dot drop the whole settings message. Fixed. [What the Dot becomes](docs/deployment/echo-dot-2.md#what-the-dot-becomes). Tested with a simulated Dot only.

Then the owner asked whether the JARVIS computer could live in the cloud and switch on only when they say "Jarvis". It can't (the Dot listens only while connected to a running JARVIS, gives it 3 seconds to answer, and alarms need JARVIS running), so they asked for JARVIS to run on a **Raspberry Pi** and "always run on that" ([ADR-0010](docs/adr/0010-raspberry-pi-host.md)). Added: [the Raspberry Pi guide](docs/deployment/raspberry-pi.md); a **systemd watchdog** (`jarvis/watchdog.py`, `WatchdogSec=120`) that restarts a hung JARVIS after it logs where every thread was stuck; **power, heat and disk checks** (`jarvis/hosthealth.py`) shown on the Overview; an installer that checks the system's own architecture (32-bit Raspberry Pi OS runs a 64-bit kernel) and warns about under-voltage and overheating; settings, credentials and update state flushed to disk before replacing; and a real fix: an alarm a Pi's clock jumps past after a power cut was rung hours late, and is now reported as missed and announced. JARVIS was then installed and run on emulated 64-bit ARM (Debian 12 and 13, the bases of Raspberry Pi OS, under QEMU): the installer finished on both, JARVIS started as its service account, all four speech engines worked, and the whole test suite passed with QEMU imitating a Pi 5's and a Pi 4's processor. That found and fixed real problems: mDNS never announced JARVIS if it started before the computer had an address (usual for a Pi after a power cut), so the Dot couldn't find it until a restart; loading Whisper asked huggingface.co about the model on every start, and failed outright if that connection was cut off; importing the Claude SDK held up JARVIS's start; and the companion's status answer failed on a Linux computer without a battery folder. QEMU couldn't run mDNS at all (it doesn't support a multicast socket option), so finding the Dot is unchecked. Nothing has been run on a real Pi.

## Completed

| Phase | What | Evidence |
|---|---|---|
| 0 | Hardware research, foundation choice (emOS + EchoMuse on the Dot, heavy work on a Linux host), stack, architecture, seven ADRs | `docs/research/`, `docs/architecture.md`, `docs/adr/` |
| 1 | Core: configuration, SQLite and migrations, users and roles, encrypted credentials, approvals, audit, rate limits, supervisor, tasks, event bus, REST and WebSocket API, the `jarvis` command | Tests |
| 2 | Voice: wake word, speech recognition and synthesis, voice activity detection, chimes, light ring, interrupt and mute, first-run training with corrections, vocabulary and accuracy, quiet mode | Tests; live with synthetic speech |
| 3 | Claude: provider, model registry and discovery, routing levels 1–4 (Haiku default), tools with permissions and approvals, spending cap, temporary conversations, memories, the extension interface for future Claude services | Tests against a simulated API |
| 4 | Weather, time, alarms, timers, reminders, news, look-ups, music (radio, local files, podcasts) | Tests; weather, news, look-ups and radio live |
| 5 | Control Centre (11 pages), restricted terminal, device management, voice-training dashboard, logs, AI settings, integrations | Tests; 20-step browser test against a real jarvisd |
| 6 | Home Assistant, ICS/Google/Microsoft calendars, email with approval, Spotify, search, the computer companion, OAuth with PKCE, per-person access to private data | Tests with stand-ins for the services |
| 7 | Routines (time, event and phrase triggers, conditions, builder), pairing, rooms, wake-word arbitration, multi-device alerts | Tests and simulated devices |
| 8 | Plugins with an SDK, signed updates with trial period and rollback, backups, the recovery command, developer docs | Tests; updates and rollback live with real processes |
| 9 | Installer (host, device, device-only, no-voice), systemd units, Docker image, Echo stage plan with an approval gate, hardware limits documented | Install and Docker checked in containers. **Nothing run on a Dot.** |
| 10 | End-to-end tests, bug fixing, benchmarks, recovery and offline tests, security and privacy reviews, installation docs, final report | See the reports. **No stable release yet.** |

## Outstanding

- Everything that needs hardware: checklist parts A (Linux computer with a microphone), B (Echo Dot) and C (Raspberry Pi).
- Claude with a real API key.
- Real accounts: Home Assistant, Google, Microsoft, a mail server, Spotify Premium.
- Gaps against the brief: no pronunciation dictionary; no guided background-noise test; wake-word pronunciation can't be trained in JARVIS; routines can't be created by voice; plugins aren't sandboxed; no Bluetooth audio on the Dot. See [ROADMAP.md](ROADMAP.md).
- The first stable release, after checklist part A passes.

## Files

264 files are tracked. The main ones:

| Area | Where |
|---|---|
| Backend (`jarvisd`) | `backend/jarvis/` (114 files, besides the built Control Centre), `backend/jarvis_launcher/` |
| Control Centre | `frontend/src/` (source), `backend/jarvis/static/` (the committed build), `frontend/e2e/smoke.mjs` |
| Device agent, companion, command line | `device/agent/`, `companion/`, `cli/` |
| Plugins | `plugin-sdk/`, `plugins/unit_converter/` |
| Deployment | `deploy/install.sh`, `deploy/uninstall.sh`, `deploy/systemd/`, `deploy/docker/` |
| Scripts | `scripts/` (models, frontend build, benchmarks, security check, releases) |
| Tests | `tests/` (24 test files, `fakes.py`, `conftest.py`) |
| Docs | `README.md`, `ROADMAP.md`, `CHANGELOG.md`, `SECURITY.md`, `CONTRIBUTING.md`, `docs/` (architecture, ADRs, research, guides, deployment, reports, checklist, licensing) |

## Key decisions

All in `docs/adr/`.

1. **Device foundation:** the Dot runs emOS with the EchoMuse daemon; JARVIS implements EchoMuse's controller protocol (ADR-0001). Written against EchoMuse commit `044c34f`; re-checked against `45263e3` on 14 December 2026.
2. **Heavy work on an existing computer** (the JARVIS host); the Dot is a microphone, speaker and light ring (ADR-0002).
3. **Python, FastAPI and SQLite** for the backend (ADR-0003).
4. **Claude is the only language model.** Disabled until the owner adds an API key; subscription sign-in isn't allowed for third-party apps (ADR-0004). A local model was tried and removed (ADR-0008, superseded by ADR-0009). The owner's Claude Max plan includes US$100 of API credit a month, claimed by linking a Claude Console organisation on claude.ai; that pays for the key.
5. **A local intent parser before any model call**, so everyday commands work without Claude or the internet (ADR-0005).
6. **React, TypeScript and Vite** for the Control Centre, built into the backend (ADR-0006).
7. **Signed update packages** with release folders, a trial period and rollback (ADR-0007).
8. **A Raspberry Pi 5 that's always on is the recommended JARVIS computer** (ADR-0010, replacing ADR-0009's "no Raspberry Pi"). JARVIS keeps itself running: crash and hang restarts, power and heat warnings, and alarms that a clock jump passes are reported missed rather than rung late.

Later decisions, recorded in the code and docs:

- Voice is never authentication. People near a microphone get a limited "voice" role.
- Members need the owner's per-person permission for the linked calendar and mailbox.
- Without Claude, simple factual questions are looked up on Wikipedia; nothing else stands in for Claude.
- Quiet mode ends by itself at `voice.quiet_until`; alarms and timers still ring.
- Sums and spellings are worked out by JARVIS, never by Claude: exact, instant and free.
- While JARVIS works out an answer, the light ring pulses purple and *Thinking…* is shown wherever there's a display. Voice training pulses white.
- Future Claude services get an interface (`jarvis.ai.services`) and an empty registry until a supported API exists.
- An Echo Dot hears the wake word itself and sends nothing before it (EchoMuse's private listening). Nothing ever falls back to streaming without the owner choosing it; `jarvis-device` microphones still stream to JARVIS, which listens for the wake word.

## Test results (14 December 2026)

- `pytest`: **336 passed**, 1 deselected (the network test), after the Raspberry Pi work (312 before it, 298 before private listening on the Echo Dot). 242 passed for 0.1.0.
- Emulated 64-bit ARM (arm64 containers under QEMU 8.2 user-mode emulation, on x86_64):
  - Debian 12 (Python 3.11.2) and Debian 13 (Python 3.13.5): `install.sh --yes` finished (exit 0) with faster-whisper 1.2.1, CTranslate2 4.9.3, piper-tts 1.9.1 and onnxruntime 1.32.0 from 64-bit ARM wheels (openWakeWord 0.6.0 on Python 3.11, 0.4.0 on 3.13); `fetch_models.py --check` passed; jarvisd started as the `jarvis` user and `/api/v1/health` answered.
  - Speech engines, one phrase each on both: Piper spoke, openWakeWord heard "Hey Jarvis", Silero VAD found the speech, and Whisper `base.en` transcribed "What time is it?" exactly, with no network. That was with QEMU imitating a Pi 5's processor (`QEMU_CPU=cortex-a76`) on both, and a Pi 4's (`cortex-a72`) on Debian 13.
  - Test suite with the final code, QEMU imitating a Pi 5's processor: Debian 12 **335 passed**, Debian 13 **335 passed**; Debian 13 imitating a Pi 4's: **335 passed**. Each had 1 skipped (the real-engine test, whose models weren't copied; the one-phrase check above covers it). The first run, before the fixes, had 4 failures on Debian 12: three from running the tests against the installed copy and Python 3.11's setuptools start-up hook, and one timing assertion; all fixed in the tests.
  - QEMU's default processor ("max") has ARM features no Raspberry Pi has (SVE, SME). With it, Debian 13's numpy 2.5.5 picks OpenBLAS 0.3.34's `armv9sme` routines, whose float32 matrix multiply came out wrong (largest error 90, against 3×10⁻⁵ otherwise), so Whisper misheard "What time is it?" as unrelated words. `OPENBLAS_CORETYPE=ARMV8` or a Pi's processor fixes it; Debian 12's numpy 2.4.6 isn't affected. Whether real SME hardware does the same is unknown. JARVIS also took 35 s to start on that processor (6 s imitating a Pi 5), past the HTTPS test's 30 s, which now waits a minute.
  - Not meaningful under emulation: speed (the benchmark's speech part ran for over 1½ hours and was stopped), memory, and mDNS (QEMU 8.2 doesn't support `IP_MULTICAST_IF`; the same call works natively).
- `install.sh --dry-run --device-desktop`: runs and prints the desktop steps. The new user service passes `systemd-analyze --user verify`.
- Network test (live Open-Meteo): passed at 00:04. It can hit HTTP 429 on a shared IP address.
- Browser test: **20 of 20 steps**, run again after the Raspberry Pi work; the settings step now also checks the Echo Dot listening setting. (0.1.0's docs said 21; that was a miscount.)
- `ruff`: clean. `tsc --noEmit`: clean.
- `scripts/security_check.sh` (14 December, again after the Raspberry Pi work): pip-audit and npm audit found nothing; bandit 0 high, 10 medium (reviewed, unchanged).
- Live checks, benchmarks and the real-process update: see the [final report](docs/reports/final-implementation-report.md#live-checks).

## Known bugs

- Memories are stored and shown in lower case.
- The live weather test fails when Open-Meteo rate-limits a shared IP address (JARVIS handles it; the test can't).
- The Vosk recogniser and podcast feeds have never been run or tested.

## External blockers

- **No physical Echo Dot.** Every Echo criterion is unproven.
- **No Claude API key yet.** The owner has Claude Max, whose monthly API credit can pay for one ([guide](docs/guides/integrations.md#adding-the-key)); the key goes into the Control Centre on their own computer, never into the repository. JARVIS will never buy credits.
- **The owner's Echo Dot is a 3rd Gen with Clock** (found 4 December 2026), not a 2nd Gen, and their other Echo is a tall 1st Gen (14 December). Neither can run JARVIS, so the Echo stage can't be done with them. Either can be JARVIS's speaker over Bluetooth ([guide](docs/guides/echo-speaker.md), untried); a 2nd Gen Dot is the only Echo JARVIS can take over ([details](docs/research/hardware-compatibility.md#other-echo-dots-including-the-owners-3rd-gen-with-clock)).
- **The Echo unlock is the owner's decision** (firebreak/amonet, upstream tools). JARVIS will never automate it.
- **No microphone, speaker, Raspberry Pi or booted systemd** in the development environment (64-bit ARM only under QEMU emulation).
- **Owner accounts** are needed for Home Assistant, Google, Microsoft, email and Spotify.

## Next steps

1. The owner links a Claude Console organisation to their Max plan, creates an API key and adds it in the Control Centre. Then check Claude for real: answers, streaming, model discovery, tool use, cost.
2. Install on the owner's Linux computer with a microphone, using their Echo as the speaker over Bluetooth (`sudo bash deploy/install.sh --device-desktop`, then [the guide](docs/guides/echo-speaker.md)), and work through checklist part A, including A12–A17. Fix what it finds.
3. Link real accounts, Home Assistant first, and check each integration.
4. If the owner gets an Echo Dot 2nd Gen ([what to check when buying](docs/deployment/echo-dot-2.md#buying-one)) and chooses to, carry out the Echo stage, including copying the EchoMuse controller's certificate (step 4) and checking the Dot listens for "Jarvis" itself (step 7), and checklist part B (B22–B26 cover private listening). Re-check upstream EchoMuse for wire-contract changes first (`docs/device-controller-interface.md` in their repository, against `45263e3`).
5. If the owner gets a Raspberry Pi, set it up with [the Pi guide](docs/deployment/raspberry-pi.md) and work through checklist part C, including the benchmark, the hang and power-cut checks and a week's soak.
6. Declare the first stable release in `CHANGELOG.md`.
7. Then the [roadmap](ROADMAP.md#planned): plugin isolation, passphrase-protected backups, two-factor sign-in.

## How to resume

```bash
.venv/bin/python -m pytest -q
```

Read this file, then the [final report](docs/reports/final-implementation-report.md) and [CONTRIBUTING.md](CONTRIBUTING.md). Development happens on the `claude/zealous-mccarthy-acv872` branch.
