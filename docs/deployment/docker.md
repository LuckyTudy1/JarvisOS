# Running JARVIS in Docker

Docker suits a computer that already runs containers, such as a home server or a NAS. On a
Raspberry Pi with nothing else on it, [`linux-host.md`](linux-host.md) is simpler and gives you
in-app updates.

> **What has been tested.** The image was built from `deploy/docker/Dockerfile` (x86_64,
> `python:3.12-slim-bookworm`) and run with host networking and a data volume. Tested in it:
> first-run setup, the bundled plugin and model list, a local question, the speech-model
> download and its hash checks, the voice loop-back test (WER 0%), and a restart that kept the
> data (`docker stop` took about 1 s). An image built with `--build-arg VOICE=` (no local speech
> engines, 1.05 GB) was also started on 4 December 2026: it reported the missing engines,
> completed setup and set a timer. The build used a test-only base image that trusts the
> development sandbox's HTTPS proxy. The shipped Dockerfile was otherwise unchanged. Not yet
> tested: arm64 builds, Docker Desktop, and Compose itself (the same image and settings were
> run with `docker run`).

## Build and start

From the repository root:

```bash
docker compose -f deploy/docker/compose.yaml up -d --build
```

The image includes the local speech engines and is about **1.9 GB** (measured, x86_64). For a
smaller image without them, use Wyoming speech servers or text only:

```bash
docker build -f deploy/docker/Dockerfile --build-arg VOICE= -t jarvis-os:latest .
```

Download the speech models into the data volume. This needs doing once; the hashes are
checked:

```bash
docker exec jarvis fetch_models.py
```

```bash
docker restart jarvis
```

### With the local AI model

The [local AI model](../guides/local-ai.md) needs llama.cpp, which is compiled while the image
is built (about 6 minutes on the 4-core x86_64 test machine; much longer on a Raspberry Pi). It
adds about 120 MB to the image (1.99 GB, measured, x86_64):

```bash
docker build -f deploy/docker/Dockerfile --build-arg LOCAL_AI=1 -t jarvis-os:latest .
```

Then download the model (about 1.9 GB, checked against its SHA-256) into the data volume, and
restart:

```bash
docker exec jarvis fetch_models.py --local-ai --no-speech
```

```bash
docker restart jarvis
```

llama.cpp is built for any processor of the build machine's architecture, not just the build
machine's own, so the image can be copied to another computer of the same kind. That costs some
speed; for the best speed on one computer, use the [Linux installer](linux-host.md) instead,
which builds llama.cpp for that processor.

> **Tested** on 4 December 2026 (x86_64): the image built, the model check passed inside the
> container, the model loaded in 2.2 s, and through the API it answered "What is the capital of
> France?" with "The capital of France is Paris.", spelt "necessary" with the spelling skill, and
> refused an essay because Claude wasn't connected. Not tested: arm64.

## First run

Open `http://<docker-host>:8780` and create the owner account. From another computer you'll
need the one-time setup code:

```bash
docker logs jarvis 2>&1 | grep -i "setup code"
```

## How the container is set up

| | |
|---|---|
| User | `jarvis` (unprivileged), not root |
| Data | the `jarvis-data` volume at `/data`: settings, database, encrypted credentials, models, backups |
| Network | `network_mode: host`. Echo Dots and `jarvis-device` find JARVIS by mDNS, and JARVIS sees real client addresses for its home-network-only check |
| Health | `HEALTHCHECK` calls `/api/v1/health` every 30 s |
| Time zone | `TZ: Europe/London` in `compose.yaml` |
| Updates | The in-app updater is off (`JARVIS_DEPLOYMENT=docker`). The Updates page still makes and restores backups |

Docker Desktop on macOS and Windows has no host networking. There, remove `network_mode`,
uncomment `ports`, and give devices the address by hand. JARVIS then sees every client as the
Docker gateway address, so its home-network-only check is weaker. Keep the port off the internet.

## Microphones and speakers

Don't pass `/dev/snd` into the container. Run `jarvis-device` on the host (or on any other
machine) instead, and approve it on the Devices page:

```bash
python3 -m venv ~/jarvis-device
```

```bash
~/jarvis-device/bin/pip install "<path to the repository>[device-audio]"
```

```bash
~/jarvis-device/bin/jarvis-device --controller ws://127.0.0.1:8780 --name living-room
```

## Updating

Rebuild (or pull) the image and recreate the container. The volume keeps your data, and the
database migrates when the new version starts:

```bash
git pull
```

```bash
docker compose -f deploy/docker/compose.yaml up -d --build
```

Make a backup on the Updates page first. To go back, rebuild the previous version and restore
that backup.

## Backups

The **Updates** page makes backups inside the volume. To copy them out:

```bash
docker cp jarvis:/data/backups ./jarvis-backups
```

A backup contains the encryption key for the stored credentials (see the
[updates guide](../guides/updates.md#backups)). Keep copies on encrypted storage.

## Recovery

```bash
docker stop jarvis
```

```bash
docker run --rm -it -v jarvis-data:/data --entrypoint jarvis-recovery jarvis-os:latest status
```

All the commands in the [updates guide](../guides/updates.md#when-jarvis-wont-start-the-recovery-tool)
work this way.
