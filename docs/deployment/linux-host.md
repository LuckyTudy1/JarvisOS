# Installing JARVIS on a Linux computer

The "JARVIS host" is the always-on computer that runs `jarvisd`: speech recognition, speech
synthesis, the wake word, Claude calls, timers, automations and the Control Centre. Microphones
and speakers (an Echo Dot, or `jarvis-device` on any Linux machine) connect to it over your home
network.

> **What has been tested.** `deploy/install.sh` was run end to end on a clean Debian 12
> container (x86_64, Python 3.11, no systemd), and jarvisd then ran from `/opt/jarvis` as the
> `jarvis` user. The systemd units were checked with `systemd-analyze verify`. It has **not**
> yet been run on a Raspberry Pi or on a machine with systemd running. See the
> [final implementation report](../reports/final-implementation-report.md) for the details.

## What you need

| | Minimum | Recommended |
|---|---|---|
| Computer | 64-bit Linux: Raspberry Pi 4/5, a mini PC, or an old laptop | Something that is on all the time anyway |
| Operating system | Debian 12 or 13, Raspberry Pi OS **64-bit** (Trixie or Bookworm), or Ubuntu 22.04+ | |
| Python | 3.11 | 3.11–3.13 |
| Memory | 1 GB with `--no-voice` | 2 GB or more for local speech recognition |
| Disk | 2.5 GB free in `/opt` | |
| Network | Same home network as your devices | Wired Ethernet |

Ubuntu 22.04's own Python is 3.10, which is too old. Install Python 3.11 next to it first; the
installer finds it and uses it:

```bash
sudo apt install python3.11 python3.11-venv
```

32-bit Raspberry Pi OS can run JARVIS only with `--no-voice`, because the speech engines
publish no 32-bit ARM builds. Use the 64-bit image. On a Pi 4 or 5 the 32-bit system runs a
64-bit kernel, so the installer checks the system itself and stops with a message if it's
32-bit. For a Raspberry Pi, follow [the Raspberry Pi guide](raspberry-pi.md): it covers what to
buy and how to keep it running.

Memory use measured so far is in the
[benchmark report](../reports/benchmark-report.md). Only figures actually measured are there,
labelled with the machine they were measured on.

## Install

```bash
git clone <repository URL> jarvis-os
```

```bash
cd jarvis-os
```

See what the installer would do, without changing anything:

```bash
sudo deploy/install.sh --dry-run
```

Then install:

```bash
sudo deploy/install.sh
```

| Option | Effect |
|---|---|
| `--dry-run` | Print every command it would run, change nothing |
| `--yes` | Don't ask before installing Debian packages |
| `--device` | Also use this computer's microphone and speaker, as a JARVIS device |
| `--device-desktop` | The same, but in your desktop session, so a Bluetooth speaker (such as an Amazon Echo) can be the speaker. See [an Echo as JARVIS's speaker](../guides/echo-speaker.md) |
| `--device-only` | On a *second* machine (a spare Pi in another room): install only the microphone/speaker agent, no jarvisd. See [adding devices](../guides/devices.md) |
| `--no-voice` | Leave out the local speech engines (use a Wyoming server, or text only) |
| `--no-start` | Install, but don't start the service |

The installer:

- installs `python3-venv`, `ffmpeg` and `ca-certificates` (and `libportaudio2` with
  `--device` or `--device-desktop`), asking first;
- creates a `jarvis` system user with no login shell, in the `audio` group;
- installs JARVIS into a virtual environment in `/opt/jarvis/venv`;
- keeps all data in `/var/lib/jarvis`, readable only by `jarvis`;
- downloads the speech models into `/var/lib/jarvis/models` and checks their hashes (see
  `scripts/fetch_models.py`);
- installs and starts the `jarvisd` systemd service, then waits for it to answer.

It does **not** open firewall ports, change SSH or other security settings, touch an Echo
Dot, or ask for any account or API key. `deploy/uninstall.sh` reverses it.

## First run

Open `http://<computer>:8780` (the installer prints the address). Create the owner account:
a username, a password, and a PIN for confirming sensitive actions.

If you open the Control Centre from another computer, it asks for the one-time **setup code**,
which is in the service log:

```bash
sudo journalctl -u jarvisd | grep -i "setup code"
```

Then:

1. **Settings → General**: check the location, used for the weather.
2. **AI models**: add your Anthropic API key if you want Claude. Without one, JARVIS still does
   everything it can locally (timers, alarms, weather, news, music, unit conversion,
   smart-home commands) and says when a request needs Claude.
3. **Devices**: approve your microphones and speakers as they appear.
4. **Voice**: try the wake word and the "Did you say…?" training.

## Using this computer's microphone and speaker

Install with `--device`, or later:

```bash
sudo deploy/install.sh --device
```

The `jarvis-device` service finds JARVIS on the network and appears in **Devices** as pending.
Approve it there. For a Bluetooth speaker, use `--device-desktop` instead: see
[an Echo as JARVIS's speaker](../guides/echo-speaker.md). To choose a particular sound card
(`/opt/jarvis/venv/bin/jarvis-device --list-devices` lists them), edit `/etc/jarvis/jarvis-device.env`:

```bash
sudo nano /etc/jarvis/jarvis-device.env
```

```bash
sudo systemctl restart jarvis-device
```

To lock the link, choose **Issue link token** on the device in the Control Centre and save the token
to `/var/lib/jarvis-device/token`. Make the file owned by the device service and mode 0600.
Then turn on **Devices must present the link token issued to them** in Settings → Security.

## Everyday commands

```bash
sudo systemctl status jarvisd
```

```bash
sudo journalctl -u jarvisd -f
```

```bash
sudo systemctl restart jarvisd
```

The `jarvis` command-line client talks to the same API as the Control Centre:

```bash
/opt/jarvis/venv/bin/jarvis --help
```

## Settings

Most settings are changed in the Control Centre, which stores them in
`/var/lib/jarvis/config.yaml`. Anything can also be overridden with an environment variable in
`/etc/jarvis/jarvisd.env`, in the form `JARVIS__SECTION__KEY=value`, for example
`JARVIS__VOICE__ASR__MODEL=tiny.en`. Don't put API keys or passwords there. Add credentials
in the Control Centre, which encrypts them.

On a Raspberry Pi with 2 GB of memory, `tiny.en` speech recognition is lighter than the default
`base.en`. If you change the model, fetch it:

```bash
sudo -u jarvis JARVIS_DATA_DIR=/var/lib/jarvis /opt/jarvis/venv/bin/python /opt/jarvis/bin/fetch_models.py --whisper tiny.en
```

## Updating

Either:

- **Signed updates** (Updates page): JARVIS backs up its settings and database, installs the new
  release beside the current one, restarts, and returns to the previous release automatically if
  the new one doesn't come up healthy. See the [updates guide](../guides/updates.md).
- **From the source checkout**: run `git pull`, then run `sudo deploy/install.sh` again. It
  reinstalls in place and keeps your data.

## Backups

Everything that matters is in `/var/lib/jarvis`. The Updates page makes and restores backups of
the settings, database and encrypted credentials. Copy the `backups` folder somewhere else from
time to time. The encryption key, `secret.key`, is included in backups so that they can be
restored, so keep backup copies as private as the computer itself.

If jarvisd won't start, the recovery tool works without it:

```bash
sudo -u jarvis JARVIS_DATA_DIR=/var/lib/jarvis /opt/jarvis/venv/bin/jarvis-recovery status
```

## How the service is locked down

`deploy/systemd/jarvisd.service` runs JARVIS as the unprivileged `jarvis` user. Under systemd it
has no extra capabilities, a read-only view of the system except `/var/lib/jarvis`, no access to
home directories, only the sound devices, and only the network address families it needs. Files
it creates are private (`UMask=0077`). `jarvis-launch` starts the active release and rolls back
a release that keeps failing. systemd restarts JARVIS if it crashes, and also if it hangs: JARVIS
sends a heartbeat from its event loop, and if that stops for two minutes (`WatchdogSec=120`)
systemd restarts it, after JARVIS has logged where every thread was stuck. No core files are
written (`LimitCORE=0`).

The Control Centre is for your home network. By default the service accepts connections only
from private address ranges; Settings → Security shows the list. To change it, set
`JARVIS__SERVER__ALLOW_NETWORKS` in `/etc/jarvis/jarvisd.env`. For access from outside, use a
VPN such as WireGuard or Tailscale. Don't forward a router port to it.

### HTTPS (optional)

By default the Control Centre uses plain HTTP. On a network you don't fully trust, such as
shared Wi-Fi, someone could read a password or session cookie in transit. To use HTTPS, give
JARVIS a certificate and key. They can come from your own home CA, from `mkcert`, or be
self-signed. Store them as PEM files that the `jarvis` user can read, for example in
`/etc/jarvis/`. Then add to `/etc/jarvis/jarvisd.env`:

```
JARVIS__SERVER__TLS_CERTFILE=/etc/jarvis/jarvis.crt
JARVIS__SERVER__TLS_KEYFILE=/etc/jarvis/jarvis.key
```

and restart jarvisd. Then:

- the Control Centre is at `https://<computer>:8780`, and the session cookie is marked Secure;
- `jarvis-device` agents find it by mDNS and use `wss://`. For a certificate that isn't trusted
  system-wide, add `--cafile /path/to/jarvis.crt` to `JARVIS_DEVICE_ARGS`;
- for the `jarvis` command-line client, set `SSL_CERT_FILE` to the certificate if it isn't
  trusted system-wide;
- **Echo Dots:** the same port no longer accepts plain `ws://`. An EchoMuse device must be
  configured for TLS with your certificate, the upstream way. That combination hasn't been
  tested, so leave HTTPS off if you use an Echo Dot, until it has been.

The HTTPS path is covered by an automated test (`tests/test_tls.py`). It covers a self-signed
certificate, the Secure cookie and a `jarvis-device` link over `wss://`.

## Removing it

```bash
sudo deploy/uninstall.sh
```

That removes the program and the services and keeps your data. To delete the data, the
`jarvis` user and `/etc/jarvis` as well, add `--purge`; it asks you to type `delete` first.

## Troubleshooting

| Problem | Check |
|---|---|
| The installer stops at the Python check | `python3 -V` must be 3.11 or newer. |
| *jarvisd didn't come up* | `sudo journalctl -u jarvisd -n 50`. A port clash shows as *address already in use*: set `JARVIS__SERVER__PORT` in `/etc/jarvis/jarvisd.env`. |
| Voice page says a model is missing | Run the `fetch_models.py` command above. It prints what is missing and why. |
| Can't open the Control Centre from a phone | The phone must be on the same network. If your network isn't a private range, add it with `JARVIS__SERVER__ALLOW_NETWORKS` in `/etc/jarvis/jarvisd.env`. |
| Speech recognition is slow | Use `tiny.en`, or run faster-whisper on a bigger computer and point JARVIS at it as a Wyoming server. |
