# Changelog

Every release of JARVIS OS is listed here, newest first. Versions follow [semantic versioning](https://semver.org/): before 1.0, a minor version (0.2, 0.3…) may contain breaking changes, and each one is listed under **Breaking changes** with what to do about it.

An update never needs a reinstall. Your settings, users, data and credentials are kept, and the database is migrated automatically. See [updating JARVIS](docs/guides/updates.md).

## Unreleased

### Added

- **A local AI model for everyday questions** ([ADR-0008](docs/adr/0008-local-model-for-everyday-questions.md), [guide](docs/guides/local-ai.md)). Facts, everyday help and homework are answered on the JARVIS computer by a small openly licensed model (SmolLM3-3B, Apache-2.0) run by llama.cpp: free, no account, and the question stays in the house. Factual questions are checked against a Wikipedia summary first when online. Answers are spoken sentence by sentence. It's optional: install it with `sudo deploy/install.sh --local-ai`, or `--build-arg LOCAL_AI=1` for Docker.
- **First-aid and medicine answers from the local model end with "If it's serious, call 999, or 111 for advice."** In testing, one model said to wash a burn with soap.
- **Exact sums and spelling**: "what's 23 times 17", "what's 15 percent of 80", "how do you spell necessary" are worked out by JARVIS, not by any model.
- `fetch_models.py --local-ai [MODEL]` and `--no-speech`: fetches one of four evaluated models, pinned by commit and SHA-256.
- `scripts/eval_local_ai.py`, with 81 test questions in two sets, to compare local models on your own computer. The [evaluation report](docs/reports/local-ai-evaluation.md) compares the four models: SmolLM3-3B got 154 of 162 answers right, SmolLM2-1.7B 152, Qwen3.5-2B 147 and Qwen3.5-0.8B 134.
- If the local model starts repeating itself, JARVIS stops it and keeps the answer only up to where the repetition began.
- Loading the local model doesn't count against an answer's time limit. A question asked while it's still loading waits for it, and if loading takes longer than the limit, JARVIS says "My local AI model is still loading" instead of "that took too long".
- The AI models page has a **Local model** card with its status and settings; the top bar shows *Local AI ready*.

### Changed

- **The light ring pulses purple while JARVIS is thinking** (working out an answer), and *Thinking…* appears in the Control Centre's top bar, on the device's card, in the chat box and on `jarvis-device`'s terminal. Voice training, which used purple, now pulses slowly in white. If you set your own `leds.colours`, yours are kept. Devices that declare the new `display` capability are sent the text; an Echo Dot never is.
- **Questions JARVIS can't answer with a built-in skill now go to the local model first**, if it's installed. Claude, if connected, gets big jobs (essays, letters, plans, code, "in detail", anything over about 40 words) and anything you ask it for by name ("use Sonnet for this…"). Without the local model, nothing changes. Without Claude, big jobs get "That's a bigger job than my local AI model can do well".
- "What model are you using" names the local model too.
- `ai.local.model` is a sensitive setting: changing it needs a password or PIN, because llama.cpp parses the file in native code.
- **Wikipedia look-ups check that the article is about what was asked.** JARVIS passes over a first search hit that mentions little of the question (or is a film or book of the same name) for a better one in the top three, and drops an article that mentions under half of it. Before, "what's the longest river in the UK" could read out an article about the West Midlands. The local model also gets the search passage that matched, which often holds the answer.

### Fixed

- The Control Centre's live-events connection could end with an error when it closed at the same moment an event was being sent (seen as an intermittent test failure).

## 0.1.0 (4 December 2026)

The first release. It is **not yet a stable release**: it has been tested as software, with simulated devices, against simulated Claude and account services, and live against the free internet services. It has not been run on an Echo Dot, with a real microphone, or with a real Claude API key. The [final implementation report](docs/reports/final-implementation-report.md) has the details. It becomes stable once the [hardware acceptance checklist](docs/testing/hardware-acceptance-checklist.md) passes on real hardware.

### Added

- **JARVIS Core** (`jarvisd`): configuration with a schema and environment overrides; SQLite storage with migrations; users with five roles, sessions and API tokens; encrypted credentials; approvals with a password or PIN; an audit log; rate limits; a local-network guard; a service supervisor; background tasks with honest progress; an event bus; a REST and WebSocket API; the `jarvis` command.
- **Voice**: the wake word "Jarvis" (openWakeWord); speech recognition (faster-whisper, or a Wyoming server); a British voice (Piper); voice activity detection; chimes; light-ring states; interrupting, muting and follow-up questions; per-device wake sensitivity; voice pitch and volume.
- **Voice training**: a first-run training mode with "Did you say…?"; corrections, vocabulary and accuracy on the Voice page, including the test phrases and commonly misheard words.
- **Claude**: the Anthropic SDK as the only language-model provider; a model registry (`config/models.yaml`) with discovery of new models; routing levels 1–4 with Haiku by default; tools that check permissions and need approval for sensitive actions; a monthly spending cap; temporary conversations and explicit memories; an extension interface for future Claude services (`jarvis.ai.services`).
- **Everyday features**: timers, alarms and reminders that survive restarts; weather (Open-Meteo); news (RSS); Wikipedia and DuckDuckGo look-ups, also used for simple factual questions when Claude isn't connected; internet radio, local music and podcasts; quiet mode.
- **Integrations**: Home Assistant (allow-listed devices only; locks, alarm panels and sirens always blocked); ICS, Google and Microsoft calendars; email (reading, and sending only after approval) with contacts; Spotify; the computer companion; OAuth 2 with PKCE.
- **Routines**: time, event and phrase triggers with conditions; a routine builder; the morning and bedtime routines from the brief; listing, running and switching routines on and off by voice.
- **Rooms and devices**: the Echo Link (the EchoMuse controller protocol) and the `jarvis-device` agent for any Linux computer; pairing with approval; rooms; wake-word arbitration; alerts on the right device.
- **Control Centre**: a web dashboard with eleven pages, a restricted terminal, PIN prompts for sensitive changes, and privacy controls to inspect, export and delete data.
- **Plugins**: manifests with declared permissions, an SDK, install approval, trusted sources, safe mode, and a bundled unit-converter plugin.
- **Updates and recovery**: Ed25519-signed packages; a trial period with automatic rollback; backups before every update and restore; the `jarvis-recovery` command.
- **Deployment**: `deploy/install.sh` (host, `--device`, `--device-only`, `--no-voice`), systemd units, a Docker image, optional HTTPS.
- **Documentation**: architecture, decision records, research, user guides, deployment guides, a benchmark report, a security and privacy review, a hardware acceptance checklist and the final implementation report.

### Breaking changes

None for users: this is the first release. If you ran a development build from before 4 December 2026, these changes affect you:

| Change | What to do |
|---|---|
| `POST /api/v1/data/export` is for owners and admins only, and needs `password` or `pin` in the request body | Send the password or PIN with the request. Members can no longer export the household's data. |
| Members no longer read the linked calendar and mailbox by default | The owner allows each person in Settings → Household (needs the PIN) |
| The Home Assistant allow-list and blocked domains are security settings | Change them with *Choose devices* on the Integrations page. `config set` in the terminal refuses them. |
| Email contacts have their own API (`GET` and `PUT /api/v1/integrations/email/contacts`) and a section on the Integrations page | Move any contacts you kept elsewhere into it |
| New setting `voice.initial_training` (default on): an installation that never finished voice training starts in training mode | Say "Jarvis, stop voice training", or run `config set voice.initial_training false` |
| New permission `automations.toggle`, for switching routines on and off by voice. Members and voice users have it. | Nothing, unless you give out custom permissions |
| Quiet mode (new setting `voice.quiet_until`, default 07:00): saying "goodnight" now turns it on, and so does the *Goodnight* example routine | Say "Jarvis, turn off quiet mode" when you don't want it, or remove the *quiet mode* action from your own routine |
| numpy is a base dependency, not only part of the voice extras | Nothing. The update installs it. |
| A release that failed to start and was rolled back isn't offered again on that computer | Install a newer version when one is published |

### Known issues

- Memories are stored in lower case.
- Open-Meteo can refuse requests (HTTP 429) from a busy shared IP address. JARVIS then uses its cached forecast, or says the weather service is busy.
- The Vosk recogniser and podcast feeds are untested.
