# Routines

A routine is a list of things JARVIS does when something starts it: a phrase you say, a time of day, or something that happens (an alarm being switched off, a device connecting). Build them on the **Automations** page. Owners, admins and members can create routines; children and guests can't.

Routines can't run programs or shell commands, can't loop, and can run at most 6 times a minute each.

## Building a routine

On the Automations page, press **New routine**, or **Use** next to one of the **Examples**. The editor has two tabs: **Builder**, which most people use, and **JSON**, which shows the same routine as text.

A routine has:

1. a **name**;
2. one or more **triggers**: what starts it;
3. optional **conditions**: all must be true, or the routine doesn't run;
4. **actions**, done in order (up to 40). Use the arrows to reorder them;
5. **Speak replies on**: the device that triggered it, every device, or one device you choose.

Turn **Enabled** off to keep a routine without it running.

### Triggers

| Trigger | Starts the routine when |
|---|---|
| When I say… | Someone says one of its phrases (up to 10) after "Jarvis". A routine's phrase takes over from JARVIS's own command with the same words, so a routine called "good morning" replaces the built-in morning briefing. Two routines can't share a phrase |
| At a time | It's that time (24-hour clock, the household's time zone), on the days you tick, or every day if you tick none |
| When something happens | A JARVIS event happens, such as `alarm.stopped`, `timer.finished`, `reminder.due`, `device.connected`, `device.disconnected`, `music.playing` or `quiet.changed`. **Only when** narrows it, for example `{"reason": "dismissed"}` so that snoozing an alarm doesn't count |
| Only when run by hand | You press **Run** on the Automations page |

Every routine can be started with **Run**, whatever its triggers.

### Conditions

| Condition | True when |
|---|---|
| Only between times | It's between the two times. The window can cross midnight (22:00 to 06:00) |
| Only on days | It's one of the ticked days |
| Only if a device is online | The device with that ID (shown on the Devices page) is connected |
| Only if music is (not) playing | Music is, or isn't, playing |
| Only if a home device is in a state | A Home Assistant entity, such as `binary_sensor.front_door`, is in that state (`on`, `off`, `home`…). Reading a state controls nothing, so any entity can be used here |

### Actions

| Action | Does |
|---|---|
| Say | Speaks your words |
| Announce on speakers | Plays the notification sound and speaks the words |
| Weather report | Today's or tomorrow's forecast |
| News headlines | Headlines from a category |
| Calendar agenda | Today's or tomorrow's events, **only if** you allow calendar summaries by voice (below) |
| Smart-home device | Turns a device on or off, or sets its brightness. Only devices on the Home Assistant allow-list ([integrations](integrations.md#home-assistant)) |
| Play music, Stop music | As if you'd said "play …" or "stop the music" |
| Set volume | Sets the volume on the routine's speaker, or on every speaker |
| Start a timer | A named timer, up to 24 hours |
| Wait | Pauses for up to 10 minutes before the next action |
| Run a voice command | Does anything you could say, such as "set an alarm for 7am" or "what's the time" |
| Run another routine | Runs a routine by name |
| Say when the next alarm is | "Your next alarm is at 7 a.m.", or that there isn't one |
| Quiet mode | Turns quiet mode on (until 07:00, or `voice.quiet_until`) or off. While it's on there are no chimes, speech is softer and *Announce on speakers* is skipped. Alarms and timers still ring |

If an action fails, the rest still run, and the run is marked *partial*. **Recent runs** shows what each action did.

## Routines by voice

Routines are built on the Automations page. By voice you can:

- run one: say its phrase, or "run the movie time routine";
- list them: "what routines do I have";
- turn one off and on again: "turn off the movie time routine", "turn on the movie time routine". A routine that is off doesn't run on its phrase, time or event until it's turned back on. Each change is in the audit trail.

Anyone near a speaker can do these, like setting a timer. Creating, changing and deleting routines needs the Control Centre.

## What routines are allowed to do

A routine runs with the same permissions as someone speaking to a device, whoever created it. So:

- it can't read private data. The calendar agenda action is skipped unless the owner has turned on *Let anyone near a speaker hear calendar and email summaries* in Settings → Security, because a routine is heard by whoever is near the speaker;
- smart-home actions obey the allow-list, and locks, alarms and other safety devices can never be controlled;
- anything that would need approval (sending an email, installing something) still needs it;
- a voice command that would need Claude is **skipped** (and the run log says so), unless you add `"allow_ai": true` to that action in the JSON tab. Claude's use is then counted against the monthly spend limit like any other question.

## Safety limits

- A routine never runs twice at the same time.
- Routines can start other routines only three deep, and never one that's already running in the chain, so A → B → A stops.
- An event-triggered routine ignores events caused by its own actions.
- Each routine runs at most 6 times a minute.

## Examples

**Good morning** (an example on the page): say "good morning"; JARVIS says good morning, gives the weather, today's agenda (if allowed) and three UK headlines.

**Goodnight** (the brief's bedtime routine): say "goodnight" or "good night"; the lights go off, music stops, JARVIS reads tomorrow's agenda (if allowed), says when the next alarm is, turns on quiet mode and says goodnight. Without a routine called Goodnight, "goodnight" still stops the music, says when the alarm is and turns on quiet mode.

**Weekday wake-up briefing**: when you switch off an alarm (not snooze it) between 05:00 and 10:00 on a weekday, JARVIS gives the weather and your agenda.

A routine in the JSON tab looks like this:

```json
{
  "name": "Movie time",
  "triggers": [{"type": "phrase", "phrases": ["movie time", "film night"]}],
  "conditions": [{"type": "time_between", "after": "17:00", "before": "23:30"}],
  "actions": [
    {"type": "smarthome", "target": "living room lights", "action": "brightness", "value": 20},
    {"type": "volume", "level": 30},
    {"type": "timer", "seconds": 7200, "name": "film"},
    {"type": "say", "text": "Enjoy the film."}
  ],
  "device": "trigger"
}
```
