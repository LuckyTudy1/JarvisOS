# JARVIS OS — development progress

This file lets any future development session resume without reconstructing context.
Update it at the end of every working session.

## Current phase
Phases 0–4 **complete** (software; simulated hardware). Next: Phase 5–8 (Control Centre
dashboard, integrations, automations, Echo Link device protocol, plugins, updates).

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
- **Phase 0** research: `docs/research/*.md`, architecture, ADRs.
- **Phase 1** core: config (YAML + env overrides + schema), SQLite (WAL, migrations),
  auth (scrypt, sessions, API tokens, first-run setup code), RBAC, encrypted secret store,
  approvals (password/PIN re-entry), audit log, redaction, rate limiting, LAN-only guard,
  service supervisor with backoff, background tasks, event bus, REST + WebSocket API,
  restricted terminal, `jarvis` CLI.
- **Phase 2–4** assistant:
  - `nlu/` deterministic British-English intent parser (timers, alarms, reminders, weather,
    news, music, volume, smart home, routines, model routing, memory, tasks, training,
    computer, calendar/email, help/status) and spoken number/time parsing.
  - `scheduler.py` persistent timers/alarms/reminders; DST-correct recurrences; missed items
    after a restart are announced, never silently dropped.
  - `conversation.py` temporary conversations (TTL) + explicit memories.
  - `ai/` model registry (YAML + Models API discovery, `latest:<family>` aliases), routing
    levels 1–4 (escalation only on request), Claude provider (official SDK, streaming,
    adaptive thinking, effort, manual tool loop, refusal/truncation handling), tool registry
    with permissions/approvals/untrusted-output wrapping, monthly spend guard, usage log.
  - `voice/` VAD (energy/Silero), generated cues, LED state mapping to EchoMuse, engines
    (openWakeWord, faster-whisper, Piper, Vosk, Wyoming client), training (corrections,
    vocabulary, WER — no model retraining claimed), per-device pipeline state machine with
    interrupt, mute, follow-up, "Did you say…?" training/clarification dialogue and
    sentence-by-sentence speech of streamed answers.
  - `devices/` device abstraction, simulated device, manager with multi-room wake
    arbitration and alert routing.
  - `integrations/` Open-Meteo weather (cache, stale fallback on 429), RSS news, Wikipedia/
    DuckDuckGo look-ups, music (Radio Browser, local library, podcasts; ffmpeg → device
    music channel). Spotify reports "not linked" (Phase 5–8).
  - APIs: `/assistant`, `/voice`, `/ai`, `/schedules`, `/devices` (+ simulator).
  - Terminal: `timers/alarms/reminders list`, `models list|current|discover`, `ai usage`,
    `ask`, `voice status|test|train`, `devices list`, `weather`, `news`, `music status|stop`,
    `memory list`.
- Tests: 150 passing (`pytest`), plus opt-in `-m network`. The `voice_local` loop-back test
  runs real Piper → openWakeWord → Whisper on synthetic speech when models are present.

## Verified live (3 Dec 2026, development container, no Echo Dot)
- jarvisd with real engines: `voice test` loop-back WER 0% on two phrases, ASR ≈0.5 s for
  ~3 s utterances (base.en int8, container CPU). Synthetic speech, not a microphone.
- Open-Meteo forecast + rain answer, BBC technology RSS, Wikipedia summary, Radio Browser
  lookup + BBC Radio 4 HLS stream decoded by ffmpeg to the simulated device — all worked.
  Open-Meteo returned 429 for one request (handled with a clear message).

## External blockers
- **No physical Echo Dot** available to the project: all hardware paths are validated only
  against a simulated device.
- **Claude**: no legitimate £0 route. Needs an owner-supplied Claude API credential (paid).
  All Claude code paths are tested against a scripted test double and a fake SDK stream only.
- **Echo unlock** requires the owner to choose to run an upstream bootrom-exploit tool
  (firebreak/amonet). JARVIS will not automate it.

## Next steps (Phase 5–8)
1. Echo Link: EchoMuse `/control` + `/data` WebSocket endpoints, `_emcontroller._tcp` mDNS,
   pairing/approval; native device protocol + `jarvis-device` agent (host mic/speaker).
2. Integrations: Home Assistant (allow-list, blocked safety domains), calendar (ICS),
   email (IMAP read; send only via approval), computer companion (HMAC, allow-list),
   Spotify (OAuth PKCE, Premium-only control).
3. Automations engine + routine builder; plugins (manifest, permissions, SDK, example);
   updates (Ed25519-signed packages, backups, migrations, rollback, recovery CLI).
4. Control Centre (React/TS/Vite): Overview, Devices, AI models, Voice (training), 
   Integrations, Automations, Terminal, Logs, Updates, Settings.
