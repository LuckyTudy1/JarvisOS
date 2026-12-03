# Hardware compatibility report — Echo Dot (2nd Gen) "biscuit", RS03QR

*Status legend*

- **Upstream-reported** – the foundation project states it works; not verified by JARVIS.
- **Implemented (simulated)** – the JARVIS side is implemented and passes automated tests
  against a simulated device that follows the wire contract; never run on a real Dot.
- **Not available** – the hardware exists but no usable path exists on the chosen foundation.
- **Real-device validated** – *nothing is in this state yet.* No physical Echo Dot was
  available to the JARVIS project during development.

| Component | Hardware detail (source: TECHO5 `docs/hardware.md`, EchoMuse docs) | Path on chosen foundation | JARVIS status |
|---|---|---|---|
| Microphone array | 7 mics (6-mic ring, r = 36 mm, + centre). Captured as 16 kHz, S24_3LE, 9 ch (ch 0–5 ring, ch 6 centre, ch 7–8 playback loopback) on ALSA `mt-snd-card` `pcmC0D24c` | EchoMuse daemon does AEC/beamforming and streams **mono S16_LE 16 kHz** on `/data` frame `0x01` (or `0x07` sessions) | Upstream-reported · Implemented (simulated) |
| Speaker | TI TLV320DAC3203; playback `pcmC0D23p` at 48 kHz; amp control `Ext_Speaker_Amp_Switch` | Voice plane `/data` `0x02` (**48 kHz mono S16_LE**), EOS `0x03`; music plane `0x04/0x05` with `audio_mix` | Upstream-reported · Implemented (simulated) |
| LED ring | ISSI IS31FL3236, 36 PWM channels = 12 RGB LEDs; mute LED on GPIO 444 | Controller sends `leds` (`[{id,r,g,b}]`) or `led_anim` (`{anim:{pattern,colors,periodMs,ttlSec,listening}}`); patterns `off solid spin rotate pulse meter` | Upstream-reported · Implemented (simulated) |
| Action button | evdev 138 | `button` event, `clickType: 138` | Upstream-reported · Implemented (simulated) |
| Volume up / down | evdev 115 / 114 (gpio-keys GPIO 50/37) | `button` events 115 / 114; device also reports `volume_state` | Upstream-reported · Implemented (simulated) |
| Microphone mute | evdev 113; `amz_privacy` keypad line, MTK pin 87 | Device-sovereign: device stops sending audio and reports `mute_state`; red ring owned by the device | Upstream-reported · Implemented (simulated). Whether the line electrically disconnects the mics is **unverified** |
| Wi-Fi | SoC CONSYS combo + MT6625L | emOS wpa_supplicant 2.10; **WPA2 only** on Fire OS 6 kernels | Upstream-reported |
| Bluetooth | Same combo chip, `/dev/stpbt` raw H4; stock kernel lacks `CONFIG_BT` | EchoMuse: BLE proxy only | **Not available** for audio on this foundation |
| Ambient light sensor | tsl2584 / tsl2540 (unit dependent) | `ambient_light` event (`lux`) | Upstream-reported · recorded by JARVIS, unused |
| Headphone jack | `/sys/class/switch/h2w/state` | Handled by the device daemon | Upstream-reported |
| Clock | No RTC battery | Controller sends `time_ms` in `ack`; device steps clock if ≥30 s off | Implemented (simulated) |

## Can the Dot run JARVIS components itself?

| Workload | Feasible on the Dot? | Decision |
|---|---|---|
| Audio capture, AEC, beamforming, LED rendering, buttons | Yes — the EchoMuse daemon already does it within 512 MB | **On device** |
| Wake word (openWakeWord) | Yes — EchoMuse can score on device; TECHO5 reports microWakeWord at ~30 % of one core | v0.1: **on the JARVIS host** (works with any model, needs no firmware change). On-device scoring is a planned upgrade |
| Voice activity detection | Yes (Silero VAD on device in EchoMuse) | Device-side when available, host-side energy/Silero VAD otherwise |
| Speech recognition (Whisper) | Technically possible for `tiny` models, but competes with the audio pipeline for 512 MB and 4 slow cores; no published benchmark exists | **Off-loaded to the JARVIS host** (or a Wyoming server) |
| Speech synthesis (Piper) | Possible for low-quality voices; no published benchmark | **Off-loaded to the JARVIS host** |
| Claude | Network call; trivial on any device | Made by the JARVIS host |
| Scheduler, automations, dashboard, integrations | Need persistent storage and a Python runtime that the Dot does not have | **JARVIS host** |

The Dot therefore behaves as an independent JARVIS device (its own wake word, LEDs, buttons,
voice) while the heavy processing runs on an existing computer on the same network. This is
the split the brief allows when the hardware cannot handle a task.

## Real-device acceptance

See [`docs/testing/hardware-acceptance-checklist.md`](../testing/hardware-acceptance-checklist.md).
Every item there is unchecked until someone runs it on a real unit.
