# Troubleshooting

Start with these two. They answer most questions:

```bash
/opt/jarvis/venv/bin/jarvis diagnostics
```

```bash
sudo journalctl -u jarvisd -n 100
```

`diagnostics` (also in the Control Centre's Terminal) checks the database, the credential store, the internet, every service, Claude and the speech engines. The log is also on the **Logs** page, and in `/var/lib/jarvis/logs/jarvis.log`.

These commands assume the standard install on Linux ([linux-host.md](../deployment/linux-host.md)). For Docker, see [docker.md](../deployment/docker.md).

## The Control Centre

| Problem | What to do |
|---|---|
| The page doesn't load | `systemctl status jarvisd`. If it isn't running, the log says why. A port clash shows as *address already in use*: set `JARVIS__SERVER__PORT` in `/etc/jarvis/jarvisd.env` and restart it |
| It loads on the JARVIS computer but not on a phone | The phone must be on the same network, and the computer's firewall must allow port 8780. If your network doesn't use private addresses (192.168…, 10…, 172.16–31…), add it with `JARVIS__SERVER__ALLOW_NETWORKS` in `/etc/jarvis/jarvisd.env` |
| "too many attempts; wait a minute and try again" | Sign-ins are limited to 5 a minute. Wait a minute |
| Forgotten password | Stop JARVIS, then reset it with the recovery tool (below): `reset-password <username>`. Then sign in and set a new PIN under Settings → My account if you need to |
| Lost the setup code on a new install | `sudo journalctl -u jarvisd \| grep "setup code"`. It's printed at every start until the owner account exists |
| An approval won't go through | It may have expired (5 minutes by default): ask again. Approvals need an owner's or admin's password or PIN, entered in the Control Centre |

## Voice

| Problem | What to do |
|---|---|
| JARVIS doesn't respond to "Jarvis" | Is the device's microphone switched off (red ring)? Is the device online on the Devices page? Is the wake engine loaded (`voice status`)? If it rarely wakes, lower **Sensitivity threshold** on the Voice page, or for that device in Devices → Edit |
| It wakes when nobody said "Jarvis" | Raise **Sensitivity threshold** or **Frames needed in a row** on the Voice page, or the threshold for that device only |
| Two devices answer at once | One heard the wake word more than 250 ms after the other. Give the one that shouldn't answer a higher wake threshold, or lengthen the wait ([devices](devices.md#several-devices-in-earshot)) |
| It mishears the same words | Add a correction on the Voice page ("jervis" → "Jarvis") or the word to **Vocabulary**. Say "start voice training" to measure accuracy ([voice guide](voice.md#voice-training)) |
| Recognition is slow | Use `tiny.en` (`config set voice.asr.model tiny.en`, after fetching it: [linux-host.md](../deployment/linux-host.md#settings)). Or run speech recognition on a faster computer as a Wyoming server |
| Replies are a beep, not a voice | The Piper voice is missing. The Voice page says so. Run `fetch_models.py` ([linux-host.md](../deployment/linux-host.md#settings)) |
| The Voice page says a model is missing | Run `fetch_models.py`. It prints what is missing and why |

## Devices

| Problem | What to do |
|---|---|
| The device's log says *Could not find JARVIS on the network* | mDNS is blocked or not on this network. Set `JARVIS_DEVICE_ARGS="--controller ws://<jarvis-computer>:8780"` in `/etc/jarvis/jarvis-device.env` and `sudo systemctl restart jarvis-device` |
| *waiting for approval in the JARVIS Control Centre* | Approve it on the Devices page ([devices](devices.md#approving-a-device)) |
| *JARVIS refused this device's credentials* | Its link token is wrong or missing. Issue a new one on the Devices page, put it in `/var/lib/jarvis-device/token`, and restart `jarvis-device` |
| *link to … lost* | The network dropped or JARVIS restarted. The agent reconnects by itself, waiting up to 30 seconds between tries |
| No sound, or the wrong microphone | `/opt/jarvis/venv/bin/jarvis-device --list-devices` lists the microphones and speakers it can use. Pick one with `--input-device` / `--output-device` in `JARVIS_DEVICE_ARGS`. The `jarvis` user must be in the `audio` group (the installer does this) |
| *Couldn't open the speaker…* or *…the microphone…* | The device named in `--output-device` or `--input-device` isn't there, or is in use. Check it against `--list-devices`, or leave the option out to use the default |
| JARVIS talks from the computer, not a Bluetooth speaker or Echo | The system-wide service can't use Bluetooth: install with `--device-desktop`. Then make the speaker the desktop's sound output and restart the agent. See [an Echo as JARVIS's speaker](echo-speaker.md#when-something-doesnt-work) |
| A device shows *offline* | It hasn't been heard from for 60 seconds. Check it's powered and on the network. Alerts go to the other speakers meanwhile |

Device logs: `sudo journalctl -u jarvis-device -f`.

## Claude

The Control Centre's top bar and the AI models page say why Claude isn't available:

| Message | What to do |
|---|---|
| No Claude API credential is configured | Add an API key on the AI models page ([integrations](integrations.md#claude)) |
| The key is refused when you save it | Check you copied the whole key from the Anthropic Console, and that the account has credit. A Claude.ai subscription isn't an API key |
| This month's Claude spending limit … has been reached | Raise **Monthly spend limit** on the AI models page, or wait for next month. The figure is JARVIS's estimate; your bill is in the Anthropic Console |
| The monthly Claude spending limit is set to zero | Set a limit above 0 |
| JARVIS says a routine "needs Claude" | Routines don't use Claude unless you allow it for that action ([routines](automations.md#what-routines-are-allowed-to-do)) |

Everyday commands (timers, weather, music, smart home) never need Claude.

## Integrations

| Problem | What to do |
|---|---|
| "Home Assistant rejected the access token" | Create a new long-lived token in Home Assistant and save it again |
| "Home Assistant didn't respond properly" | Check the address works in a browser on the JARVIS computer. With a self-signed certificate, turn off **Verify the TLS certificate** only if you trust the network |
| "I'm not allowed to control …" | Tick it under **Choose devices**. Locks, alarms, sirens, doors, valves, water heaters and cameras can't be ticked |
| "I found 3 matches…" | Say the name more fully, give the device an alias, or say "lights" or "all" to mean all of them |
| Spotify won't play | Playback control needs Spotify Premium, and a Spotify app or speaker must be open somewhere |
| "I don't have an email address for …" | Add them under **Contacts** on the Email card |
| JARVIS won't read my calendar or email to someone | That's the privacy rule: see [integrations](integrations.md#calendars) |
| "I couldn't reach … Is the companion running?" | Start `jarvis_companion` on that computer, check its address on the Paired computers card, and that its firewall allows port 8790 from the JARVIS computer |
| "… rejected my credentials" (companion) | Pair it again with the secret `--show-pairing` prints |
| Signing in to Google, Microsoft or Spotify ends on a page that won't load | You're not on the JARVIS computer: paste that page's whole address into the box on the Accounts card |

## Updates and starting up

If an update doesn't come up healthy, JARVIS goes back to the previous version by itself. The Updates page's **History** says what happened.

If JARVIS won't start at all, use the **recovery tool**. It works on the data directly, with JARVIS stopped and without a network:

```bash
sudo systemctl stop jarvisd
```

```bash
sudo -u jarvis JARVIS_DATA_DIR=/var/lib/jarvis /opt/jarvis/venv/bin/jarvis-recovery check
```

| Command | What it does |
|---|---|
| `status` | Version, releases, pending update, backups |
| `check` | Checks the database, the configuration file and the credential store |
| `safe-mode on` | Next start runs without plugins or time- and event-triggered routines. Turn it off again with `safe-mode off` |
| `disable-plugins` | Turns every plugin off |
| `reset-config` | Moves the configuration aside, so JARVIS starts with the defaults |
| `rollback` | Goes back to the previous release and its backup |
| `backups`, `restore <name>` | Lists backups; restores one (making a backup of the current state first) |
| `reset-password <username>` | Sets a new password |

Then:

```bash
sudo systemctl start jarvisd
```

More detail: the [updates guide](updates.md#when-jarvis-wont-start-the-recovery-tool).

## Still stuck

Collect `jarvis diagnostics`, `jarvis-recovery status` and the last 100 log lines. Logs have secrets removed, but read them before sharing: they can contain names of your devices, rooms and calendars.
