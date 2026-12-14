# Using an Amazon Echo as JARVIS's speaker

Any Echo can be JARVIS's voice: the tall Echo (1st Gen), an Echo Dot with Clock, or any other. It works through Bluetooth, which Amazon built into every Echo so you can play music from a phone or computer. **Nothing on the Echo is changed or unlocked, and Alexa keeps working.** JARVIS runs on your computer and listens through the computer's microphone. Its replies, chimes, music and alarms come out of the Echo.

> **What has been tested.** The installer's `--device-desktop` option was checked with a dry run, its service file with `systemd-analyze verify`, and the sound-device list and error messages with automated tests. **No Echo has been connected to JARVIS yet**, and no real Bluetooth speaker or microphone has been used with it. Treat tonight as the first real test, and see [what to check](../testing/hardware-acceptance-checklist.md#a-host-with-jarvis-device-any-linux-computer-with-a-microphone-and-speaker).

## Why not run JARVIS on the Echo itself?

Amazon locks the software on the tall Echo and on the Echo Dot with Clock, and getting round that would mean breaking the device's protections, which this project doesn't do. The only Echo JARVIS can take over is the 2nd Gen Echo Dot ([echo-dot-2.md](../deployment/echo-dot-2.md)). Bluetooth is the supported way to use the Echos you have.

## What you get

| | With an Echo as the speaker |
|---|---|
| JARVIS's voice, chimes, music, timers and alarms | Come out of the Echo |
| Hearing "Jarvis" | The computer's microphone: a laptop's built-in one, or a USB microphone or speakerphone. Bluetooth doesn't carry the Echo's microphones, which stay Alexa's |
| The light ring | Stays Alexa's: JARVIS can't make it pulse purple. Instead, *Thinking…* shows in the Control Centre's top bar, and the `jarvis-device` window shows JARVIS's light ring as a coloured block |
| The Echo's volume (the ring on top of the tall Echo, the buttons on a Dot) | Makes everything from the Echo louder or quieter, JARVIS included |
| The Echo's other buttons | Alexa's, as before |
| Alexa | Still answers to "Alexa", unless you turn the Echo's microphone off |
| Interrupting JARVIS | Press Enter in the `jarvis-device` window when you started it by hand. Saying "Jarvis" while it talks doesn't interrupt it: the computer's microphone hears JARVIS's own voice from the Echo, so JARVIS ignores the wake word while it speaks |

## What you need

- **A computer running 64-bit Linux with a desktop**: Ubuntu 24.04 or newer, or Debian 12, are simplest. Ubuntu 22.04 works once you've added a newer Python (`sudo apt install python3.11 python3.11-venv`; its own is too old). The computer needs Bluetooth and a microphone, and should be on whenever you want JARVIS. On Windows or a Mac, see [below](#on-windows-or-a-mac).
- **Your Echo**, set up and online with Alexa. Pairing it is done by asking Alexa.
- **Your Claude API key**, if you want Claude to answer open questions. With Claude Max, the plan's monthly API credit pays for it ([how to get the key](integrations.md#adding-the-key)). Everything else works without it.
- About 45 minutes, most of it waiting for downloads.

## Setting it up

### 1. Get JARVIS onto the computer

Your copy of JARVIS is on GitHub. Sign in to GitHub in a browser, open the repository, choose **Code → Download ZIP**, and unzip it. Then open a terminal in the unzipped folder (the one with `README.md` in it). If you use git instead, `git clone` the repository and `cd` into it.

### 2. Install

See what it will do first. Nothing is changed:

```bash
sudo bash deploy/install.sh --dry-run --device-desktop
```

Then install:

```bash
sudo bash deploy/install.sh --device-desktop
```

It asks before installing system packages, downloads about 200 MB of speech models, starts JARVIS, and prints the Control Centre's address. If it warns that ALSA isn't routed to PipeWire or PulseAudio, install the package it names and run it again.

### 3. Create the owner account

Open the address it printed (on the same computer, `http://localhost:8780`). Create the owner account: a username, a password, and a PIN for confirming sensitive things. Then, in **Settings → General**, check the town (for the weather).

### 4. Connect Claude (optional)

Follow [adding the key](integrations.md#adding-the-key): on claude.ai, link a Claude Console organisation to your Max plan's API credit, create a key in the Console, and paste it into **AI models → Claude connection**. The top bar then says *Claude connected*.

The **Monthly spend limit** on that page starts at US$1.00, a safety net. With Max's US$100 of monthly credit you can raise it, say to US$10. Leave auto-reload off in the Console if you never want to be charged.

### 5. Pair the Echo with the computer

1. Say **"Alexa, pair"**. Alexa says the Echo is ready to pair.
2. On the computer, open **Settings → Bluetooth** and choose the Echo (it's called something like *Echo-1AB*). The Echo says it's connected.
3. Open **Settings → Sound**. Under **Output**, choose the Echo and press **Test**: the sound should come from the Echo.
4. Under **Input**, choose your microphone and speak: the level should move.

Turn the Echo up to about half, or a bit more. JARVIS has its own volume as well ("Jarvis, volume 5").

### 6. Start the microphone and speaker agent, by hand the first time

See which microphones and speakers JARVIS can use. The ones marked `*` are what it uses:

```bash
/opt/jarvis/venv/bin/jarvis-device --list-devices
```

On Linux the Echo usually isn't listed by its own name. That's expected: JARVIS uses the computer's default sound output, which you set to the Echo in step 5.

Start it:

```bash
/opt/jarvis/venv/bin/jarvis-device
```

It finds JARVIS on the same computer and says it is waiting for approval. Leave the window open.

### 7. Approve it

In the Control Centre, open **Devices**. The computer appears as *awaiting approval*. Press **Approve** and enter your PIN. Press **Edit** to give it a name and a room, such as *Living room*.

### 8. Talk to it

Say **"Jarvis"**. A chime should come from the Echo.

The first time, JARVIS starts **voice training**, and explains what to do: say a sentence, and it asks *"Did you say…?"*. Answer yes or no. Nothing you say during training is carried out. A few sentences help it learn your voice. Say **"Jarvis, stop voice training"** to finish ([voice training](voice.md#voice-training)).

Then try:

- "Jarvis, what time is it?"
- "Jarvis, what's 23 times 17?"
- "Jarvis, set a timer for one minute" (it rings from the Echo)
- "Jarvis, what's the weather like tomorrow?"
- "Jarvis, why is the sky blue?" (Claude: *Thinking…* appears while it works)

### 9. Make it start by itself

Stop the agent in its window with **Ctrl+C** (or type `q` and Enter). Then turn on its service, as yourself, without `sudo`:

```bash
systemctl --user enable --now jarvis-device
```

From now on it starts whenever you log in to the desktop, and it keeps the same identity, so it doesn't need approving again. It runs while you're logged in; locking the screen is fine. Its log:

```bash
journalctl --user -u jarvis-device -f
```

### 10. Alexa's microphone (optional)

If you don't want Alexa listening while you use JARVIS, press the microphone button on top of the Echo: its ring turns red and Alexa stops listening. Bluetooth sound should keep playing (untested). Press it again to bring Alexa back. You'll need Alexa's microphone on to say "Alexa, pair" again.

## Day to day

- **If the Echo isn't connected**, JARVIS talks through the computer's own speakers instead, so it still works. To reconnect, choose the Echo in the computer's Bluetooth settings.
- **If JARVIS stays on the computer's speakers** after the Echo reconnects, restart the agent:

```bash
systemctl --user restart jarvis-device
```

- Bluetooth adds a fraction of a second before sound comes out. That's normal.

## When something doesn't work

| Problem | What to do |
|---|---|
| JARVIS talks from the computer, not the Echo | The Echo isn't connected, or isn't the sound output. Check Settings → Bluetooth and Settings → Sound, then restart the agent (above) |
| No sound at all | Turn the Echo up, and say "Jarvis, volume 5". Check Settings → Sound plays its test sound from the Echo. Look at the agent's log for an error |
| *Couldn't open the speaker…* or *…the microphone…* | Run `jarvis-device --list-devices`. If you set `--output-device` or `--input-device`, check the number or name, or leave them out to use the defaults |
| JARVIS doesn't hear "Jarvis" | Check the input in Settings → Sound and that its level moves. Move the microphone closer. On the Voice page, a lower wake threshold makes it keener |
| Alexa answers as well | Turn the Echo's microphone off (step 10) |
| *Could not find JARVIS on the network* | Check JARVIS is running: `systemctl status jarvisd`. Then start the agent with `--controller ws://127.0.0.1:8780` |
| *waiting for approval* | Approve it on the Devices page (step 7) |
| The Echo won't pair | Make sure it's online with Alexa (it answers "Alexa, what time is it?"), and that the computer's Bluetooth is on. In the Alexa app, under the Echo's **Bluetooth Devices**, you can pair from the app instead |

Settings for the agent go in `~/.config/jarvis-device/env`, one per line, for example `JARVIS_DEVICE_ARGS=--input-device 2`. Restart the agent after changing it. The [devices guide](devices.md#device-agent-options) lists every option.

## On Windows or a Mac

The installer is for Linux, and JARVIS hasn't been tried on Windows or macOS. If that's what you have:

- Run JARVIS itself in Docker Desktop, with the Docker Desktop changes described in [Docker](../deployment/docker.md) (no host networking, so publish port 8780). Docker Desktop hasn't been tested either.
- Install the device agent with Python, as in [Docker: microphones and speakers](../deployment/docker.md#microphones-and-speakers), and start it with `--controller ws://127.0.0.1:8780`.
- Pair the Echo in the computer's Bluetooth settings. On Windows and macOS, `jarvis-device --list-devices` shows it by name, so you can also choose it with `--output-device`.

A spare laptop with Ubuntu installed is the route that matches what has been tested.
