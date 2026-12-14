# JARVIS OS architecture

## 1. Big picture

```
 ┌───────────────────────── Echo Dot 2 "biscuit" (JARVIS device) ─────────────────────────┐
 │ Device operating environment: emOS (busybox, static init, vendor 3.18 kernel)           │
 │ Hardware layer: EchoMuse device daemon (MIT, upstream, unmodified)                      │
 │   7 mics → AEC/beamforming → 16 kHz mono PCM      LED ring renderer (12 RGB)            │
 │   speaker mixer (voice + music planes)            buttons, mute line, volume            │
 │   wake word scored on the Dot: no audio is sent until it hears "Jarvis"                 │
 └───────────────▲──────────── WebSocket /control (JSON) + /data (binary), token ─────────┘
                 │  mDNS _emcontroller._tcp  (device dials out; it listens on nothing)
 ┌───────────────┴──────────────── JARVIS host (an existing computer) ────────────────────┐
 │ jarvisd  (Python 3.11+, FastAPI, SQLite)                                                │
 │                                                                                          │
 │  Device links      Echo Link (EchoMuse contract) · JARVIS device protocol · simulator    │
 │  Voice engine      wake word (jarvis-device) → VAD → ASR → corrections → TTS → device    │
 │  JARVIS Core       intents · router · conversations · tasks · tools · permissions         │
 │  Claude layer      model registry · provider (disabled until credential) · temp sessions │
 │  Features          scheduler · weather · news · music · smart home · calendar · email    │
 │  Automation        routines (triggers/conditions/actions) · event bus                    │
 │  Platform          plugins · updates/backups/rollback · audit · secrets · RBAC           │
 │  Control Centre    REST API + WebSocket events + React dashboard + restricted terminal   │
 └──────▲───────────────────▲───────────────────────▲─────────────────────▲──────────────┘
        │                   │                       │                     │
   jarvis CLI         Web browser           Wyoming servers         Computer companion
   (same API)      (dashboard; optional)   (optional off-load)      (HMAC-authenticated)
```

`jarvisd` runs as a system service (systemd unit or Docker restart policy). It needs no
browser to stay open; the dashboard is only a client.

## 2. Layers and their interfaces

Every replaceable part is behind a small Python interface in `backend/jarvis/`:

| Layer | Interface | Implementations in v0.1 |
|---|---|---|
| Device link | `devices.base.DeviceConnection` (`play_audio`, `set_led`, `show_status`, `start_listening`, `stop_listening`, `set_volume`, `duck`, `flush`) | `devices.echolink` (the EchoMuse wire contract; `jarvis-device` speaks the same protocol and is told apart by its `board` field). One addition EchoMuse never sees: a device that declares the `display` capability gets `{"type": "display", "text": "Thinking…"}` while JARVIS works out an answer, and an empty text afterwards (`show_status`). `devices.simulated` |
| Wake word | `voice.providers.base.WakeWordProvider` | openWakeWord (local), Wyoming, device-reported |
| VAD | `voice.vad.VoiceActivityDetector` | energy VAD, Silero (optional) |
| ASR | `voice.providers.base.SpeechToText` | faster-whisper (local), Wyoming, Vosk |
| TTS | `voice.providers.base.TextToSpeech` | Piper (local), Wyoming, tone-only fallback |
| Language model | `ai.providers.base.LanguageModelProvider` | Claude (Anthropic SDK). A clearly-labelled mock exists **only** in the test suite |
| Skills | An async function decorated with `@skill("intent.name", permission=...)` from `skills.base`, taking a `SkillContext` and returning a `Reply` | time, timers/alarms/reminders, volume, weather, news, music, smart home, routines, models, memory, system, tasks, training |
| Integrations | A convention rather than a base class: a service class in `integrations/` with a `status()` method and an error class whose message can be spoken, using the size- and time-limited helpers in `integrations/http.py`, created in `assembly.py` | Open-Meteo, RSS news, Wikipedia search, local music, internet radio, podcasts, Spotify, Home Assistant, ICS/Google/Microsoft calendars, IMAP/Gmail/Outlook mail, computer companion |
| Plugins | `jarvis_sdk.PluginContext` (permission-gated; implemented in `plugins/manager.py`) | loaded from `plugins/` and the data directory |
| Future Claude services (research, coding, projects, existing chats…) | `ai.services.ClaudeService`, registered on `rt.ai_services`; each run is a JARVIS task with real progress | None. No supported API exists for them yet ([claude-access.md](research/claude-access.md)) |

## 3. A voice request, end to end

1. **An Echo Dot listens for "Jarvis" itself** (EchoMuse's private listening, the default)
   and sends nothing until it hears it. It then reports the wake with a session number, and
   that session's audio follows as `0x07` frames, starting where the wake word ended. JARVIS
   acknowledges the session (`listen_ack`) when it takes the turn, or closes it at once
   (`listen_close`: muted, busy, or another device won). A `jarvis-device` microphone instead
   streams its audio (16 kHz mono) while it is not muted, and JARVIS's **wake-word detector**
   scores it in 80 ms frames.
2. When "Jarvis" is heard, the **arbiter** waits `arbitration_window_ms` (default 250 ms) for
   other devices that heard the same word and picks the one with the best score.
3. The chosen device plays the activation cue, its ring turns **blue → moving cyan**, music
   is ducked.
4. **VAD** ends the utterance on trailing silence (or `max_listen_seconds`), and JARVIS closes
   the Dot's session. The action button and follow-up questions use a short turn the Dot ends
   itself (`mic_start` with `lock_mic`), after which it listens locally again.
5. **ASR** transcribes, biased by the training vocabulary; **correction mappings** learnt in
   training are applied (`"jarvis set a timer for tin minutes" → "ten minutes"`).
6. The **intent parser** (deterministic, British English) tries local skills first
   (Level 1), including exact sums and spelling. Model-switch phrases ("use Sonnet for
   this…") set a *per-request* override.
7. If no local skill matches, the **router** sends the request with the **temporary
   session**'s short context to Claude (Level 2 default Haiku; 3/4 only when asked). If
   Claude is not connected, JARVIS says so. Claude may call JARVIS **tools**; sensitive tools
   need separate confirmation. While JARVIS works, the ring pulses purple and devices with a
   display (and the Control Centre) show *Thinking…*.
8. The reply is spoken by **TTS** sentence by sentence; the ring animates cyan; music is
   restored to its previous volume afterwards.
9. The session expires after `conversation.timeout_seconds` (default 120 s). Nothing is
   written to disk unless the user says "save this".

## 4. Data and storage

- One data directory (`$JARVIS_DATA_DIR`, default `~/.local/share/jarvis`):
  `jarvis.db` (SQLite, WAL), `config.yaml`, `secrets.enc` + `secret.key` (0600),
  `models/`, `music/`, `backups/`, `logs/`, `plugins/`, `releases/`.
- Schema changes go through numbered migrations (`backend/jarvis/db_migrations.py`).
- Raw audio is never written to disk unless the owner enables training-sample retention.

## 5. Security model (summary — see `SECURITY.md`)

- Dashboard/API bind to the LAN only; requests from public IP ranges are refused.
- Users have roles (`owner`, `admin`, `member`, `child`, `guest`) mapped to permissions.
- Voice is **never** authentication: sensitive actions need dashboard/CLI approval or a PIN.
- Secrets are encrypted at rest (Fernet) with a separately-stored key.
- Plugins declare permissions; untrusted plugins never get raw microphone, credential or
  shell access. The AI never gets a shell.
- External content (web pages, RSS, email bodies) is passed to Claude as quoted data with an
  explicit instruction that it is untrusted.

## 6. Repository map

| Directory | Contents |
|---|---|
| `backend/jarvis/` | The `jarvisd` service. Sub-packages: `core` concerns at top level, `voice/`, `ai/`, `skills/`, `integrations/`, `automations/`, `devices/`, `plugins/`, `updates/`, `api/` |
| `frontend/` | React + TypeScript + Vite Control Centre (built into `backend/jarvis/static/`) |
| `cli/jarvis_cli/` | `jarvis` command-line client (talks to the same API) |
| `companion/jarvis_companion/` | Computer companion app |
| `plugin-sdk/jarvis_sdk/` | Plugin SDK |
| `plugins/` | Bundled plugins (example: `unit_converter`) |
| `backend/jarvis_launcher/` | `jarvis-launch`: starts the active release and rolls back one that keeps failing |
| `device/agent/` | `jarvis-device`: the device agent for a PC or Raspberry Pi microphone and speaker |
| `config/` | Model registry and update-signing key folder (installed to `share/jarvis`) |
| `deploy/` | `install.sh`/`uninstall.sh`, systemd units, Docker image and Compose file |
| `scripts/` | Speech-model download, frontend build, release packaging, benchmarks |
| `tests/` | Automated tests |
| `docs/` | Documentation, research, ADRs, reports |
