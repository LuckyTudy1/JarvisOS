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

- **Local AI model** ([ADR-0008](docs/adr/0008-local-model-for-everyday-questions.md)): everyday questions answered on the JARVIS computer by a small Apache-2.0 model through llama.cpp, with Wikipedia as a reference when online; exact sums and spellings; honesty guards for personal and future questions; a 999/111 note on first-aid answers; Claude kept for big jobs. Four models evaluated on 81 questions, 30 of them held out, with every answer marked by hand ([evaluation](docs/reports/local-ai-evaluation.md)): SmolLM3-3B, the default, got 154 of 162 right. Answers that start repeating themselves are stopped. Tested on the 4-core development machine only.
- **A purple pulsing ring and *Thinking…*** while JARVIS works out an answer, on any device's light ring, in the Control Centre and on `jarvis-device`'s terminal.

## Under development

Nothing is being changed right now. The next work is checking 0.1.0 on real hardware:

1. Part A of the [hardware acceptance checklist](docs/testing/hardware-acceptance-checklist.md): a Linux computer with a USB microphone and a speaker.
2. The installer and benchmarks on a Raspberry Pi 4 or 5 (64-bit), including the local AI model (checklist A12–A15): build time, speed, memory, and whether timers and music keep working while it thinks.
3. Claude with a real API key: answers, streaming, tool use, model discovery and cost.
4. Part B of the checklist on an Echo Dot, if its owner chooses to carry out the [Echo stage](docs/deployment/echo-dot-2.md).

When 1 passes (and 4, for Echo use), 0.1.0 or its successor becomes the first stable release.

## Planned

Roughly in order of value.

- **Plugin isolation.** Run each plugin in its own process with only the permissions its manifest declares.
- **Passphrase-protected backups**, so a copied backup doesn't give away the stored credentials.
- **Key storage outside the data folder:** the OS keyring or a TPM where available.
- **Two-factor sign-in** for the Control Centre.
- **On-device wake word on the Echo Dot.** EchoMuse can score the wake word itself, so the Dot would send audio only after "Jarvis".
- **Speaker recognition, as a convenience only.** Personal answers for whoever is talking, never a replacement for the PIN.
- **Pronunciation dictionary** for names JARVIS says wrongly (Piper phonemes), and a guided background-noise test in voice training.
- **Creating and editing routines by voice**, not just listing, running and switching them on and off.
- **Continuous integration** that runs the tests, lint, type checks and the browser test on every push, including on ARM.
- **More music and smart-home sources** as plugins: another streaming service, MQTT, Zigbee2MQTT.
- **More local models evaluated**, such as Phi-4-mini (MIT) and IBM Granite (Apache 2.0), and a bigger held-out question set, so the default model is chosen on more than 81 questions. On a Raspberry Pi 4, SmolLM2-1.7B may be the better default if SmolLM3 proves too slow.
- **Better Wikipedia article choice** for the local model. In the evaluation, a misleading article broke as many answers as a good one fixed (Mercury for "the Red Planet").
- **Better everyday help from the local model**, its weakest area: for example, a short list of checked food-safety facts (cooked rice keeps one day, not three to five) given to the model with matching questions.
- **An offline reference** for the local model (a compact Wikipedia extract), so facts are checked without the internet too.
- **Claude services** (research, coding, projects, existing chats) through `jarvis.ai.services`, if and when Anthropic offers a supported way for an app like JARVIS to use them.

## Known limitations

These come from the [security and privacy review](docs/reports/security-privacy-review.md#residual-risks) and the [final report](docs/reports/final-implementation-report.md#partly-done).

- **Not tested on real hardware:** no Echo Dot, no microphone, no ARM computer, no booted systemd.
- **Claude needs a paid API key.** No legitimate free route exists for a third-party app. The local AI model covers everyday questions for free.
- **The local AI model is sometimes confidently wrong** about details, like any small model: about one answer in twenty in the evaluation, mostly everyday help. Check anything that matters; first-aid answers point to 999 and 111.
- **The Control Centre uses plain HTTP** unless you add a certificate. HTTPS with an Echo Dot is untested.
- **Plugins aren't sandboxed.** Install only plugins you trust; installing one needs an approval.
- **Voice is not authentication.** Anyone near a microphone can use the voice-level features, including asking Claude questions up to the spending cap.
- **Memories can be repeated to anyone who asks**, because they go to Claude as context. Passwords, PINs and card numbers are refused.
- **Prompt injection is reduced, not solved.** Injected text can change what Claude says, but not what JARVIS does, because permissions and approvals are enforced in code.
- **A backup contains the key to the stored credentials**, and the key sits beside the encrypted store.
- **No two-factor sign-in.**
- **The Echo Dot platform** runs a 2016 vendor kernel, supports WPA2 only, and has no Bluetooth audio on this foundation. Its link to JARVIS is unencrypted unless HTTPS is on.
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
- **The local model's look-up rules are hand-written** (`lookup_query`, `classify`, the honesty guards in `ai/local.py`), like the intent parser. They were tuned on the 51 evaluation questions; the 30 held-out questions are the check that they generalise.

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
| Echo Dot (2nd Gen, RS03QR) | Link implemented and tested against a simulated EchoMuse device; never run on a unit | Checklist part B with an owner who chooses the Echo stage; then on-device wake word |
| Raspberry Pi 4 / 5 (64-bit) | Expected to work (Debian-family, aarch64 wheels exist for the speech engines; llama.cpp builds on ARM); not run | Install with `--local-ai`, benchmark, and record in the benchmark and evaluation reports |
| 32-bit Raspberry Pi OS | Only with `--no-voice` (no 32-bit speech-engine builds) | No plan; use the 64-bit image |
| x86_64 mini PCs and laptops | Tested in Debian 12 and Docker containers | Run on a real machine with systemd |
| USB microphones and speakers | Supported by `jarvis-device` through PortAudio; not tried | Checklist part A |
| Echo Dot (3rd Gen) with Clock (36EBT3) | **Not possible**: no USB port, a bootloader that only starts Amazon-signed software, and no published way in ([details](docs/research/hardware-compatibility.md#other-echo-dots-including-the-owners-3rd-gen-with-clock)) | None, unless a supported route is published. Use `jarvis-device` instead |
| Echo Dot (3rd Gen, 2018, D9N29T) | Not supported. Others have unlocked it by opening the case | A possible future target, if EchoMuse or a compatible daemon runs on it and someone can test |
| Other Echo models | Not supported | Only if EchoMuse supports them and someone can test |
| Other smart speakers | Not supported | Possible through the native device protocol, which any small Linux device can speak |
