# Changelog

Every release of JARVIS OS is listed here, newest first. Versions follow [semantic versioning](https://semver.org/): before 1.0, a minor version (0.2, 0.3…) may contain breaking changes, and each one is listed under **Breaking changes** with what to do about it.

An update never needs a reinstall. Your settings, users, data and credentials are kept, and the database is migrated automatically. See [updating JARVIS](docs/guides/updates.md).

## Unreleased

### Added

- **Exact sums and spelling**: "what's 23 times 17", "what's 15 percent of 80", "how do you spell necessary" are worked out by JARVIS itself, instantly and without Claude.
- The [integrations guide](docs/guides/integrations.md#adding-the-key) explains how to pay for Claude with the monthly API credit that now comes with Claude Max (and Ultra and Team) plans.
- **Any Amazon Echo as JARVIS's speaker, over Bluetooth**, with nothing changed on the Echo and Alexa still working. A new guide, [an Echo as JARVIS's speaker](docs/guides/echo-speaker.md), goes through setting JARVIS up on your computer with one, step by step. Not yet tried with a real Echo.
- `install.sh --device-desktop` runs the microphone and speaker agent in your desktop session (a systemd user service), so it can use a Bluetooth speaker. The system-wide service can't, because Bluetooth audio belongs to the logged-in person.
- **The encrypted Echo link**, so an Echo Dot 2nd Gen set up with EchoMuse's current wizard can connect at all. That wizard gives the Dot link credentials, after which it only connects over `wss://` to a server holding the EchoMuse controller's certificate. Copy that controller's `server.pem` and `server.key` into `/var/lib/jarvis/echomuse-tls/` and JARVIS listens on port 8770 (`devices.echolink_tls_port`), serving only the Echo link ([echo-dot-2.md](docs/deployment/echo-dot-2.md#4-give-jarvis-the-echomuse-controllers-certificate)). Tested with a simulated Dot that trusts only its pinned CA; not with a real one.
- When you approve a device that presented a token JARVIS didn't issue (an EchoMuse controller's), JARVIS remembers it, and refuses that device ID without it afterwards.
- [echo-dot-2.md](docs/deployment/echo-dot-2.md#buying-one) says what to check when buying a 2nd Gen Dot.
- **The Echo Dot 2nd Gen listens for "Jarvis" itself** (EchoMuse's private listening), so no audio leaves it until it hears the wake word, and then only until you stop speaking. This is now the default for a Dot whose EchoMuse firmware can do it (`oww_local_only`, current firmware). JARVIS acknowledges the wake or closes it straight away (busy, muted, or another device answered); the action button and follow-up questions use a short turn the Dot ends itself; a Dot whose wake-word files are missing answers only its button and never falls back to streaming. Settings → Security → *Where an Echo Dot listens for "Jarvis"* (`devices.echo_listening`) can make the Dot stream to JARVIS instead; a connected Dot reconnects to apply it. Tested with a simulated Dot, including over real sockets ([`tests/test_private_listening.py`](tests/test_private_listening.py)); not with a real one.
- Each device on the Devices page has a **Wake word** line saying where its wake word is heard, and whether anything is sent before it.
- [echo-dot-2.md](docs/deployment/echo-dot-2.md#what-the-dot-becomes) says what the Dot becomes after the Echo stage: Amazon's software is replaced, the Dot works as JARVIS in that room, and the JARVIS computer does the thinking.
- `jarvis-device --list-devices` lists the computer's microphones and speakers and marks the defaults. `--input-device` and `--output-device` take a number from that list as well as part of a name.
- **JARVIS on a Raspberry Pi**, as the computer that's always on: a new guide, [raspberry-pi.md](docs/deployment/raspberry-pi.md), covers what to buy, setting it up from your own computer, connecting the Echo Dot and keeping it running ([ADR-0010](docs/adr/0010-raspberry-pi-host.md)). Not run on a real Pi.
- **A watchdog restarts JARVIS if it hangs.** Under systemd (`WatchdogSec=120` in `jarvisd.service`), JARVIS sends a heartbeat from its event loop. If it stops responding for two minutes, systemd restarts it, and JARVIS first logs where every thread was stuck. It appears as the *watchdog* service.
- **Power, heat and disk warnings.** The Overview's System card shows the computer's model and temperature where it reports them. It warns when a Raspberry Pi's power supply runs short (the Pi's own under-voltage alarm), when the computer reaches 80 °C, or when the data disk is 90% full, and logs each one as it starts. It appears as the *host-health* service.
- On a Raspberry Pi the installer names the model and warns if the Pi has already run short of power or slowed down to cool off since it started.

### Changed

- **The light ring pulses purple while JARVIS is thinking** (working out an answer), and *Thinking…* appears in the Control Centre's top bar, on the device's card, in the chat box and on `jarvis-device`'s terminal. Voice training, which used purple, now pulses slowly in white. If you set your own `leds.colours`, yours are kept. Devices that declare the new `display` capability are sent the text; an Echo Dot never is.
- **Wikipedia look-ups check that the article is about what was asked.** JARVIS passes over a first search hit that mentions little of the question (or is a film or book of the same name) for a better one in the top three, and drops an article that mentions under half of it. Before, "what's the longest river in the UK" could read out an article about the West Midlands.
- Questions *about* weather words ("what temperature should a fridge be", "why does it rain") are no longer answered with the forecast; they go to Claude.
- When Claude's API credit runs out, JARVIS says "The Claude API account has no remaining credit" (now tested with Anthropic's own error message).

### Fixed

- The Echo link was re-checked against EchoMuse as of 14 December 2026 (`45263e3`). The one change to its wire contract since `044c34f`, the optional `playback_started` message, is ignored by JARVIS, and now tested.
- JARVIS sent `owwOnDevice` to an Echo Dot as `true`; EchoMuse expects the text `"on"`. The Dot reads the whole settings message into typed fields, so it would have ignored every setting in it. This only happened with the wake engine set to `device`.
- Changing the wake word's sensitivity, frames in a row or model on the Voice page now reaches Echo Dots that hear the wake word themselves, not only a per-device change.
- An Echo Dot whose own wake sound was switched on during EchoMuse's setup would have chimed as well as JARVIS. JARVIS now switches the Dot's own wake sound off, so you hear one chime.
- `jarvis-device --output-device 3` (or `--input-device`) looked for a device with "3" in its name instead of device number 3. A device that can't be opened now stops the agent with a message saying which one and how to list them, instead of a traceback.
- `jarvis-device` on the same computer as JARVIS now finds it even when mDNS doesn't work (a firewall, or no multicast).
- The installer stopped on Ubuntu 22.04, which was listed as supported, because its `python3` is 3.10. It now uses Python 3.11 or newer installed alongside (`sudo apt install python3.11 python3.11-venv`), and says so when there isn't one.
- The Control Centre's live-events connection could end with an error when it closed at the same moment an event was being sent (seen as an intermittent test failure).
- A speech model download that fails part-way no longer leaves a partial file behind.
- An alarm, timer or reminder that the clock jumped past rang as soon as the clock caught up, hours late. That happens on a Raspberry Pi after a power cut: it has no battery-backed clock, so it starts with an old time and corrects it from the internet. Anything more than five minutes overdue is now reported as missed and said straight away on a connected device ("While I was offline, I missed an alarm at 7 am"), as after a restart.
- If JARVIS started before the computer had a network address, it never announced itself on the network (mDNS), so the Echo Dot couldn't find it until JARVIS was restarted. After a power cut a Raspberry Pi usually starts before the router, so this would have happened often. A new address from the router later was also never announced, and a network error while announcing counted as a crash, so a few of them stopped mDNS until a restart. JARVIS now checks the computer's addresses every 30 seconds and announces itself again whenever they appear or change.
- Each time JARVIS loaded its speech recognition (Whisper), it asked huggingface.co about the model, although the model was already on disk and the privacy review says speech models are fetched only at install time. If that connection was cut off without a reply, or failed at a proxy, speech recognition didn't load at all. A downloaded model is now used without going online; only a model that isn't there yet is downloaded.
- JARVIS stopped answering for about a second while it started (measured on a PC; longer on a slower computer such as a Raspberry Pi), while it loaded the Claude library. It now loads it in the background.
- On a Linux computer without `/sys/class/power_supply`, the companion couldn't answer "how much memory is my computer using?": reading the battery failed and took the whole answer with it. It now leaves the battery out.
- The installer accepted 32-bit Raspberry Pi OS on a Pi 4 or 5, because its kernel is 64-bit, and then failed part-way through installing the speech engines. It now checks the system's own architecture and stops at the start, saying to use the 64-bit image.
- Settings, saved credentials and the update state weren't flushed to disk before replacing the old file, so a power cut at the wrong moment could leave one empty. For credentials, JARVIS would then have forgotten every saved key. They are now written to disk first.
- The installer now installs `curl`, which it uses to wait for JARVIS to start. A minimal Debian has none, and the installer then wrongly reported that JARVIS hadn't started.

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
