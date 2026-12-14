# Connecting Claude, accounts and services

Everything here is optional. JARVIS works without any of it: timers, alarms, reminders, the time, unit conversion, music from your own files and smart-home control on your network all run on the JARVIS computer.

Credentials (API keys, tokens, app passwords, pairing secrets) are typed into the Control Centre and stored encrypted on the JARVIS computer. They are never shown again, never written to the configuration, and never sent to Claude. Only owners and admins can add or remove them.

## Claude

Claude is the only language model JARVIS uses. Until you add a key, JARVIS says so when a question needs Claude, and everything else keeps working.

### Adding the key

JARVIS needs a **Claude API key**. It never uses your claude.ai sign-in: Anthropic only allows that for its own apps.

**With Claude Max** (or Ultra, or a Team plan), the API is paid for by monthly API credit that comes with the plan: US$100 a month with Max, as of December 2026 ([Anthropic's page](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers)).

1. On claude.ai, open **Settings → Billing**. In the **API credits** section, choose the Claude Console organisation that should get the credit, and link it. If you don't have one yet, create a free account at the Claude Console first. A plan can only be linked to one organisation, and you can't change it yourself afterwards, so pick the one you'll use for JARVIS.
2. In the Claude Console, in that organisation, create an **API key**, and copy it.
3. In the Control Centre, open **AI models → Claude connection**, paste the key into **Anthropic API key** and save. JARVIS checks it with Anthropic before saving.
4. The badge at the top of the Control Centre changes to *Claude connected*.

The credit doesn't roll over: what's left expires at the end of each billing period. **If it runs out, Claude stops answering until next month's credit arrives** (JARVIS says "The Claude API account has no remaining credit"), and nothing is charged, unless you've bought extra credit or turned on auto-reload in the Console. Leave auto-reload off if you don't want to pay more.

**Without one of those plans**, buy prepaid credit in the Claude Console instead, then follow steps 2 to 4.

JARVIS never buys credits or changes your Anthropic account. **This has not yet been tested with a real key**: everything about Claude was tested against a simulated API ([final report](../reports/final-implementation-report.md)).

### Which model answers

| Level | Model | Used for |
|---|---|---|
| 1 Local | none | Everyday commands, sums and spellings, answered on the JARVIS computer. Nothing leaves the house |
| 2 Default | the newest Haiku | Open questions and conversation |
| 3 Advanced | Sonnet | Only when you ask: "use Sonnet for this: plan a week of dinners" |
| 4 Deep | Opus | Only when you ask: "use Opus for this…" or "think hard about…" |

JARVIS never moves to a bigger model by itself. "What model are you using" tells you the current one. The models come from `config/models.yaml`, plus any newer ones JARVIS finds through Anthropic's Models API; nothing is hard-coded. To change the default, use **Default model** on the AI models page.

### Spending

**Monthly spend limit** on the AI models page is US$1.00 by default. JARVIS estimates the cost of each request from its token counts and stops calling Claude when the month's estimate reaches the limit. 0 turns Claude off. It's a safety net on top of your Anthropic credit: with Max's monthly credit you can raise it, for example to US$10, and still stay well inside the credit. The estimate is not your bill: check the Anthropic Console for what you were actually charged. `ai usage` in the [terminal](terminal.md) shows the same figures.

### What Claude can do

Claude can ask JARVIS for information through **tools**, listed on the AI models page: the time, weather, news headlines, Wikipedia look-ups, your timers, alarms and reminders, setting a timer, smart-home state and control (allowed devices only), calendar events and unread email senders and subjects. Plugins you enable can add more.

Each tool checks the permissions of the person asking, so a guest's question can't read the calendar. Claude has no tool for the shell, files, settings, sending email or installing anything. Web pages, emails and calendar entries are passed to Claude marked as untrusted content, and Claude is told not to follow instructions in them.

### What is sent to Anthropic

For each question: the assistant's name, your town, the date and time, the signed-in person's name if any, up to 20 memories ("remember that…"), the conversation so far (text only, at most 10 exchanges, forgotten after 2 minutes of silence), and the results of any tools Claude used. Audio is never sent. Anthropic's own [privacy policy](https://www.anthropic.com/legal/privacy) applies.

## Weather

Open-Meteo, free and with no account. Set your town in Settings → General; add latitude and longitude there if the town's name is ambiguous. Temperatures are in °C and wind in mph (`config set weather.wind_unit kmh` to change). Forecasts are cached for 15 minutes.

"What's the weather like tomorrow", "will it rain today", "weather in Leeds this weekend".

## News

BBC and Guardian RSS feeds, by category: general, UK, world, technology, AI, gaming, sport and science. "What's the news", "technology headlines". Feeds can be changed with `config set news.feeds.technology "[https://example.com/feed.xml]"`.

## Search

"Look up the Battle of Hastings" asks Wikipedia, then DuckDuckGo's instant answers, and says which one answered. Without Claude, a plain question such as "who was Ada Lovelace" or "what is a quasar" is looked up the same way; questions about you, or anything longer, still need Claude. Turn look-ups off with `config set integrations.search_enabled false`.

## Music

The **Music** card on the Integrations page shows what's available.

| Source | Needs | Say |
|---|---|---|
| Internet radio | Nothing. BBC stations have built-in names; others are found through the free Radio Browser directory | "play Radio 4", "play some jazz on the radio" |
| Your music files | A folder of MP3, FLAC, Ogg, Opus, M4A, AAC or WAV files the `jarvis` user can read: `config set music.library_paths "[/srv/music]"` | "play some jazz from my music", "play the album Blue" |
| Podcasts | An RSS address: `config set music.podcasts "{the archers: https://…/rss}"` | "play the archers podcast" |
| Spotify | Spotify **Premium**, and the Spotify account linked under Accounts (below) | "play Radiohead on Spotify" |

Music plays on the device you asked, or on the JARVIS computer's speaker with `config set music.player host`. The default source when you don't name one is radio (`music.default_source`: `radio`, `local` or `spotify`). Favourite stations: `config set music.favourite_stations "[{name: Jazz FM, url: https://…}]"`.

Spotify controls playback on your Spotify apps and speakers; JARVIS can't stream Spotify's audio itself. Choose which Spotify device it uses with `config set integrations.spotify_device "Kitchen speaker"`.

"Pause", "next", "what's playing", "shuffle on", "volume 5", "stop the music".

## Home Assistant

JARVIS controls smart-home devices through [Home Assistant](https://www.home-assistant.io/) on your network.

1. In Home Assistant, open your profile → Security → **Long-lived access tokens** and create one.
2. On the Integrations page, **Home Assistant**: enter the address (`http://homeassistant.local:8123`) and the token, then **Save and test**.
3. Press **Choose devices**, tick the ones JARVIS may control, and confirm with your PIN or password. **Nothing can be controlled until you do.**

Some kinds of device can **never** be controlled by voice or Claude, whatever you tick: locks, alarm panels, sirens, covers (garage doors, blinds), valves, water heaters and cameras. Locks, alarms and sirens can't be unblocked at all.

"Turn off the kitchen lights", "set the lounge lamp to 30 percent", "is the landing light on". Without a room, "turn off the lights" means the lights in the room of the device you spoke to ([devices guide](devices.md#rooms)). If a name matches several devices, JARVIS asks which one, unless you said "lights" or "all".

To give a device a spoken name of your own: `config set integrations.homeassistant.aliases "{big light: light.lounge_ceiling}"`. The device must still be ticked.

## Calendars

Calendars are read-only. Owners and admins hear them; a member hears them only if you tick **Calendar & email** for them in Settings → Household. Anyone speaking to a device hears them only if you turn on *Let anyone near a speaker hear calendar and email summaries* in Settings → Security.

- **Any calendar with a secret iCal address** (Google, Outlook, Apple, Proton…): on the **Calendars** card enter a name and the address, then **Add iCal**. The address is stored as a credential, because anyone with it can read the calendar.
- **Google or Microsoft calendars**: link the account under **Accounts** (below), and its calendars appear automatically.

"What's on my calendar today", "what am I doing tomorrow", "any meetings".

## Email

JARVIS reads only who sent your unread messages and their subjects, never the messages themselves. It can draft an email, but **every email waits for approval** under **Approvals** at the top of the Control Centre, where an owner or admin approves it with a PIN or password. Who hears email summaries follows the same rules as calendars.

On the **Email** card, choose how to sign in:

- **App password (IMAP/SMTP)**: create an app password in your mail provider's security settings (never use your main password) and enter it with your address. Add the IMAP and SMTP servers if JARVIS can't work them out.
- **Google or Microsoft account (OAuth)**: enter your address and link the account under **Accounts**.

Google's and Microsoft's mail permissions cover the whole mailbox, even though JARVIS only reads senders and subjects. See the [security review](../reports/security-privacy-review.md#residual-risks) if that matters to you.

**Contacts**, at the bottom of the Email card, are the names you can use by voice: "send an email to mum saying I'll be late". You can also say a full address.

"Do I have any new emails", "check my inbox".

## Accounts: Google, Microsoft and Spotify

These use each provider's official sign-in (OAuth with PKCE). You create a free app in the provider's developer console, so JARVIS uses your app and your account, not someone else's.

1. In the developer console (Google Cloud, Microsoft Entra, or the Spotify Developer Dashboard), create an app. Register the **redirect URI** the Accounts card shows: `http://127.0.0.1:8780/api/v1/oauth/callback` on a standard install.
2. On the provider's card under **Accounts (OAuth)**, enter the app's **Client ID**, and the **client secret** if the provider gives one, then **Save app details**.
3. Press **Connect Google** (or Microsoft, or Spotify) and sign in.

Signing in from another computer: the provider sends you back to `127.0.0.1`, which on your computer isn't JARVIS, so the page won't load. Copy the whole address from the browser's address bar and paste it into the box on the Accounts card.

**Disconnect** deletes the tokens on the JARVIS computer. To revoke JARVIS's access at the provider too, use the link the card shows.

## Paired computers

The **JARVIS companion** is a small program for your Windows, macOS or Linux computer. It lets JARVIS open apps from a list you control, lock the screen, and report CPU, memory and disk use. It accepts only signed requests for those few actions, and never runs a command it was sent.

1. Copy the `companion` folder of this repository to the computer and run it with Python 3.10 or later (it needs nothing else, except `psutil` for the stats):

   ```bash
   PYTHONPATH=companion python3 -m jarvis_companion
   ```

   The first time, it creates its configuration (`~/.config/jarvis-companion/config.json`, or `%APPDATA%\jarvis-companion\config.json` on Windows, readable only by you) and prints a name, an address and a pairing secret. `--show-pairing` prints them again.
2. On the Integrations page, **Paired computers**: enter the name, `http://<the computer's address>:8790` and the secret, then **Pair**.
3. Allow the computer's firewall to accept connections on port 8790 from the JARVIS computer only.

To choose which apps JARVIS may open, edit `apps` in the companion's configuration and restart it: each entry is a spoken name and the exact program to start, for example `"spotify": ["spotify"]`. To accept requests only from the JARVIS computer, put its address in `allowed_clients`. To stop JARVIS locking the screen, set `allow_lock` to false.

"Open Firefox on the study PC", "lock my computer", "how much memory is my computer using".

The companion's requests are signed, not encrypted: someone watching your network can see which app was opened, but can't send their own commands.
