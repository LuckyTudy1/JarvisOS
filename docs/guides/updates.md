# Updates, backups and recovery

This page covers updating the JARVIS software on the JARVIS computer. JARVIS never updates an
Echo Dot's firmware or emOS. That is a separate manual stage, described in
[`docs/deployment/echo-dot-2.md`](../deployment/echo-dot-2.md#updating-the-dot).

## How an update works

A JARVIS release is a `.tar.gz` package. Its `manifest.json` lists the version, the oldest
version it can upgrade from, the database schema, the Python packages it needs, and the
SHA-256 of every file. The manifest is signed with an **Ed25519** key.

When the owner installs an update from the **Updates** page:

1. **Approval.** Installing needs an approval. You confirm with your password or PIN. Nothing is
   ever installed automatically. *Check for updates daily* only looks, and tells you.
2. **Download.** The package must come over `https`, or from a folder on this computer. It is
   limited to 200 MB.
3. **Verify.** JARVIS checks the signature against its trusted keys, then every file's hash. It
   also checks the version rules: no downgrades, and the release must be able to upgrade from
   the running version. Any mismatch stops the update, and nothing changes.
4. **Back up.** JARVIS backs up the database, settings and encrypted credentials.
5. **Install beside the current release.** The new release is unpacked into
   `<data>/releases/<version>/`. The running release isn't touched.
6. **Switch and restart.** The `current` link is switched in one atomic step, and JARVIS
   restarts. Database migrations run when the new release starts.
7. **Health check.** The new release is on trial until it has run healthily for 90 seconds. If
   it fails to start three times, `jarvis-launch` switches back to the previous release, and
   the previous release restores the backup from step 4. The Updates page then says so, the
   **History** has an *auto-rollback* line, and that version isn't offered or installed again
   (a fixed release comes with a new version number).

The previous release is kept, so **Roll back** on the Updates page (also an approval) returns to
it and restores the backup taken before the update. After an automatic rollback there is no
**Roll back** button, because the only other release is the one that failed. `updates.keep_releases` sets how many
releases are kept (default 2).

Which install types can do this:

| Installed with | In-app updates |
|---|---|
| `deploy/install.sh` (systemd + `jarvis-launch`) | Yes |
| `pip install` and running `jarvisd` directly | Checks only. Install new versions with pip |
| Docker | No. Build or pull a new image and recreate the container; the `/data` volume is kept |

## Where updates come from

JARVIS doesn't contact any update server by default. **There is no official update channel
yet**, and no signing key ships with JARVIS. To get in-app updates you choose a source, and the
keys you trust:

- **Source** on the Updates page (`updates.source`): a folder on this computer, or an `https`
  URL, holding `index.json` and the packages. Changing it needs your password or PIN.
- **Trusted keys**: `*.pub` files in `config/update-keys/` (shipped, empty) or
  `<data>/update-keys/`. Adding a key there means trusting whoever holds the private key.

### Publishing your own releases

```bash
python scripts/release.py keygen --out ~/jarvis-signing
```

```bash
python scripts/release.py build --version 0.2.0 --key ~/jarvis-signing/jarvis-release.key --out dist/
```

```bash
python scripts/release.py index dist/
```

```bash
python scripts/release.py verify dist/jarvis-os-0.2.0.tar.gz --keys ~/jarvis-signing
```

Copy `~/jarvis-signing/jarvis-release.pub` into `<data>/update-keys/` on each JARVIS computer.
Keep the private key off the JARVIS computer and out of the repository (`*.key` is git-ignored).
Anyone who has it can publish updates that your JARVIS accepts.

## Backups

The Updates page lists backups and can make one at any time. Each backup holds:

- `jarvis.db`: users, routines, schedules, devices, memories, history;
- `config.yaml`;
- `secrets.enc` and `secret.key`: the encrypted credential store **and its key**, so that a
  restore works on a new computer.

Because the key is included, treat a backup as being as sensitive as the computer itself. The
backups folder is readable only by the JARVIS user (mode 0700, files 0600). If you copy backups
elsewhere, copy them only to encrypted storage. Restoring a backup is an approval action. JARVIS
backs up the current state first, so a restore can itself be undone.

Speech models, music and logs aren't in backups. Models can be downloaded again with
`scripts/fetch_models.py`.

## When JARVIS won't start: the recovery tool

`jarvis-recovery` works on the data directory directly, without jarvisd and without a network.
Stop the service first (`sudo systemctl stop jarvisd`). With the standard install, run it as the
`jarvis` user:

```bash
sudo -u jarvis JARVIS_DATA_DIR=/var/lib/jarvis /opt/jarvis/venv/bin/jarvis-recovery status
```

| Command | What it does |
|---|---|
| `status` | Version, active and previous release, pending update, backups |
| `check` | Checks the database's integrity, that the config file is valid and that the stored credentials can be read |
| `backups` / `backup [reason]` | Lists backups / makes one now |
| `restore <name>` | Restores a backup (asks first; makes a backup of the current state) |
| `rollback` | Switches to the previous release and restores the pre-update backup |
| `safe-mode on` / `off` | Next start runs without plugins or time- and event-triggered routines |
| `reset-config` | Moves `config.yaml` aside, so JARVIS starts with the defaults |
| `reset-password <user>` | Sets a new password for an account (prompts for it) |
| `disable-plugins` | Turns every plugin off |

Then start JARVIS again with `sudo systemctl start jarvisd`.

## What has been tested

Automated tests (`tests/test_updates.py`) cover signing, verification, tampered and wrong-key
packages, the version rules, installing, the trial period, automatic rollback after failed
starts, manual rollback, backups, restores and every recovery command. They use real packages
built with the same code as `scripts/release.py`, and they call the launcher's decision logic
directly.

On 3 December 2026 the whole path was also run with real processes in the development container
(x86_64, no systemd). A shell loop restarted `jarvis-launch` whenever it exited, standing in for
systemd's `Restart=always`. Two packages were built and signed with `scripts/release.py` from
this checkout, with only the version number changed:

- **0.1.0 → 0.1.1.** The check found 0.1.1, the install was approved with the password, a backup
  was made, and JARVIS restarted itself on 0.1.1. The settings, a second user, a running timer
  (same due time) and a memory were all still there. `config.yaml` and `secret.key` were
  byte-for-byte unchanged. 0.1.1 confirmed itself after 90 seconds.
- **0.1.1 → a deliberately broken 0.1.2** (it raises an error at start). It failed three times,
  `jarvis-launch` went back to 0.1.1 and restored the backup, and JARVIS was answering again
  about 4 seconds after the restart, with the same settings, users and timer.

That run found four problems, now fixed and tested
(`test_a_release_that_was_rolled_back_is_reported_and_not_offered_again`): the failed version
was offered again and could be reinstalled; it stayed the "previous" release, so **Roll back**
would have switched to it with the trial period off; the History didn't mention the rollback,
because the restored backup predates it; and the Updates page showed the installed releases
and the trial notice wrongly.

A full update of a systemd install on real hardware has not been run yet.
