# The Control Centre

The Control Centre is JARVIS's web dashboard. Open it in a browser on any computer or phone on your home network:

```
http://<jarvis-computer>:8780
```

It is only reachable from your own network (private addresses: `192.168.x.x`, `10.x.x.x` and so on). Don't forward port 8780 on your router. For HTTPS, see [linux-host.md](../deployment/linux-host.md#https-optional).

## First visit

1. The first visit asks for a **setup code**. It is printed in the `jarvisd` log:

   ```bash
   sudo journalctl -u jarvisd | grep "setup code"
   ```

2. Create the **owner** account: a username, a password of at least 10 characters with upper and lower case and a digit, and optionally a 4–8 digit **PIN**. The PIN is a quicker way to confirm approvals and security changes. It is never accepted by voice.
3. You're signed in. Sign-ins last 12 hours by default.

The setup code works once. After that, `jarvis setup` refuses, and new people are added under Settings → Household.

## The top bar

- **Live** means the page is receiving updates from JARVIS as they happen.
- **Claude connected / not connected** shows whether Claude can be used.
- **Quiet mode until 07:00** appears while quiet mode is on; **End** turns it off.
- **Approvals** lists actions waiting for an owner or admin: sending an email, installing a plugin or update, restoring a backup, changing permissions. The count shows how many are waiting, and a new request opens the list straight away. **Approve…** asks for your password or PIN; **Deny** refuses. Requests expire after 5 minutes by default.
- Your name and role, and **Sign out**.

## Pages

What you see depends on your role. Children and guests see only the pages they can use.

### Overview

- At the top: devices online, active timers, alarms and reminders, whether Claude is connected (with the default model and this month's estimated spend), and pending approvals.
- **System**: processor, memory and disk use, and how much memory JARVIS itself uses.
- **Ask Jarvis**: type a request exactly as you would say it. Simple requests are answered locally.
- **Services**: JARVIS's internal services and whether each is healthy.
- **Coming up**: timers, alarms and reminders, which you can cancel here.
- **Recent activity**: what JARVIS has done recently. It records the kind of request and the model used, never what was said.

### Devices

Approve, name, place and remove microphones and speakers; announce a message on them; and the software simulator. See the [devices guide](devices.md).

### AI models

The Claude connection and API key, routing, the monthly spend limit, the list of models and the default, usage over the last 31 days, and the tools Claude may use. See [integrations](integrations.md#claude).

### Voice

- **Preview the voice**: type something and press **Speak** to hear JARVIS's British voice.
- **Devices**: each connected device's state (listening, speaking…) and the last thing it heard. Only owners and admins see what was heard.
- Voice training: accuracy, **Test phrases**, **Recent examples**, **Corrections**, **Vocabulary**, and **Test recognition with a recording** (a WAV file you upload is transcribed and thrown away).
- Settings: **Wake word**, **Listening**, **Jarvis's voice and manner**, **Sounds and privacy**.

See the [voice guide](voice.md).

### Integrations

Home Assistant, calendars, email (and email contacts), paired computers, music and Spotify, and Google, Microsoft and Spotify accounts. See [integrations](integrations.md).

### Automations

Routines, the routine builder, examples and recent runs. See [routines](automations.md).

### Plugins

Installed plugins, what each may do, and switching them on and off. **Install a plugin** takes a folder on the JARVIS computer; nothing is installed until an owner approves it. Switching a plugin on asks for your password or PIN, because it gives the plugin the permissions its manifest lists. See the [plugins guide](plugins.md).

### Terminal

JARVIS's restricted command line. It is not a shell. See the [terminal guide](terminal.md).

### Logs

- **System log**: recent log lines, filtered by level, source or text. Secrets, tokens and API keys are removed before anything is written.
- **Audit trail**: every sign-in failure, permission change, approval and sensitive action, with who did it and from where.
- **Live events**: what JARVIS's services are telling each other, as it happens. Audio and secrets are never shown. What was said is shown only to owners and admins.

### Updates

The installed version, the update source, any available update, backups (made before every update, rollback and restore; the last ten are kept), and history. Installing, rolling back and restoring all need an approval. The **Echo Dot firmware** card is a reminder that JARVIS never changes an Echo Dot's own software. See the [updates guide](updates.md).

### Settings

| Tab | What's there |
|---|---|
| General | The assistant's name, units, time zone, and your **location** (town, country, and optionally latitude and longitude, used for weather and radio) |
| My account | Your display name, password (changing it signs you out everywhere), PIN, and **API tokens** for scripts and the `jarvis` command on other computers |
| Household | People and their roles. Adding someone, changing a role and the **Calendar & email** column all need your password or PIN. **Roles** explains what each role can do |
| Privacy & data | What JARVIS keeps, how long for, conversations, memories, **Export** (owners and admins, with your password or PIN), and **Delete data** by category |
| Security | Sign-in and approval limits; *Let anyone near a speaker hear calendar and email summaries*; device approval and link tokens. Every change here needs your password or PIN |
| Credentials | The names of stored credentials (never their values). Add them on the page for each service |
| Advanced | The full configuration, read-only. Credentials are never part of it |

## Roles

| Role | Can |
|---|---|
| Owner | Everything, including approvals, updates and managing other owners |
| Admin | Manage devices, routines, plugins and people (but not owners), approve actions |
| Member | Use JARVIS, make routines, train the voice, use the read-only terminal commands. Hears the linked calendar and email only if the owner ticks **Calendar & email** for them |
| Child | Voice, timers, music, and smart-home devices on the allow-list. No email, terminal or settings |
| Guest | Basic voice requests only |

Anyone speaking to a device, without signing in, gets limited voice permissions: no private information, settings or approvals. JARVIS can't tell voices apart, so it never treats a voice as proof of who is speaking.
