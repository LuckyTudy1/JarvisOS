# Speakers and microphones: devices and rooms

JARVIS runs on one computer, the *JARVIS computer*. Microphones and speakers connect to it as **devices**. Each device streams its microphone audio to JARVIS and plays what JARVIS sends back. Speech recognition, Claude and everything else stay on the JARVIS computer.

There are three kinds of device:

| Kind | Shown as | What it is |
|---|---|---|
| JARVIS device agent | *JARVIS device agent* | `jarvis-device`, a small program for any Linux computer with a microphone and speaker: the JARVIS computer itself, or a Raspberry Pi in another room |
| Echo Dot (2nd Gen) | *Echo Dot (EchoMuse)* | An unlocked Echo Dot running the EchoMuse daemon. Unlocking it is a separate, owner-approved stage: see [echo-dot-2.md](../deployment/echo-dot-2.md). **No physical Echo Dot has been tested with JARVIS yet.** |
| Software simulator | *Software simulator* | A virtual Echo Dot in the Control Centre, for trying JARVIS without hardware |

All three use the same connection (*Echo Link*), so JARVIS treats them alike.

## Adding a device

### A microphone and speaker on the JARVIS computer

Install JARVIS with `--device`:

```bash
sudo deploy/install.sh --device
```

This adds the `jarvis-device` service next to `jarvisd`. It finds JARVIS on the same computer and registers itself. Then approve it (below).

### A Bluetooth speaker, such as an Amazon Echo

The `jarvis-device` service above runs as a system service, which can't reach Bluetooth audio: on a desktop, that belongs to the person logged in. Install with `--device-desktop` instead, and the agent runs in your desktop session and uses whatever speaker and microphone the desktop uses:

```bash
sudo deploy/install.sh --device-desktop
```

Then, as yourself (no `sudo`):

```bash
systemctl --user enable --now jarvis-device
```

It runs while you're logged in. Its settings go in `~/.config/jarvis-device/env` (for example `JARVIS_DEVICE_ARGS=--input-device 2`), and its log is `journalctl --user -u jarvis-device -f`. Any Echo can be the speaker, with nothing changed on it and Alexa still working: [Using an Amazon Echo as JARVIS's speaker](echo-speaker.md) goes through it step by step. **No real Bluetooth speaker has been tested with JARVIS yet.**

### Another room

On a second Linux computer (a Raspberry Pi 4 with a USB speakerphone works; see [hardware compatibility](../research/hardware-compatibility.md)), copy this repository and install only the device agent:

```bash
sudo deploy/install.sh --device-only
```

This doesn't install `jarvisd`, the speech engines or the models, so it needs much less memory and disk (it took 191 MB in a clean Debian 12 container). The agent finds JARVIS with mDNS (and, failing that, looks for JARVIS on the same computer). If your network blocks mDNS, set the JARVIS computer's address in `/etc/jarvis/jarvis-device.env`:

```bash
JARVIS_DEVICE_ARGS="--controller ws://<jarvis-computer>:8780"
```

Then restart it:

```bash
sudo systemctl restart jarvis-device
```

Its log is at `sudo journalctl -u jarvis-device -f`. Until you approve it, the log says it is waiting for approval.

#### Device agent options

Put these in `JARVIS_DEVICE_ARGS`, or pass them when running `jarvis-device` by hand:

| Option | Meaning |
|---|---|
| `--controller ws://host:8780` | JARVIS's address. Use `wss://` if JARVIS is served over HTTPS. Default: find it with mDNS |
| `--cafile file.pem` | With `wss://`: the certificate JARVIS uses, if it isn't trusted system-wide |
| `--name "Kitchen"` | Name shown in the Control Centre (default: the computer's name) |
| `--device-id` | A fixed ID (default: generated once and kept) |
| `--token-file` | File holding the link token (the service uses `/var/lib/jarvis-device/token`) |
| `--input-device`, `--output-device` | Which microphone or speaker to use, if not the system's default: a number from `--list-devices`, or part of its name |
| `--list-devices` | List this computer's microphones and speakers, marking the defaults, and stop |
| `--no-mic`, `--no-speaker` | A speaker-only or microphone-only device |
| `--null-audio`, `--mic-wav file.wav` | No sound hardware, for testing |
| `-v` | More detail in the log |

If JARVIS restarts or the network drops, the agent keeps trying to reconnect, waiting up to 30 seconds between tries.

### An Echo Dot

See [echo-dot-2.md](../deployment/echo-dot-2.md). It explains the risks, the approval gate and the recovery procedure. JARVIS never changes an Echo Dot by itself.

### The simulator

On the **Devices** page, press **Start simulator**. It has a light ring, the four Echo buttons (action, volume down, volume up, microphone off) and a box where you type what you would say. Use it to try routines, timers and the light ring with no hardware.

## Approving a device

A new device shows **awaiting approval**, and nothing it sends is used until an owner or admin approves it. On the **Devices** page, check the name, kind and ID, then press **Approve** and enter your PIN or password. Approve only devices you recognise: an approved device's microphone can talk to JARVIS.

Approval can be turned off in Settings → Security → **Device links**, which asks for your PIN or password. Leave it on unless the network is a closed test network.

### Link tokens (optional, stricter)

**Issue link token** gives a device its own secret. It is shown once, and JARVIS keeps only a hash. Put it on the device:

- `jarvis-device`: in `/var/lib/jarvis-device/token`, owned by the `jarvis` user, then restart `jarvis-device`;
- Echo Dot: in the EchoMuse credential file ([echo-dot-2.md](../deployment/echo-dot-2.md)).

Once a device has used its token, it can't connect without it, so nobody can pretend to be it. To require a token from every device, turn on **Devices must present the link token issued to them** in Settings → Security → Device links. Issue tokens to your existing devices first, or they will be refused.

## Rooms

Press **Edit** on a device to set its name and room.

"Turn off the lights", with no room named, means the lights in that device's room. JARVIS knows a light is in the room when the room's name is part of the light's name or entity ID in Home Assistant ("Kitchen ceiling" or `light.kitchen_ceiling` is in the Kitchen). If no light you've allowed has the room in its name, "the lights" means all of them. Naming a room ("turn off the bedroom lights") works from any device. See [integrations](integrations.md#home-assistant) for which lights JARVIS may control.

## Wake word sensitivity for one device

Some rooms are noisier than others. In **Edit**, turn on **Its own wake word sensitivity** and move **Wake threshold for this device**: higher means fewer false wakes but you may need to speak more clearly. Turn it off to go back to the Voice page's setting. The change reaches the device straight away.

## Where a device hears "Jarvis"

Each device's **Wake word** line says where its wake word is heard:

| It says | Meaning |
|---|---|
| Heard on this device | An Echo Dot listening for "Jarvis" itself. Nothing is sent until it hears it |
| Waiting for the device | The Dot hasn't said it's listening yet. Nothing is sent meanwhile |
| Not available on this device | The Dot couldn't load its wake-word files; the reason is shown. Only the action button works, and nothing is sent until you press it ([what to do](../deployment/echo-dot-2.md#7-check-it-listens-for-jarvis-itself)) |
| Heard by JARVIS on this computer | The microphone streams to JARVIS, which listens for the wake word: every `jarvis-device`, and an Echo Dot if you chose that |
| Off | The wake word is switched off on the Voice page; use the action button |

An Echo Dot listens for "Jarvis" itself unless you change **Where an Echo Dot listens for "Jarvis"** in Settings → Security → Device links. That asks for your password or PIN, and a connected Dot reconnects to apply it.

## Several devices in earshot

If more than one device hears "Jarvis", JARVIS waits 250 ms, and the device that heard it loudest answers. To change the wait, set `JARVIS__DEVICES__ARBITRATION_WINDOW_MS=400` in `/etc/jarvis/jarvisd.env` and restart `jarvisd` (0 turns it off). Device settings are security settings, so the terminal's `config set` refuses them.

## Where alarms, timers and reminders sound

- A timer, alarm or reminder set by voice rings on the device you spoke to.
- One set in the Control Centre, by a routine or on a device that has gone, rings on every speaker.
- Press the action button, or say "stop", to stop a ringing alarm.

## Announcements

The **Announce** card on the Devices page speaks a message ("Dinner is ready") on one device or on all of them. Routines can do the same with the *say* action ([automations](automations.md)).

## Buttons and the light ring

| Button | Does |
|---|---|
| Action | Starts listening, as if you said "Jarvis". While JARVIS is speaking, stops it. While an alarm rings, stops the alarm |
| Volume up / down | 10% louder or quieter, with a short tone |
| Microphone off | Turns the microphones off. JARVIS ignores the wake word and the ring shows red until you turn them back on |

| Light ring | Meaning |
|---|---|
| Blue | Heard the wake word |
| Spinning cyan | Listening |
| Pulsing purple | Thinking. The Control Centre's top bar and the device's card show *Thinking…* too, and so does `jarvis-device`'s terminal |
| Rotating cyan | Speaking |
| Dim blue | Music playing |
| Pulsing yellow | Notification; fast pulsing yellow is an alarm |
| Green, briefly | Done |
| Red, briefly | Something went wrong |
| Solid red | Microphones off |
| Violet bar | Updating |
| Slow pulsing white | Voice training |
| Slow amber | No connection to JARVIS |

Colours and brightness are in the configuration, for example `config set leds.colours.listening "#00ff88"` or `config set leds.brightness 0.5` in the [terminal](terminal.md).

**Identify** on the Devices page asks a device to show which one it is. `jarvis-device` writes a line in its log; what an Echo Dot does depends on its EchoMuse daemon and hasn't been tested.

## When a device goes quiet

A device that hasn't been heard from for 60 seconds shows **offline**, and alerts go to the other speakers. When it reconnects it is used again with its room and settings. **Remove** forgets a device; it would have to be approved again.

See [troubleshooting](troubleshooting.md#devices) if a device won't connect.
