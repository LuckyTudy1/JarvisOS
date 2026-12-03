# The JARVIS terminal

The terminal is a list of JARVIS commands. It is **not a shell**: it can't run programs, read or delete files, install software or change security settings. Each command checks the permission it needs, and its output has secrets removed. Claude can't use the terminal at all.

There are two ways in, and both run the same commands:

- the **Terminal** page in the Control Centre: ↑/↓ for history, Tab to complete, Ctrl+L to clear. History is kept only in that browser tab, and only the commands you typed, never their output;
- the `jarvis` command on the JARVIS computer.

## The `jarvis` command

After installing, it is at `/opt/jarvis/venv/bin/jarvis` (in development, `.venv/bin/jarvis`).

```bash
/opt/jarvis/venv/bin/jarvis login
```

It asks for your username and password and keeps the session token in `~/.config/jarvis/cli.json`. Then:

```bash
/opt/jarvis/venv/bin/jarvis status
```

```bash
/opt/jarvis/venv/bin/jarvis
```

With no command it starts an interactive terminal (`jarvis>`) with Tab completion. Type `exit` to leave.

| Option or command | Meaning |
|---|---|
| `--url http://host:8780` | A JARVIS on another computer (or set `JARVIS_URL`). Default: `http://127.0.0.1:8780` |
| `--format json` or `--format yaml` | Machine-readable output, for scripts |
| `login [username]`, `logout` | Sign in and out |
| `setup` | Create the owner account on a new installation, using the setup code from the `jarvisd` log |

Typing `jarvis` in front of a command is allowed in the Control Centre too: `jarvis status` and `status` are the same.

## Who can use what

`help` lists only the commands you're allowed to run. Members can use the read-only commands. Children and guests can't use the terminal. Owners and admins can use everything.

Commands that change something are written to the audit trail, which you can read with `audit`.

## Commands

### General

| Command | Does |
|---|---|
| `help`, `help <text>` | List commands, or search them: `help timer` |
| `version` | JARVIS OS version |

### System

| Command | Does | Who |
|---|---|---|
| `status` | Overall status: services, devices, Claude, speech engines | Members and up |
| `diagnostics` | Checks the database, the credential store, the internet, each service, Claude and the speech engines, and says which pass | Members and up |
| `services list` | Internal services and their state | Members and up |
| `services restart <name>` | Restart one internal service | Owners and admins |
| `network status` | Addresses, Control Centre URLs, whether the internet is reachable | Members and up |
| `logs [text] [--level=WARNING] [--source=jarvis.voice] [--limit=30]` | Recent log lines, optionally filtered | Owners and admins |
| `audit` | Security audit trail: refused sign-ins, approvals, and changes to settings, accounts, devices, plugins and integrations | Owners and admins |
| `config show [section.key]` | Settings (credentials are never part of them) | Members and up |
| `config set <section.key> <value>` | Change a setting, for example `config set voice.wake.threshold 0.6` | Owners and admins |

`config set` refuses security settings (`security`, `server`, `plugins`, `devices`, where updates come from, and which smart-home devices JARVIS may control). Change those in Settings, which asks for your password or PIN.

### Assistant

| Command | Does | Who |
|---|---|---|
| `ask "<request>"` | Ask JARVIS something exactly as if you'd said it: `ask "what's the weather tomorrow"`, `ask "use Sonnet for this: explain DNS"` | Everyone with voice access |
| `memory list` | What JARVIS was asked to remember | Members and up |

### Claude

| Command | Does | Who |
|---|---|---|
| `models list` | Known Claude models, their routing level, whether they can think, and which is the default | Members and up |
| `models current` | The default model and the routing levels | Members and up |
| `models discover` | Ask Anthropic's Models API for new Claude models (needs the API key) | Owners and admins |
| `ai usage` | Claude requests and tokens over the last 31 days, and the **estimated** spend this month against the limit | Members and up |

### Information, music and schedules

| Command | Does |
|---|---|
| `weather [place] [--day=tomorrow]` | Forecast from Open-Meteo |
| `news [general|uk|world|technology|ai|gaming|sport|science] [--count=5]` | Headlines |
| `music status`, `music stop` | What's playing; stop it |
| `timers list`, `alarms list`, `reminders list` | Active ones; `--all` includes finished ones |
| `schedules cancel <id>` | Cancel a timer, alarm or reminder by the ID in the list |

### Devices, plugins, users

| Command | Does | Who |
|---|---|---|
| `devices list` | Devices, rooms, whether they're online | Members and up |
| `plugins list`, `plugins info <id>` | Plugins, whether they're on, and what each may do | Members and up |
| `users list` | Household accounts and roles | Owners and admins |
| `approvals list` | Actions waiting for approval | Members and up |

### Voice

| Command | Does | Who |
|---|---|---|
| `voice status` | Which wake, recognition and speech engines are loaded | Members and up |
| `voice test [phrase]` | Speak a phrase with Piper and recognise it with Whisper, to check both work | Members and up |
| `voice train` | Training statistics, and how to train ([voice guide](voice.md)) | Members and up |

### Updates and backups

| Command | Does | Who |
|---|---|---|
| `update status` | Version, release, channel and update source | Members and up |
| `update check` | Look for a newer signed release | Members and up |
| `update install <version>` | Ask to install it. **This only creates an approval request**; an owner or admin approves it under **Approvals** at the top of the Control Centre, with a PIN or password | Owners and admins |
| `update rollback` | Ask to go back to the previous release (also needs approval) | Owners and admins |
| `backup create [reason]`, `backup list` | Make a backup now; list backups | Owners and admins; members can list |

See the [updates guide](updates.md).

### Background tasks

| Command | Does |
|---|---|
| `tasks list [--all]` | Background jobs, such as research you asked for ("Jarvis, research heat pumps") |
| `tasks cancel <id>` | Stop one |

## Things the terminal deliberately can't do

- run a program or shell command;
- read, write or delete files;
- install plugins or software, or approve anything;
- change security settings, passwords, PINs or permissions;
- show credentials, even to the owner.

Plugins add voice commands, not terminal commands. `plugins info <id>` lists a plugin's voice commands and permissions ([plugins guide](plugins.md)).
