# JARVIS OS

A private, local-first home assistant called JARVIS, built to replace Alexa on an Amazon Echo Dot (2nd Gen). You say "Jarvis", ask for something, and it answers in a British voice. Everyday requests are handled on your own computer. Claude, Anthropic's AI model, answers the rest once you add an API key (with a Claude Max plan, its monthly API credit pays for it: see [integrations](docs/guides/integrations.md#adding-the-key)).

## Status

**Version 0.1.0. It works as software; it has not been run on real hardware yet.**

| Works, with evidence | Not yet proven |
|---|---|
| The whole backend, the voice pipeline, timers, alarms, reminders, routines, the Control Centre, the terminal, plugins, signed updates with rollback, backups. 329 automated tests pass. | **Any physical Echo Dot.** No unit was available. The link to the Dot was tested against a simulated device. |
| Weather, news, Wikipedia look-ups and internet radio, against the real services | **Claude for real.** It needs your own API key, which costs money. It was tested against a simulated API. |
| Speech recognition and the wake word, with synthetic speech | **A real voice and microphone** |
| Installing on Debian 12 and in Docker (in containers) | Home Assistant, Google, Microsoft, Spotify and email with real accounts |

The [final implementation report](docs/reports/final-implementation-report.md) gives the evidence for every requirement, and says what is still missing.

## What it does

- **Voice.** The wake word "Jarvis", local speech recognition (Whisper) and a British voice (Piper). Interrupt it by saying "Jarvis" again. The microphone mute button is respected, and the light ring shows what it's doing.
- **Voice training.** A first-run "Did you say…?" mode that learns corrections and the words you use, and shows its accuracy. It never claims to retrain the speech model.
- **Without Claude or the internet:** timers, alarms, reminders, the time and date, volume, music from your own files, smart-home commands, routines, quiet mode, sums and spellings, and unit conversion (a bundled plugin you turn on).
- **With the internet:** weather (Open-Meteo), news (RSS), look-ups (Wikipedia, DuckDuckGo), internet radio and podcasts.
- **With Claude:** anything else. While JARVIS works out an answer, the light ring pulses purple and *Thinking…* appears in the Control Centre. Haiku by default; say "use Sonnet for this" or "think hard about…" to use a stronger model for one question. Conversations are temporary unless you say "remember that…". Spending is capped at US$1 a month by default.
- **Your accounts, if you link them:** Home Assistant (only the devices you allow; never locks or alarms), Google and Microsoft calendars, email (sending needs your approval), Spotify, and opening apps on your computers.
- **Control Centre.** A web dashboard on your home network: devices and rooms, voice training, AI models, integrations, routines, a restricted terminal, logs, updates, users and privacy controls.
- **Several rooms.** Many microphones and speakers; the one that heard you best answers.
- **Plugins.** Add skills without changing JARVIS; see the [plugin guide](docs/guides/plugins.md).
- **Safe by design.** Passwords and PINs for sensitive actions, encrypted credentials, five household roles, audit logs, and no shell for the AI. See [SECURITY.md](SECURITY.md).

## How it fits together

```
 Microphones, speakers, screens         The JARVIS computer       Outside services
 Echo Dot (EchoMuse)       ──┐                                  ┌── Claude (your API key)
 jarvis-device on Linux    ──┼── home network ──  jarvisd  ─────┼── weather, news, radio, Wikipedia
 Control Centre (browser)  ──┘                                  ├── Home Assistant, calendars, email
                                                                └── companion app on your computers
```

The Echo Dot's processor and memory are too small for speech recognition, so on the Dot JARVIS is the microphones, speaker, light ring and buttons, and it listens for "Jarvis" itself: no audio leaves the Dot until it hears the wake word. `jarvisd` does the thinking on another computer on your home network that's always on: a Raspberry Pi 5 is the recommended one ([guide](docs/deployment/raspberry-pi.md)), and a mini PC, a desktop or an old laptop work too. The [architecture](docs/architecture.md) explains each part.

## Getting started

On a 64-bit Debian 12, Ubuntu 22.04+ or Raspberry Pi OS computer, with a USB microphone and a speaker (to use a Bluetooth speaker or an Amazon Echo as the speaker, follow [an Echo as JARVIS's speaker](docs/guides/echo-speaker.md) instead):

```bash
git clone <repository URL> jarvis-os
```

```bash
cd jarvis-os
```

```bash
sudo deploy/install.sh --device
```

Then open the address it prints and create the owner account. The full guide is [linux-host.md](docs/deployment/linux-host.md); for a Raspberry Pi, follow [raspberry-pi.md](docs/deployment/raspberry-pi.md). There is also [Docker](docs/deployment/docker.md).

**Which Echo Dot?** Only the **2nd Gen** (RS03QR: hard plastic, buttons on top) can be used. No way is known to run other software on the **3rd Gen with Clock**, so JARVIS can't use one; see [other Echo Dots](docs/research/hardware-compatibility.md#other-echo-dots-including-the-owners-3rd-gen-with-clock) for what you can do instead. Putting JARVIS on a 2nd Gen Dot means unlocking the Dot, which can't be undone and stops Alexa working. JARVIS never does this for you. Read [echo-dot-2.md](docs/deployment/echo-dot-2.md) first, including [what to check when buying one](docs/deployment/echo-dot-2.md#buying-one), and try JARVIS with `jarvis-device` before you decide. JARVIS's link to it was re-checked against the current EchoMuse on 14 December 2026. After that stage the Dot no longer runs Amazon's software: it works as JARVIS, listening for "Jarvis" itself, while your computer does the thinking ([what the Dot becomes](docs/deployment/echo-dot-2.md#what-the-dot-becomes)).

**Any Echo can be JARVIS's speaker.** The tall Echo, the 3rd Gen with Clock or any other can play JARVIS's voice over Bluetooth, with nothing changed on it and Alexa still working. JARVIS listens through the computer's microphone. See [an Echo as JARVIS's speaker](docs/guides/echo-speaker.md) (not yet tried with a real Echo).

## Documentation

| | |
|---|---|
| [User guides](docs/guides/README.md) | The Control Centre, voice and training, devices and rooms, an Echo as JARVIS's speaker, integrations, routines, the terminal, plugins, updates and backups, troubleshooting |
| [Deployment](docs/deployment/README.md) | Installing on Linux, Docker, the Echo Dot stage |
| [Architecture](docs/architecture.md) and [decisions](docs/adr/) | How it is built, and why |
| [Research](docs/research/) | Echo Dot hardware, the operating-system foundation, speech engines, Claude access |
| [Reports](docs/reports/) | The [final implementation report](docs/reports/final-implementation-report.md), [benchmarks](docs/reports/benchmark-report.md), the [security and privacy review](docs/reports/security-privacy-review.md) |
| [Hardware acceptance checklist](docs/testing/hardware-acceptance-checklist.md) | What to check on real hardware |
| [ROADMAP.md](ROADMAP.md), [CHANGELOG.md](CHANGELOG.md), [PROGRESS.md](PROGRESS.md) | What's next, what changed, where development stands |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Setting up for development and running the tests |

## Licence

JARVIS OS is under the [MIT licence](LICENSE). The bundled wake-word model and the default Piper voice are licensed for non-commercial use only. That's fine at home, but see [licensing](docs/licensing.md) before using JARVIS for anything else.

JARVIS OS is not affiliated with or endorsed by Amazon or Anthropic. Echo, Echo Dot and Alexa are trademarks of Amazon.com, Inc. or its affiliates. Claude is a trademark of Anthropic.
