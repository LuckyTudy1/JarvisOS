# Roadmap

What's done, what's next, and what's known to be weak. The evidence for "done" is in the [final implementation report](docs/reports/final-implementation-report.md). Changes by release are in [CHANGELOG.md](CHANGELOG.md).

## Completed (0.1.0)

Everything here is implemented and covered by automated tests. "Live" means it was also run against the real service or as real processes; nothing has been run on an Echo Dot.

- **Core:** configuration with a schema, SQLite storage with migrations, users and five roles, encrypted credentials, approvals with a password or PIN, an audit log, rate limits, a local-network guard, a service supervisor, background tasks with honest progress, an event bus, a REST and WebSocket API, the `jarvis` command.
- **Voice:** openWakeWord, faster-whisper and Piper on the host; Wyoming servers; voice activity detection; chimes; the light-ring states; interruption, mute and follow-up; first-run voice training with corrections, vocabulary and accuracy; quiet mode. Live with synthetic speech.
- **Claude:** one provider (Anthropic's SDK), a model registry in YAML with discovery of new models, routing levels 1–4 with Haiku by default, tools that check permissions and need approval for sensitive actions, a monthly spending cap, temporary conversations, explicit memories. Tested against a simulated API.
- **Everyday features:** timers, alarms and reminders that survive restarts; weather (live); news (live); Wikipedia and DuckDuckGo look-ups (live); internet radio (live), local music and podcasts; unit conversion (bundled plugin).
- **Integrations:** Home Assistant with an allow-list and blocked safety domains; ICS, Google and Microsoft calendars; IMAP and SMTP email with approval before sending; Spotify; the computer companion; OAuth with PKCE.
- **Routines and rooms:** time, event and phrase triggers, conditions, a routine builder, the brief's morning and bedtime routines; device pairing and approval, rooms, wake-word arbitration, per-device sensitivity, alerts on the right device.
- **Control Centre:** eleven pages, a restricted terminal, PIN prompts, privacy controls (inspect, export, delete). Live in Chromium.
- **Extensibility and updates:** plugins with a manifest, permissions and an SDK; signed update packages with a trial period, automatic rollback and backups; the recovery command; an extension interface for future Claude services. Updates live with real processes.
- **Deployment:** an installer for Debian-family Linux (host, device-only, no-voice), systemd units, a Docker image. Tested in containers.
- **Documents:** architecture, decisions, research, user guides, deployment guides, benchmarks, a security and privacy review, a hardware acceptance checklist.

## Completed since 0.1.0 (unreleased)

- **A purple pulsing ring and *Thinking…*** while JARVIS works out an answer, on any device's light ring, in the Control Centre and on `jarvis-device`'s terminal.
- **Exact sums and spellings**, worked out by JARVIS without Claude.
- **Wikipedia look-ups that check the article is about the question.**
- **The Echo Dot 2nd Gen listens for "Jarvis" itself** and sends nothing until it hears it (EchoMuse's private listening), with the action button and follow-ups as short turns, and a button-only fallback that never streams. Tested against a simulated Dot only.
- **The encrypted Echo link**, so a Dot set up with EchoMuse's current wizard can connect, and **any Echo as JARVIS's speaker over Bluetooth**, with Alexa left on it.
- **JARVIS on a Raspberry Pi that keeps itself running** ([guide](docs/deployment/raspberry-pi.md), [ADR-0010](docs/adr/0010-raspberry-pi-host.md)): a watchdog that restarts a hung JARVIS, power, heat and disk warnings on the Overview, alarms that a power cut's clock jump would have rung hours late reported as missed instead, mDNS that recovers when the Pi starts before the router, speech models loaded without going online, settings and credentials written safely, and an installer that catches 32-bit Raspberry Pi OS. Installed and tested on emulated 64-bit ARM; not run on a real Pi.
- A local AI model for everyday questions was added and then removed at the owner's request, before release: JARVIS is Claude-only again ([ADR-0008](docs/adr/0008-local-model-for-everyday-questions.md), [ADR-0009](docs/adr/0009-claude-only-again.md)).

## Under development

Nothing is being changed right now. The next work is checking JARVIS for real:

1. Claude with the owner's API key, paid for by their Claude Max plan's monthly API credit: answers, streaming, tool use, model discovery and cost.
2. Part A of the [hardware acceptance checklist](docs/testing/hardware-acceptance-checklist.md): the owner's own Linux computer with a microphone, and their tall Echo or Echo Dot with Clock as its speaker over Bluetooth ([guide](docs/guides/echo-speaker.md)). Alexa stays on the Echo.
3. Part C of the checklist on a Raspberry Pi 5, set up with [the Pi guide](docs/deployment/raspberry-pi.md), as the always-on JARVIS computer: speed, power and heat, crash, hang and power-cut recovery, and a week's soak.
4. Part B of the checklist on an Echo Dot 2nd Gen, if the owner gets one and chooses to carry out the [Echo stage](docs/deployment/echo-dot-2.md). Their own Dot is a 3rd Gen with Clock, which can't be used.

When 2 passes (and 3 for a Pi, 4 for an Echo Dot), 0.1.0 or its successor becomes the first stable release.

## Planned

Roughly in order of value.

- **Plugin isolation.** Run each plugin in its own process with only the permissions its manifest declares.
- **Passphrase-protected backups**, so a copied backup doesn't give away the stored credentials.
- **Key storage outside the data folder:** the OS keyring or a TPM where available.
- **Two-factor sign-in** for the Control Centre.
- **Speaker recognition, as a convenience only.** Personal answers for whoever is talking, never a replacement for the PIN.
- **Pronunciation dictionary** for names JARVIS says wrongly (Piper phonemes), and a guided background-noise test in voice training.
- **Creating and editing routines by voice**, not just listing, running and switching them on and off.
- **Continuous integration** that runs the tests, lint, type checks and the browser test on every push, including on ARM.
- **More music and smart-home sources** as plugins: another streaming service, MQTT, Zigbee2MQTT.
- **Claude services** (research, coding, projects, existing chats) through `jarvis.ai.services`, if and when Anthropic offers a supported way for an app like JARVIS to use them.

## Known limitations

These come from the [security and privacy review](docs/reports/security-privacy-review.md#residual-risks) and the [final report](docs/reports/final-implementation-report.md#partly-done).

- **Not tested on real hardware:** no Echo Dot, no microphone, no Raspberry Pi, no booted systemd.
- **Claude needs an API key with credit.** A Claude Max, Ultra or Team plan now includes monthly API credit ([ADR-0009](docs/adr/0009-claude-only-again.md)); otherwise the API is paid for separately.
- **The Control Centre uses plain HTTP** unless you add a certificate. HTTPS with an Echo Dot is untested.
- **Plugins aren't sandboxed.** Install only plugins you trust; installing one needs an approval.
- **Voice is not authentication.** Anyone near a microphone can use the voice-level features, including asking Claude questions up to the spending cap.
- **Memories can be repeated to anyone who asks**, because they go to Claude as context. Passwords, PINs and card numbers are refused.
- **Prompt injection is reduced, not solved.** Injected text can change what Claude says, but not what JARVIS does, because permissions and approvals are enforced in code.
- **A backup contains the key to the stored credentials**, and the key sits beside the encrypted store.
- **No two-factor sign-in.**
- **The Echo Dot platform** runs a 2016 vendor kernel, supports WPA2 only, and has no Bluetooth audio on this foundation. Its link to JARVIS is encrypted when upstream's setup gave it credentials and JARVIS has the EchoMuse controller's certificate ([step 4](docs/deployment/echo-dot-2.md#4-give-jarvis-the-echomuse-controllers-certificate)); otherwise it's plain `ws://`.
- **Wyoming speech servers have no authentication.** Use them only on a network you trust.
- **Companion traffic is signed but not encrypted.**
- **Mail sign-in grants more than JARVIS uses** (Google and Microsoft mailbox-wide permissions).
- **The speech model is never retrained.** Training improves recognition with corrections and vocabulary only.
- **Two bundled models are non-commercial** (the wake word and the default voice).

## Technical debt

- **Rate limits live in memory** and reset when jarvisd restarts.
- **Untested code:** the Vosk recogniser and podcast feeds have no tests.
- **Memories are stored in lower case**, so they read back that way.
- **The intent parser is hand-written rules** (`nlu/parser.py`). It is fast and predictable, but every new phrasing is a new rule. A small grammar or phrase table would scale better.
- **The Control Centre's built files are committed** (`backend/jarvis/static`), so a Python-only install needs no Node. They must be rebuilt with `scripts/build_frontend.sh` whenever the frontend changes.
- **The live-event history is in memory** (the last 500 events) and is lost on restart. That's deliberate for privacy, but it limits troubleshooting.
- **No continuous integration.** The tests are run by hand.

## Potential improvements

- Faster replies: stream recognition while you're still speaking, and start speaking Claude's answer sooner.
- Lower memory: load the speech engines only when a device is connected; `tiny.en` by default on small computers.
- Echo cancellation on `jarvis-device`, so it can hear "Jarvis" over its own music.
- A Control Centre view of energy and network use per device.
- Per-person Claude spending limits.
- Translations of the Control Centre, for households where not everyone reads English.

## Hardware compatibility plans

| Hardware | Today | Plan |
|---|---|---|
| Echo Dot (2nd Gen, RS03QR) | Link, encrypted link and on-Dot wake word implemented and tested against a simulated EchoMuse device; never run on a unit | Checklist part B with an owner who chooses the Echo stage |
| Raspberry Pi 5 / 4 (64-bit) | **The recommended always-on JARVIS computer** ([ADR-0010](docs/adr/0010-raspberry-pi-host.md), [guide](docs/deployment/raspberry-pi.md)). The installer and service have Pi-specific checks and tests. Installed, started and tested on emulated 64-bit ARM (Debian 12 and 13 under QEMU); not run on a real Pi | Checklist part C on a Pi 5, and its speed in the benchmark report |
| Echo Dot (3rd Gen) with Clock (36EBT3) | **Not possible**: no USB port, a bootloader that only starts Amazon-signed software, and no published way in ([details](docs/research/hardware-compatibility.md#other-echo-dots-including-the-owners-3rd-gen-with-clock)) | None, unless a supported route is published. Use `jarvis-device` instead, with the Dot as a [Bluetooth speaker](docs/guides/echo-speaker.md) if you like |
| Echo (1st Gen, the tall one) | **Not supported**: Amazon locks its software, and the project doesn't get round a device's protections or modify its hardware | Bluetooth speaker only ([guide](docs/guides/echo-speaker.md)), not yet tried |
| Echo Dot (3rd Gen, 2018, D9N29T) | Not supported. Others have unlocked it by opening the case | A possible future target, if EchoMuse or a compatible daemon runs on it and someone can test |
| 32-bit Raspberry Pi OS | Only with `--no-voice` (no 32-bit speech-engine builds). The installer stops on it, even under the 64-bit kernel a Pi 4 or 5 runs | No plan; use the 64-bit image |
| x86_64 mini PCs and laptops | Tested in Debian 12 and Docker containers | Run on a real machine with systemd |
| USB microphones and speakers | Supported by `jarvis-device` through PortAudio; not tried | Checklist part A |
| Other Echo models | Not supported | Only if EchoMuse supports them and someone can test |
| Other smart speakers | Not supported | Possible through the native device protocol, which any small Linux device can speak |
