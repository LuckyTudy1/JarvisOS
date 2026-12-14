# Final implementation report

| | |
|---|---|
| Version | JARVIS OS 0.1.0 |
| Date | 4 December 2026 |
| Written by | The development process itself, from its own test runs and records. Not an independent assessment. |
| Covers | The whole project brief, phases 0–10, section 36 (deliverables) and section 37 (acceptance criteria) |

## Summary

JARVIS OS is built and works as software. It runs on an ordinary Linux computer, which does the heavy processing. Microphones and speakers connect to it over the home network: an Echo Dot running the EchoMuse firmware, or the `jarvis-device` agent on any Linux machine. Every part the brief asks for has been written. Most parts are covered by automated tests, and the pieces that use the internet have been run against the real services.

Three things stop it being a finished product:

1. **It has never run on an Echo Dot.** No physical Echo Dot was available during development. The connection to the Dot was tested only against a simulated device that follows the EchoMuse protocol. Getting a Dot to run without Alexa needs an unlocking step that only the device's owner may choose to carry out ([echo-dot-2.md](../deployment/echo-dot-2.md)). It has not been carried out. The owner's own Dot has since turned out to be a 3rd Gen with Clock, for which no way to run other software is known ([details](../research/hardware-compatibility.md#other-echo-dots-including-the-owners-3rd-gen-with-clock)).
2. **Claude has never been called for real.** JARVIS needs an Anthropic API key, which costs money; there was no legitimate free route at 0.1.0 ([claude-access.md](../research/claude-access.md)). Since then, Claude Max plans have come with monthly API credit, and the owner has Max ([below](#since-010)). Everything about Claude was tested against a simulated API. Without a key, JARVIS answers everyday requests itself, looks up simple factual questions on Wikipedia, and says plainly that it can't answer anything else.
3. **It has never heard a real voice.** No microphone was attached to the development computer. Speech recognition and the wake word were tested with synthetic speech made by the speech synthesiser.

So 0.1.0 is ready to try on a Linux computer with a USB microphone and a speaker. **It is not a stable release.** The brief's last step, "prepare the first stable release", should wait until at least part A of the [hardware acceptance checklist](../testing/hardware-acceptance-checklist.md) passes on real hardware.

## Since 0.1.0

Changes made after 0.1.0 at the owner's request, listed under *Unreleased* in the [changelog](../../CHANGELOG.md):

- **Claude only, as at 0.1.0.** A local AI model for everyday questions was added on 4 December 2026 ([ADR-0008](../adr/0008-local-model-for-everyday-questions.md)) and removed on 14 December, before release, when the owner got Claude Max: its US$100 of monthly API credit pays for Claude ([ADR-0009](../adr/0009-claude-only-again.md)). The criterion "Claude is the only language model provider" is met again. A config file that still has the local model's settings keeps loading: Test (`test_retired_settings_are_ignored`). The out-of-credit message: Test (`test_error_translation`, with Anthropic's own error text).
- **Exact sums and spellings**, answered by JARVIS without Claude: Test (`tests/test_exact_answers.py`).
- **A purple pulsing ring and *Thinking…*** while JARVIS works out an answer, on the light ring of any device, in the Control Centre and on `jarvis-device`'s terminal. Test (`test_led_states_map_to_echomuse`, `test_pipeline_wake_to_reply`, `test_connection_frames_and_messages`), Sim (`test_end_to_end_voice_turn_over_the_wire`, with the real `jarvis-device` agent).
- **Any Echo as JARVIS's speaker over Bluetooth**, with nothing changed on the Echo ([guide](../guides/echo-speaker.md)): `install.sh --device-desktop` runs `jarvis-device` in the desktop session, where Bluetooth audio lives; `jarvis-device --list-devices`; device numbers for `--input-device`/`--output-device`; a clear message when a device can't be opened; finding JARVIS on the same computer without mDNS. Test (`tests/test_device_audio.py`); the installer with `--dry-run`; the user service with `systemd-analyze --user verify`. **Not tried with a real Echo, Bluetooth speaker or microphone.**
- **The Echo Dot 2nd Gen, re-checked against EchoMuse `45263e3`** (14 December 2026). Its one wire-contract change since `044c34f` (the optional `playback_started` message) is ignored. A real gap was found and closed: upstream's setup wizard gives the Dot link credentials, after which it dials only `wss://` to a server with the EchoMuse controller's certificate. JARVIS now serves an encrypted Echo link with that certificate, copied by the owner, and remembers an approved Dot's token. Test (`tests/test_echolink_tls.py`, dialling as such a Dot would: pinned CA, name `echomuse-controller`, `X-EM-Token`; `test_a_token_from_another_controller_is_remembered_once_approved`). **No real Dot.**
- **The Echo Dot listens for "Jarvis" itself** (EchoMuse's private listening, `docs/listening.md` at `45263e3`), at the owner's request that the Dot replace Amazon's software rather than act as a connector. No audio leaves the Dot until it hears the wake word. JARVIS announces `listen_session`, pushes the wake-word settings, starts nothing until the Dot reports `local`, acknowledges or closes each wake, routes session audio by number (holding audio that arrives before its wake, dropping stragglers), and uses bounded turns for the button and follow-ups; a Dot that reports `degraded` is button-only and never streams. While checking this, a real bug was found and fixed: JARVIS sent `owwOnDevice` as `true` where EchoMuse expects `"on"`, which would have made the Dot drop the whole settings message (only with the wake engine set to `device`). Test and Sim (`tests/test_private_listening.py`, including a wake over real WebSockets). **No real Dot.**
- **JARVIS on a Raspberry Pi that keeps itself running**, after the owner asked for the JARVIS computer to be a Pi ([ADR-0010](../adr/0010-raspberry-pi-host.md), [guide](../deployment/raspberry-pi.md)). A systemd watchdog restarts a JARVIS that hangs (Test: `tests/test_watchdog.py`, including a real jarvisd process feeding a stand-in for systemd's notify socket). Power, heat and disk checks appear on the Overview (Test: `tests/test_host_health.py`, against a pretend Pi's `/proc` and `/sys`). The installer refuses a 32-bit system even under a 64-bit kernel (Test: `tests/test_installer.py`). Settings, credentials and update state are flushed to disk before replacing. A real bug was fixed: an alarm a Pi's clock jumps past after a power cut rang hours late, and is now reported missed and announced (Test: `test_clock_jump_reports_missed_instead_of_ringing_hours_late`, `test_missed_after_a_clock_jump_is_announced_on_a_connected_device`). Installed and run on **emulated** 64-bit ARM (Debian 12 and 13 under QEMU): the installer finished, JARVIS started as its service account, all four speech engines worked on one phrase, and the whole test suite passed (335 on each, with QEMU imitating a Pi 5's processor, and a Pi 4's for Debian 13). That found real problems, now fixed: mDNS never announced a JARVIS that started before the computer had an address, so the Dot couldn't find it until a restart (Test: `tests/test_discovery.py`, and checked with real zeroconf); loading Whisper asked huggingface.co about the model on every start and failed if that connection was cut off (Test: `test_whisper_uses_the_model_on_disk_without_going_online`, and checked against a recording proxy); importing the Claude SDK held up start-up; the companion's status answer failed without a battery folder. Emulation says nothing about speed, heat, power or mDNS. **No real Pi.**
- **Checks on 14 December 2026**, after the Raspberry Pi work: 336 tests passed (282 before the Bluetooth-speaker and Echo Dot 2 work, 298 before private listening, 312 before the Raspberry Pi work); the browser test passed all 20 steps, including that Echo Dots listen privately by default and that changing it needs the PIN; ruff and tsc were clean; pip-audit and npm audit found no known vulnerabilities, and bandit found nothing of high severity.
- **The owner's Echo Dot is a 3rd Gen with Clock**, and their other Echo a tall 1st Gen. Neither can run JARVIS; both can be its Bluetooth speaker. See [other Echo Dots](../research/hardware-compatibility.md#other-echo-dots-including-the-owners-3rd-gen-with-clock).

## How to read the evidence

Every claim in this report carries one or more of these labels.

| Label | Meaning |
|---|---|
| **Test** | An automated test in `tests/` or the browser test `frontend/e2e/smoke.mjs`. Outside services (Claude, Home Assistant, Google, Microsoft, Spotify, mail servers) are replaced by stand-ins that answer the way their documentation says they do. Audio is in memory. |
| **Sim** | A simulated device that follows the EchoMuse wire protocol, or the real `jarvis-device` agent with silent or in-memory audio, linked over WebSocket to a real `jarvisd`. |
| **Live** | A real `jarvisd` process, or a real install, update or container, in the development environment, talking to real internet services where the feature needs them. The development environment is a 4-core x86_64 virtual machine with no systemd, no microphone and no speaker. |
| **Echo** | Run on a physical Echo Dot. **Nothing has this label.** |

The brief says: "Do not mark a requirement as completed unless there is sufficient evidence that it works." In the tables below, **Met** means the evidence shown is enough for the software, and the hardware column says what is still unproven.

## Test results

Run on 4 December 2026 for 0.1.0. Results for the later changes are under [Since 0.1.0](#since-010).

| Check | Result |
|---|---|
| `pytest` (16 test files) | **242 passed**, 0 failed, 0 skipped, 1 deselected (the network test, run separately) |
| Network test, `pytest -m network` (live Open-Meteo forecast) | Passed on 4 December 2026 at 00:04. It can fail when Open-Meteo's daily limit is hit for a shared IP address, as happened during development; see [Known issues](#known-issues). |
| Real speech engines, `test_real_engines_loopback` | Ran and passed (Piper → openWakeWord → Whisper, synthetic speech). It skips when the models aren't downloaded. |
| Browser test of the Control Centre (`scripts/build_frontend.sh --test`, Chromium against a real jarvisd) | **20 of 20 steps** passed (this said 21 until 14 December 2026: a miscount; the test has always had 20): first-run setup, all 11 pages, the terminal, PIN prompts, a plugin, a member's permissions, devices, contacts, sign-out |
| `ruff` (Python lint) | No problems |
| `tsc --noEmit` (TypeScript) | No errors |
| `scripts/security_check.sh` (3 December) | pip-audit: no known vulnerabilities. npm audit: 0. bandit: 0 high, 10 medium (each reviewed and explained), 31 low. Details in the [security review](security-privacy-review.md#tool-results). |

What the stand-ins cover, and what they leave unproven:

| Outside service | In the tests | Never done for real |
|---|---|---|
| Claude | A scripted provider, and a fake of the Anthropic SDK's streaming interface (text, tool calls, refusals, truncation) | Any real API call, real latency, real cost |
| Home Assistant | A fake REST API | Any real Home Assistant |
| Google and Microsoft calendars, OAuth | Fake token and calendar responses; real PKCE and state handling | Signing in to a real account |
| Email | The IMAP fetch and SMTP send functions are replaced | Connecting to any mail server |
| Spotify | A fake Web API | Real playback (it needs Spotify Premium) |
| Computer companion | The real companion server on loopback, with app launching stubbed | Opening an app on a real desktop |
| EchoMuse (Echo Dot) | A simulated device and the real `jarvis-device` agent | Any Echo Dot |

## Live checks

All in the development environment described above.

| When | What | Result |
|---|---|---|
| 3 Dec 2026 | jarvisd with the real speech engines: `voice test` loop-back (Piper speaks, openWakeWord hears "Jarvis", Whisper transcribes) | 0% word error rate on two phrases; recognition about 0.5 s |
| 3 Dec, 16:51 | Weather (Open-Meteo), technology headlines (BBC RSS), a Wikipedia summary, a Radio Browser look-up, and BBC Radio 4's HLS stream decoded by ffmpeg and sent to a simulated device | All worked. One Open-Meteo request got HTTP 429 and JARVIS said so clearly. |
| 3 Dec | `deploy/install.sh` on a clean Debian 12 container | Finished; jarvisd ran from `/opt/jarvis` as the `jarvis` user. Found the world-writable virtual environment under `umask 0000`, now fixed. |
| 3 Dec | The systemd units | `systemd-analyze verify` passed. They have not been run under a booted systemd. |
| 3 Dec | `install.sh --device-only` in a Debian 12 container, then `jarvis-device` (silent audio) linked to a real jarvisd | The device appeared as pending, and the agent stayed running with no terminal |
| 3 Dec | Docker image with the speech engines | Setup, the bundled plugin, the model list, a local question, the speech-model download and hash checks, voice loop-back (0% WER), and a restart that kept the data |
| 3 Dec | Benchmarks | See the [benchmark report](benchmark-report.md) |
| 3 Dec, 23:45–23:52 | A signed update from 0.1.0 to 0.1.1, then to a deliberately broken 0.1.2, with real processes | 0.1.1 installed and kept everything. The broken 0.1.2 was rolled back automatically. The run found four problems, now fixed. See [updates.md](../guides/updates.md#what-has-been-tested). |
| 4 Dec, 00:04 | Weather for Manchester and London, BBC technology headlines | Correct answers from the live services |
| 4 Dec, 00:05 | "Who was Ada Lovelace?" with no Claude key | Answered from Wikipedia in 0.8 s |
| 4 Dec, 00:13 | Docker image built without the speech engines | Started, said which engines were missing, completed setup and set a timer |

## Deliverables (brief section 36)

| # | Deliverable | Status | Evidence and limits |
|---|---|---|---|
| 1 | Complete source code | **Delivered** | This repository. About 18,500 lines of Python in the application, 5,900 of TypeScript and 4,100 of tests. |
| 2 | A verified OS foundation for the target hardware, where available | **Chosen and documented; not verified on hardware** | emOS with the EchoMuse daemon on the Dot ([foundation comparison](../research/foundation-comparison.md), [ADR-0001](../adr/0001-device-foundation.md)); Debian 12 or 64-bit Raspberry Pi OS on the host. "Verified" here means from upstream sources and code only. |
| 3 | Deployment packages for the Echo Dot 2 | **Host side delivered; Echo stage not performed** | The Dot runs upstream emOS and EchoMuse; JARVIS doesn't flash it. JARVIS ships the installer (`--device`, `--device-only`, `--no-voice`), systemd units, a Docker image and signed update packages. The Echo stage is a documented plan for the owner ([echo-dot-2.md](../deployment/echo-dot-2.md)). |
| 4 | A fully functioning backend | **Delivered** | Test, Live |
| 5 | A functioning voice assistant | **Works with synthetic speech; never heard a real voice** | Test (`test_pipeline_wake_to_reply`, `test_real_engines_loopback`), Sim (`test_end_to_end_voice_turn_over_the_wire`) |
| 6 | Initial speech recognition training | **Delivered, with gaps** | Test (`test_training_dialogue`, `test_a_new_installation_starts_in_voice_training`, `test_training_corrections_and_stats`, `test_training_api`). Gaps under [Partly done](#partly-done). |
| 7 | Wake word detection | **Works with synthetic speech** | Stock openWakeWord `hey_jarvis` model. It fires on "Jarvis" alone (score 0.997; 5 of 5 synthetic detections). Sensitivity can be set per device. On an Echo Dot the Dot scores it itself, with the same stock model, and JARVIS handles its wakes (Sim, `tests/test_private_listening.py`; the Dot's own scoring is upstream's and unmeasured here). False wakes per hour in a real room: not measured. |
| 8 | Speech recognition and synthesis | **Delivered** | faster-whisper and Piper: Test, Live (synthetic speech), benchmarked. The Wyoming client: Test. The Vosk recogniser is written but **untested**. |
| 9 | Claude interface and model router | **Implemented; simulated API only** | Test (`test_routing_levels`, `test_registry_aliases`, `test_registry_discovers_new_models`, `test_claude_provider_streams_and_runs_tools`, `test_claude_routing_and_model_commands`). Needs the owner's API key. |
| 10 | Temporary conversations | **Delivered** | Test (`test_conversations_are_temporary`, `test_forget_conversation_and_memories`) |
| 11 | Web Control Centre | **Delivered** | Live (20-step browser test against a real jarvisd) |
| 12 | Interactive terminal | **Delivered** | Test (`test_terminal_core_commands`, `test_terminal_feature_commands`, `test_terminal_refuses_security_settings`), Live (browser test) |
| 13 | Working external integrations | **Partly proven** | Live: weather, news, Wikipedia and DuckDuckGo look-ups, internet radio. Test only: Home Assistant, Google and Microsoft calendars, ICS calendars, email, Spotify, the computer companion. Podcast feeds: written but **untested**. |
| 14 | Scheduling and automation engine | **Delivered** | Test (`test_timers_alarms_and_reminders_survive_a_restart`, `test_time_triggers`, `test_event_trigger_and_conditions`, `test_bedtime_routine_from_the_brief`), Live (a timer kept its due time through an update) |
| 15 | Multi-room management | **Delivered in simulation** | Test, Sim (`test_wake_arbitration_picks_loudest`, `test_ha_lights_from_a_device_mean_the_lights_in_its_room`, `test_each_device_can_have_its_own_wake_sensitivity`). Never run with two real devices. |
| 16 | Plugin system | **Delivered** | Test (`test_bundled_example_plugin`, `test_crashing_and_slow_plugins_are_disabled`, `test_untrusted_folder_needs_install_approval`), Live (browser test). Plugins aren't sandboxed. |
| 17 | Software updates | **Delivered** | Test, Live (real processes, no systemd) |
| 18 | Backup and recovery | **Delivered** | Test (`test_backup_and_restore`, `test_staged_restore_applies_at_next_start`, `test_recovery_cli`), Live (rollback restored a backup) |
| 19 | Technical documentation | **Delivered** | [Architecture](../architecture.md), [ADRs](../adr/), [guides](../guides/README.md), [deployment](../deployment/README.md), [research](../research/), [licensing](../licensing.md) |
| 20 | Automated tests and their results | **Delivered** | [Test results](#test-results) above |
| 21 | Hardware compatibility report | **Delivered** | [hardware-compatibility.md](../research/hardware-compatibility.md). Based on upstream sources; nothing is real-device validated. |
| 22 | Performance benchmark report | **Delivered** | [benchmark-report.md](benchmark-report.md). Measured on the development machine only, not on ARM or the Dot. |
| 23 | Security and privacy review | **Delivered** | [security-privacy-review.md](security-privacy-review.md). Not an independent audit. |
| 24 | Future development roadmap | **Delivered** | [ROADMAP.md](../../ROADMAP.md) |
| 25 | Deployment and installation process | **Delivered** | [linux-host.md](../deployment/linux-host.md), [docker.md](../deployment/docker.md), [echo-dot-2.md](../deployment/echo-dot-2.md). Tested in containers, not on a Raspberry Pi. |

## Acceptance criteria (brief section 37)

| Criterion | Status | Evidence | Not yet proven |
|---|---|---|---|
| The Echo Dot operates independently of Alexa | **Not demonstrated** | The JARVIS side of the link: Sim (`test_pairing_approval_then_link`, `test_end_to_end_voice_turn_over_the_wire`) | Everything on a real Dot. It needs the owner's unlock stage. |
| JARVIS starts automatically when powered on | **Implemented, not observed at boot** | The installer enables the systemd units, which pass `systemd-analyze verify`. The agent runs without a terminal (`test_device_agent_keeps_running_without_a_terminal`). | A boot under real systemd. Whether the EchoMuse daemon finds JARVIS at boot. |
| Responds to the wake word "Jarvis" | **Met with synthetic speech** | Test (`test_real_engines_loopback`), Live (loop-back) | A real voice, distance, background noise, false wakes |
| Microphone and speaker operate reliably | **Not demonstrated** | Sim: audio frames arrive with no gaps and replies play (`test_end_to_end_voice_turn_over_the_wire`) | Any real microphone or speaker |
| The LED ring reflects the assistant's state | **Met in simulation** | Test (`test_led_states_map_to_echomuse`, `test_agent_led_description_and_mixing`) | The Dot's real ring |
| The physical mute button is respected | **Met in simulation** | Test (`test_mute_buttons_and_interrupt`: the wake word is ignored while muted) | The Dot's button. Whether it cuts the microphones electrically is unverified upstream. |
| Voice training works as specified | **Met in software, with gaps** | Test (`test_training_dialogue`, `test_a_new_installation_starts_in_voice_training`) | A real voice. See [Partly done](#partly-done). |
| Training can be completed and revisited | **Met** | Test (`test_training_dialogue` starts, stops and restarts training; `test_a_new_installation_starts_in_voice_training`) | |
| Ordinary commands need no repeated confirmations | **Met** | Test (`test_low_confidence_asks_for_confirmation`: JARVIS asks only below a confidence threshold) | Real recognition confidence values |
| Basic voice commands work without Claude | **Met** | Test (33 phrases from the brief in `test_brief_phrases`; `test_without_claude_is_honest`), Live (100 of 100 benchmark requests handled locally) | |
| Claude is the only language model provider | **Met** | Code: one provider (`ai/providers/claude.py`) and one LLM dependency (`anthropic`); [ADR-0004](../adr/0004-claude-only-llm.md). A local model was added after 0.1.0 and removed before release ([ADR-0009](../adr/0009-claude-only-again.md)) | |
| Claude models selectable once connected | **Implemented; simulated API only** | Test (`test_routing_levels`, `test_registry_discovers_new_models`, `test_change_default_model_needs_confirmation`) | A real API key |
| Haiku is the default model | **Met** | Default `latest:haiku`; `test_routing_levels` checks it | |
| Temporary conversations leave no unnecessary history | **Met** | Test (`test_conversations_are_temporary`) | |
| Alarms and timers survive restarts | **Met** | Test (`test_timers_alarms_and_reminders_survive_a_restart`, `test_missed_items_are_reported_not_dropped`), Live (through an update) | |
| Weather comes from a real source | **Met** | Live (Open-Meteo, 3 and 4 December), network test | |
| Supported music playback works | **Partly met** | Live: internet radio decoded and sent to a simulated device. Test: local files (`test_music_player_streams_local_file_to_device`), Spotify (`test_spotify_playback`). | Hearing it through a real speaker. Real Spotify. Podcasts. |
| Supported smart-home controls work | **Implemented; fake Home Assistant only** | Test (`test_ha_controls_only_allowed_devices`, `test_ha_safety_domains_are_never_controlled`) | A real Home Assistant |
| The dashboard talks to real backend services | **Met** | Live (browser test against a real jarvisd) | |
| The terminal runs real, permitted commands | **Met** | Test (`test_terminal_core_commands`), Live (browser test, including refusing a shell) | |
| Plugins can be added without rewriting the core | **Met** | Test (`test_bundled_example_plugin`, `test_plugins_api`); the plugin SDK and [plugins guide](../guides/plugins.md) | |
| Updates keep settings and data | **Met** | Test (`test_an_update_keeps_settings_and_data`), Live (0.1.0 → 0.1.1) | An update under real systemd on real hardware |
| Recovers from ordinary software failures | **Met** | Test (`test_supervisor_restarts_crashed_service`, `test_crashing_and_slow_plugins_are_disabled`, `test_event_bus_isolates_failing_handlers`, `test_launcher_rolls_back_a_release_that_keeps_failing`, `test_safe_mode_skips_plugins`), Live (broken release rolled back) | systemd's own restart |
| Works without a browser open | **Met** | jarvisd and the agent are services. Timers ring on devices with no browser (`test_timer_rings_on_device_and_stop_dismisses`). jarvisd stops cleanly with dashboards connected (`test_sigterm_with_live_dashboard`). | |
| Everything stays within the £0 budget | **Met, except Claude** | Only free software and free services. Claude needs a paid API key; JARVIS never buys credits and caps spending (US$1 a month by default). Spotify control needs the owner's existing Premium subscription. Two bundled models are licensed for non-commercial use only, which suits a home ([licensing](../licensing.md)). | |
| Security and privacy controls operate correctly | **Met in software** | Every control in the [security review](security-privacy-review.md) has a test; 15 problems found and fixed | No independent audit or penetration test |
| Unsupported features are clearly identified | **Met** | This report, the [hardware compatibility report](../research/hardware-compatibility.md). Unlinked services say so (`test_unlinked_integrations_say_so`, `test_ha_unlinked_is_explicit`, `test_spotify_unlinked_is_explicit`). | |
| The codebase is maintainable and expandable | **Met, by review** | Separate modules, typed configuration, a plugin SDK, a model registry in YAML, seven ADRs, lint and type checks, 242 tests | This is a judgement, not a measurement |

## Phases

| Phase | Status | Notes |
|---|---|---|
| 0 Research and architecture | Done | [Research](../research/), [architecture](../architecture.md), [ADRs](../adr/) |
| 1 JARVIS Core | Done | Test, Live |
| 2 Voice assistant | Done in software | Synthetic speech only |
| 3 AI intelligence | Done against a simulated API | Needs an API key to go live. The brief asked for "clearly identified mock responses until a legitimate live connection is available"; that is what the tests use. |
| 4 Essential features | Done | Weather, news and radio checked live |
| 5 Control Centre | Done | Live |
| 6 External integrations | Done in code | Most need the owner's accounts to check live |
| 7 Automations and multi-room | Done | Multi-room only in simulation |
| 8 Extensibility and updates | Done | Updates checked with real processes |
| 9 Hardware deployment preparation | **Partly done** | Packages built and tested in containers; limits documented; an approval gate written. Checking the exact Dot revision, validating the foundation and drivers on a Dot, and the Dot's recovery procedure all need a physical unit. No irreversible change was made to any device. |
| 10 Final testing and optimisation | **Partly done** | End-to-end tests, bug fixing, benchmarks, recovery tests, offline behaviour, security and privacy reviews and installation documentation are done. The first *stable* release waits for real hardware. |

## Partly done

These are parts of the brief that JARVIS meets only in part. Each is also in [ROADMAP.md](../../ROADMAP.md).

- **Pronunciation dictionaries (§7).** JARVIS improves recognition with corrections, vocabulary hints and accuracy tracking. It has no pronunciation dictionary: the vocabulary table can store a pronunciation, but nothing uses it yet.
- **Model adaptation (§7).** The speech model is never retrained or fine-tuned, and JARVIS says so on the Voice page.
- **Wake-word pronunciation (§7).** It can't be trained inside JARVIS. A custom openWakeWord model, trained with openWakeWord's own tools, can be set with `voice.wake.model`.
- **Background-noise testing (§7).** Possible only by uploading a recording on the Voice page. There is no guided noise test.
- **Routines by voice (§20).** Routines can be listed, run, and turned on and off by voice. Creating or editing them needs the Control Centre.
- **Future AI services (§12).** The extension interface (`jarvis.ai.services`) and the local task system with real progress reporting are in place (`test_future_claude_services_run_as_honest_tasks`, `test_task_progress_and_completion`). No Claude service is connected, because none has a supported API for a home assistant today.
- **Bluetooth audio on the Echo Dot.** Not available on this foundation; the stock kernel lacks Bluetooth support.
- **Plugin isolation (§26).** Plugins are checked, need approval and are limited to the features they declare. But they run inside jarvisd, not in a sandbox.
- **HTTPS with an Echo Dot.** HTTPS works with the Control Centre and `jarvis-device` (`test_https_control_centre_and_wss_device`), but hasn't been tried with EchoMuse.

## External blockers

| Blocker | What it stops | What would unblock it |
|---|---|---|
| No physical Echo Dot | Every Echo criterion | An owner with a Dot who accepts the [Echo stage](../deployment/echo-dot-2.md) and runs checklist part B |
| No Claude API key | Live Claude answers and model selection | The owner adds their own key in Settings. Anthropic charges for use; JARVIS caps the monthly spend. |
| No microphone or speaker in development | Real voice, wake-word reliability, noise | Checklist part A on any Linux computer with a USB microphone |
| No Raspberry Pi | Pi performance, heat, and recovery from real power cuts | Checklist part C on a Pi 5, including `scripts/benchmark.py` |
| Owner accounts | Live Home Assistant, Google, Microsoft, mail and Spotify | The owner's own app registrations and accounts. JARVIS doesn't automate consumer sign-in pages. |
| Model licences | Commercial use | The wake-word model (CC BY-NC-SA) and the Piper voice are non-commercial. Fine at home; replace them for anything else. |

## Problems found and fixed in phases 9 and 10

Testing against the brief and with real processes found these. Each is fixed, and each fix has a test.

- **Security:** fifteen problems, listed in the [security review](security-privacy-review.md#problems-found-and-fixed). Among them: the terminal could change security settings without the PIN; members could read the household's mailbox and export everyone's data; a routine could read the calendar aloud to anyone.
- **Updates:** four problems from the real-process run. A rolled-back release was offered again and could be reinstalled. *Roll back* would have switched to the broken release. The history didn't show the automatic rollback. The Updates page showed the trial period and the installed releases wrongly.
- **Start-up:** jarvisd couldn't start without the optional speech engines, because numpy was only in the optional extras. This affected `install.sh --no-voice` and the Docker image built without `VOICE`. A test now checks that everything JARVIS imports at start-up comes from its base dependencies.
- **Services:** jarvisd ignored SIGTERM while a dashboard was connected; `jarvis-device` quit when run as a service with no terminal; the installer created a world-writable virtual environment under `umask 0000`.
- **Missing pieces found by rereading the brief:** first-run training mode (§7); accuracy on the test phrases and commonly misheard words on the Voice page (§7); quiet mode and the bedtime routine's *confirm the next alarm* and *activate quiet mode* steps (§20); turning routines on and off by voice (§20); answers to simple factual questions when Claude isn't connected; the extension interface for future Claude services (§12), which the research notes described but which didn't exist.

## Known issues

- Memories are saved in lower case ("the bins go out on thursday"), so the Control Centre shows them that way. Cosmetic.
- Open-Meteo limits requests per IP address. On a shared address, such as the development environment, the live weather test can get HTTP 429. JARVIS then uses its cached forecast if it has one, or says the weather service is busy. A home connection is unlikely to hit the limit.
- The Vosk recogniser and podcast feeds have no tests and have never been run.

## Reproducing these results

```bash
.venv/bin/python -m pytest -q
```

```bash
.venv/bin/python -m pytest -q -m network
```

```bash
PATH=/path/to/node20+/bin:$PATH bash scripts/build_frontend.sh --test
```

```bash
scripts/security_check.sh
```

```bash
.venv/bin/python scripts/benchmark.py --json results.json
```

How to set up the development environment is in [CONTRIBUTING.md](../../CONTRIBUTING.md).

## What to do next

In this order:

1. Install JARVIS on a Linux computer with a USB microphone and a speaker (`sudo deploy/install.sh --device`). Work through part A of the [hardware acceptance checklist](../testing/hardware-acceptance-checklist.md), and record the results there.
2. Add a Claude API key if you want answers beyond the built-in ones. Check a few questions and watch the spending on the AI page.
3. Link the accounts you use (Home Assistant first: it is local and free) and try them.
4. Only then, if you want the Echo Dot's microphones and light ring, decide whether to carry out the [Echo stage](../deployment/echo-dot-2.md). It can't be undone.
5. To keep JARVIS on all the time without your own computer, set up a Raspberry Pi 5 with [the Pi guide](../deployment/raspberry-pi.md) and work through part C of the checklist.
6. When part A passes (and part C for a Pi, part B for a Dot), mark 0.1.0 or a later version as the first stable release in [CHANGELOG.md](../../CHANGELOG.md).
