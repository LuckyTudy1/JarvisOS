# Hardware acceptance checklist

Run this on real hardware and record what you saw. **Every item is unchecked**: nobody on the
JARVIS project has had a physical Echo Dot, or a real microphone attached to a JARVIS host.
What the automated tests cover is listed in the
[final implementation report](../reports/final-implementation-report.md).

How to record a result:

- **Pass**: you saw the expected result on the real device. Note the date and versions.
- **Fail**: note what happened, and attach the Logs page export (Logs → System log, source
  `jarvis.echolink` or `jarvis.voice`).
- **Not applicable**: say why.

Only items marked Pass may be described as *real-device validated* anywhere in the
documentation.

Record the setup first:

```
Date:                     Tester:
JARVIS OS version:        JARVIS host (model, RAM, OS, storage):
Device:                   Echo Dot 2 (RS03QR) / jarvis-device on ______ / Bluetooth speaker: ______
emOS / EchoMuse versions (Echo only):
Room (size, background noise):
```

## A. Host with `jarvis-device` (any Linux computer with a microphone and speaker)

Do this first. It checks JARVIS with real audio without touching an Echo.

| # | Check | Expected | Result |
|---|---|---|---|
| A1 | `sudo deploy/install.sh --device` on a fresh system | Finishes, prints the Control Centre address, `systemctl status jarvisd jarvis-device` both active | ☐ |
| A2 | Device appears in Devices as pending; approve it with the PIN | Shows online; nothing it sends is used before approval | ☐ |
| A3 | Say "Jarvis" from 1 m, then 3 m, 10 times each, in a quiet room | Note detections out of 10 at each distance | ☐ |
| A4 | Leave a radio or TV talking for 30 minutes | Note false wakes. Logs → Live events lists each `voice.wake` with its score | ☐ |
| A5 | "Jarvis, set a timer for two minutes" | Timer confirmed by voice; it rings after 2 min; "stop" silences it | ☐ |
| A6 | "Jarvis, what's the weather tomorrow?" | Forecast for the configured place, in °C | ☐ |
| A7 | "Jarvis, play BBC Radio 4" | Stream plays; "Jarvis" ducks it while you speak; "stop" ends it | ☐ |
| A8 | Training: on the Voice page turn on training, say a phrase, answer "Did you say…?" | Correction saved; the phrase is recognised next time | ☐ |
| A9 | Unplug the network cable for 1 minute | Device shows offline, then reconnects by itself | ☐ |
| A10 | `sudo systemctl restart jarvisd` with an alarm set | Alarm still rings at its time; a missed one is announced, never silently dropped | ☐ |
| A11 | Straight after a 3-second request, read `voice.metrics` (`asr_ms`, `total_ms`) for the device from `GET /api/v1/devices` | Record the figures in the benchmark report, with the host model | ☐ |

### With an Echo (or another Bluetooth speaker) as the speaker

From [an Echo as JARVIS's speaker](../guides/echo-speaker.md). Nothing here changes the Echo.

| # | Check | Expected | Result |
|---|---|---|---|
| A12 | `sudo bash deploy/install.sh --device-desktop`, then `systemctl --user enable --now jarvis-device` as the desktop user | `systemctl --user status jarvis-device` active; the device appears in Devices as pending | ☐ |
| A13 | Pair the Echo ("Alexa, pair"), make it the sound output, say "Jarvis, what time is it?" | The chime and the reply come from the Echo, with the start of the reply not cut off. Note how much later sound starts than through the computer's own speakers | ☐ |
| A14 | `jarvis-device --list-devices` | Lists the microphones and speakers, defaults marked with `*` | ☐ |
| A15 | Press the Echo's microphone button (ring red), then ask JARVIS something | JARVIS's reply still plays from the Echo; Alexa doesn't respond to "Alexa" | ☐ |
| A16 | Switch the Echo off for a minute, ask JARVIS something, switch it on and reconnect it | JARVIS answers from the computer's speakers meanwhile; back on the Echo after reconnecting (restart the agent if it isn't) | ☐ |
| A17 | A long Claude answer and a radio station through the Echo for 10 minutes | No drop-outs; the Echo stays connected | ☐ |

## B. Echo Dot (2nd Gen), after the owner-approved stage

Only after every box in the [approval gate](../deployment/echo-dot-2.md#the-approval-gate) is
ticked and the record sheet is filled in.

| # | Component | Check | Expected | Result |
|---|---|---|---|---|
| B1 | Link | Power on the Dot | Appears in Devices as pending; after approval it shows as online with `board` and capabilities | ☐ |
| B2 | Link | With the EchoMuse controller's `server.pem`/`server.key` in `/var/lib/jarvis/echomuse-tls/` and the EchoMuse controller off, restart jarvisd; approve the Dot | Log says *Encrypted Echo link (wss) on port 8770*; the Dot links over it; JARVIS remembers its token, and a device presenting another token under its ID is refused (Logs) | ☐ |
| B3 | Microphones | Say "Jarvis" from 1 m and 3 m, 10 times each | Detections out of 10 at each distance | ☐ |
| B4 | Microphones | 30 minutes of TV or radio | False wakes counted | ☐ |
| B5 | Microphones | Ask a question while music plays from the Dot | Echo cancellation lets the request through | ☐ |
| B6 | Speaker | Ask for the time | Clear speech at 48 kHz, no clipping at maximum volume | ☐ |
| B7 | Speaker | Play a radio station | Music plays (only if the Dot announces `audio_mix`); ducks for "Jarvis" | ☐ |
| B8 | LED ring | Watch it through idle → listening → thinking → speaking → error | Each change matches the LED state JARVIS reports on the device's card in Devices | ☐ |
| B9 | Action button | Press it | Starts listening without the wake word; stops a ringing alarm | ☐ |
| B10 | Volume buttons | Press + and − | Volume changes on the Dot; Devices page shows the new level | ☐ |
| B11 | Mute button | Press it | Red ring (device-controlled); JARVIS reports muted and receives no audio. **Whether the microphones are electrically disconnected is not verified**; don't claim it | ☐ |
| B12 | Mute | Say "Jarvis" while muted | Nothing happens | ☐ |
| B13 | Clock | Unplug the Dot for 10 minutes, then power it back up | Clock correct within seconds after reconnecting (no RTC battery) | ☐ |
| B14 | Wi-Fi | Restart the Wi-Fi router | Dot reconnects by itself; WPA2 network | ☐ |
| B15 | Host down | Stop jarvisd | Dot shows the upstream "link down" ring; reconnects when jarvisd starts | ☐ |
| B16 | Multi-room | Two devices hear "Jarvis" together | Only the nearer one (higher score) answers | ☐ |
| B17 | Alarm routing | Set an alarm for that room | It rings on the Dot in that room | ☐ |
| B18 | Ambient light | Change the room lighting | `ambient_light` values appear in the device's events (recorded only) | ☐ |
| B19 | Bluetooth | — | Not available on this foundation; mark not applicable | n/a |
| B20 | Recovery | Follow the upstream restore once, using the escrowed boot image | Dot boots the restored image; then reinstall emOS | ☐ |
| B21 | Soak | Leave it running for 7 days | No crashes; note jarvisd memory on day 1 and day 7 | ☐ |
| B22 | Private listening | Open the Dot on the Devices page | **Wake word** says *Heard on this device*; jarvisd's log says it listens for the wake word itself | ☐ |
| B23 | Private listening | On the JARVIS computer, count what the Dot sends in a minute: `sudo timeout 60 tcpdump -nn -q -i any src host DOT-ADDRESS \| wc -l`. Once in a quiet room, once while people talk without saying "Jarvis" | Both counts small and about the same (keep-alives and status reports). A Dot streaming its microphone sends hundreds of packets a minute | ☐ |
| B24 | Private listening | Say "Jarvis, what time is it" in one breath | The whole question is heard (check **Last heard** on the Devices page), not just "time is it" | ☐ |
| B25 | Private listening | Say "Jarvis" while JARVIS is speaking a long answer | It stops talking and listens | ☐ |
| B26 | Private listening | On the Voice page set **Keep listening for a follow-up** to a few seconds, ask something, then speak again straight after the reply | The answer is heard without saying "Jarvis" again; afterwards the Dot is back to *Heard on this device* | ☐ |

## C. Raspberry Pi as the JARVIS computer

Set it up with [the Raspberry Pi guide](../deployment/raspberry-pi.md). Nobody on the project has
run JARVIS on a real Pi.

| # | Area | Do | Expect | Result |
|---|---|---|---|---|
| C1 | Install | `sudo deploy/install.sh` on 64-bit Raspberry Pi OS Lite | It names the Pi model, installs, and prints the Control Centre's address | ☐ |
| C2 | 32-bit refusal | Run `sudo deploy/install.sh --dry-run` on 32-bit Raspberry Pi OS (on a spare card) | It stops: *This is a 32-bit system* | ☐ |
| C3 | Health | Open the Overview | The System card shows the Pi model and its temperature; no warnings with the official power supply | ☐ |
| C4 | Under-voltage | Power it from a weak phone charger for a few minutes, under load (run the benchmark) | The Overview warns that the power supply ran short, and the log says *under-voltage*. Put the official supply back afterwards | ☐ |
| C5 | Speed | `sudo /opt/jarvis/venv/bin/python ~/jarvis-os/scripts/benchmark.py --models /var/lib/jarvis/models` | Record the results in the benchmark report, under the Pi's name | ☐ |
| C6 | Crash | `sudo systemctl kill -s KILL jarvisd` | JARVIS is back within about half a minute; the Dot reconnects | ☐ |
| C7 | Hang | `sudo systemctl kill -s STOP jarvisd` (freezes it) | Two to three minutes later the log says *Watchdog timeout* and JARVIS starts again by itself | ☐ |
| C8 | Power cut | Set an alarm for 5 minutes' time, pull the Pi's power for 10 minutes, then plug it back in | JARVIS comes back by itself; the alarm doesn't ring late; the Dot says it missed an alarm | ☐ |
| C9 | Clock | After C8, run `timedatectl` | *System clock synchronized: yes*, with the right time | ☐ |
| C9a | Router last | Turn the router and the Pi off. Turn the Pi on, wait two minutes, then turn the router on | Within about two minutes of the router being ready, the Dot connects without JARVIS being restarted; `journalctl -u jarvisd \| grep mDNS` shows *waiting for a local network address* and then *advertising* | ☐ |
| C10 | Soak | Leave it running for 7 days with the Dot connected | No restarts in `journalctl -u jarvisd` except your own; note jarvisd's memory on day 1 and day 7 | ☐ |

## D. After the test

- Copy the results into `docs/research/hardware-compatibility.md`. Change a component's status to
  *Real-device validated* only if its items passed.
- Put measured figures in `docs/reports/benchmark-report.md`, under a heading naming the hardware.
- Open an issue for every failure, with the logs.
