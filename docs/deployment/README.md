# Deploying JARVIS OS

JARVIS has two parts:

- **The JARVIS host**: an always-on computer on your home network that runs `jarvisd` (speech,
  Claude, timers, automations, the Control Centre).
- **Devices**: the microphones and speakers you talk to. This can be `jarvis-device` on any
  Linux machine, or an Echo Dot (2nd Gen) after the owner-approved stage.

| You want to… | Read |
|---|---|
| Run it on a Raspberry Pi that's always on (recommended) | [raspberry-pi.md](raspberry-pi.md): what to buy, setting it up, keeping it running |
| Install on a mini PC, old laptop or your own Linux computer | [linux-host.md](linux-host.md) |
| Run it in Docker on a home server or NAS | [docker.md](docker.md) |
| Use an Echo Dot (2nd Gen) as a device | [echo-dot-2.md](echo-dot-2.md): an owner-approved stage, **not yet performed on a real unit** |
| Update, back up or recover | [../guides/updates.md](../guides/updates.md) |
| Check real hardware | [../testing/hardware-acceptance-checklist.md](../testing/hardware-acceptance-checklist.md) |

For development, run it straight from a checkout:

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -e ".[voice-local,dev]"
```

```bash
.venv/bin/python scripts/fetch_models.py --data-dir ./var
```

```bash
.venv/bin/jarvisd --data-dir ./var
```
