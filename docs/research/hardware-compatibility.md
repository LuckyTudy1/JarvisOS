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
| Link encryption | — | A Dot holding EchoMuse link credentials (upstream's setup wizard gives them) dials only `wss://` at the advertised `tls_port`, trusting only its pinned CA, for the name `echomuse-controller`. JARVIS serves that with the EchoMuse controller's own certificate, copied by the owner ([step 4](../deployment/echo-dot-2.md#4-give-jarvis-the-echomuse-controllers-certificate)) | Implemented (simulated): `tests/test_echolink_tls.py`. Re-checked against EchoMuse `45263e3`, 14 Dec 2026 |

## Can the Dot run JARVIS components itself?

| Workload | Feasible on the Dot? | Decision |
|---|---|---|
| Audio capture, AEC, beamforming, LED rendering, buttons | Yes — the EchoMuse daemon already does it within 512 MB | **On device** |
| Wake word (openWakeWord) | Yes. EchoMuse scores it on the Dot (upstream: about 0.4 of a core, always) with the runtime and models its setup wizard installs, "Hey Jarvis" included | **On the Dot** since 14 December 2026 (private listening, [EchoMuse `docs/listening.md`](https://github.com/wilbowes/echomuse/blob/main/docs/listening.md)): nothing leaves the Dot until it hears "Jarvis". Implemented and tested against a simulated Dot only (`tests/test_private_listening.py`). The owner can choose to stream to the host instead (Settings → Security) |
| Voice activity detection | Yes (Silero VAD on device in EchoMuse) | Device-side when available, host-side energy/Silero VAD otherwise |
| Speech recognition (Whisper) | Technically possible for `tiny` models, but competes with the audio pipeline for 512 MB and 4 slow cores; no published benchmark exists | **Off-loaded to the JARVIS host** (or a Wyoming server) |
| Speech synthesis (Piper) | Possible for low-quality voices; no published benchmark | **Off-loaded to the JARVIS host** |
| Claude | Network call; trivial on any device | Made by the JARVIS host |
| Scheduler, automations, dashboard, integrations | Need persistent storage and a Python runtime that the Dot does not have | **JARVIS host** |

The Dot therefore behaves as an independent JARVIS device (its own wake word, LEDs, buttons,
voice) while the heavy processing runs on another computer on the same network: since
[ADR-0010](../adr/0010-raspberry-pi-host.md) a Raspberry Pi 5 that's always on is the
recommended one ([guide](../deployment/raspberry-pi.md)). This is
the split the brief allows when the hardware cannot handle a task. JARVIS itself can't move onto
the Dot: with local speech recognition and speech output it used 590–680 MB of memory on an
x86_64 computer in the [benchmarks](../reports/benchmark-report.md), more than the Dot's 512 MB,
which its own audio pipeline already shares.

## Other Echo Dots, including the owner's 3rd Gen with Clock

Added 4 December 2026. The owner's own Echo Dot turned out to be an **Echo Dot (3rd Gen) with
Clock**, not a 2nd Gen. Everything above is about the 2nd Gen only. What's publicly known about
the 3rd Gen family, from the two projects that have looked at it most closely:

| Model | Model number, codename | Can other software run on it? | JARVIS |
|---|---|---|---|
| Echo Dot (2nd Gen, 2016) | RS03QR, `biscuit` | Yes: the unlock goes over micro-USB, with no soldering | The device this project was built for. Untested on a real unit |
| Echo (2nd Gen, 2017, the tall one) | `radar` | Yes, according to EchoMuse, which supports it (FAQ, 14 Dec 2026) | Not written or tested for JARVIS. It speaks the same protocol, so it may well work, but its light ring and speaker differ |
| Echo Dot (3rd Gen, 2018) | D9N29T, `donut` | Yes, by opening the case and connecting wires to test pads on the board (echo-dot-assist, using R0rt1z2's MediaTek exploits); it can brick the Dot | Not supported: JARVIS's Echo link speaks EchoMuse, which hasn't been ported to it. A possible future target |
| Echo Dot (3rd Gen, 2019–2020) | C78MP8 | No known way: echo-dot-assist calls it "another model, and not supported" | Not possible |
| **Echo Dot (3rd Gen) with Clock** | **36EBT3**, `doebrite` (MediaTek MT8167, Fire OS 6) | **No known way.** It has no USB port. Its bootloader only starts software signed by Amazon, and a security study found "no user firmware can be installed on this device through its network interfaces". No exploit has been published | **Not possible.** JARVIS can't drive its light ring, its clock display, its microphones or its speaker |

Sources: [echo-dot-assist](https://github.com/Gamer92000/echo-dot-assist) (supported models
table) and [echo-dot-3-doebrite-research](https://github.com/cgarrot/echo-dot-3-doebrite-research)
(the 3rd Gen with Clock), both read on 4 December 2026. Neither was tried here: no Echo of any
kind was available.

The model number is printed in small type on the base of the Dot. The 2nd Gen is hard plastic
with buttons on top; every 3rd Gen is covered in fabric.

**What the owner of a 3rd Gen with Clock can do instead**, without opening or modifying it:

1. **Use JARVIS with a microphone and speaker on the JARVIS computer** (`jarvis-device`), and
   keep the Dot as it is. This is the route the rest of the documentation already covers.
2. **Keep Alexa on the Dot and use it as a Bluetooth speaker** for the JARVIS computer (Alexa
   can pair as a speaker for another device). JARVIS's voice comes out of the Dot, but the
   Dot's microphones, ring and clock stay Alexa's, so you still need a microphone on the
   JARVIS computer. Since 14 December 2026 this has its own installer option
   (`--device-desktop`) and a step-by-step guide,
   [an Echo as JARVIS's speaker](../guides/echo-speaker.md). It **hasn't been tried with a
   real Echo yet**.
3. **Use a 2nd Gen Dot** (RS03QR) for the Echo stage, if you can get one, since it's the model
   this project targets.

JARVIS will not attempt anything on a 3rd Gen with Clock: there is no supported or published
route, and guessing at one risks bricking the device.

### The tall Echo (1st Gen)

Added 14 December 2026: the owner also has an original Echo (1st Gen, the tall cylinder).
JARVIS can't be installed on it. Amazon locks its software too, and this project doesn't get
round a device's protections or modify its hardware (the brief rules out unsupported security
bypasses and hazardous physical modifications). Like any Echo, it can be JARVIS's **speaker over
Bluetooth**, with Alexa left as it is: see
[an Echo as JARVIS's speaker](../guides/echo-speaker.md). Bluetooth carries sound to the Echo
only, so its microphones and light ring stay Alexa's. Not yet tried with a real Echo.

## Real-device acceptance

See [`docs/testing/hardware-acceptance-checklist.md`](../testing/hardware-acceptance-checklist.md).
Every item there is unchecked until someone runs it on a real unit.
