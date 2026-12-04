"""Built-in conversational basics: stop/cancel/repeat, time and date, greetings, help, status."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..nlu import maths
from ..nlu.numbers import speak_time
from .base import Reply, SkillContext, skill

WORLD_CLOCKS = {
    "new york": "America/New_York", "los angeles": "America/Los_Angeles", "chicago": "America/Chicago",
    "toronto": "America/Toronto", "paris": "Europe/Paris", "berlin": "Europe/Berlin", "madrid": "Europe/Madrid",
    "rome": "Europe/Rome", "dublin": "Europe/Dublin", "amsterdam": "Europe/Amsterdam", "athens": "Europe/Athens",
    "moscow": "Europe/Moscow", "dubai": "Asia/Dubai", "delhi": "Asia/Kolkata", "mumbai": "Asia/Kolkata",
    "india": "Asia/Kolkata", "singapore": "Asia/Singapore", "hong kong": "Asia/Hong_Kong", "beijing": "Asia/Shanghai",
    "tokyo": "Asia/Tokyo", "japan": "Asia/Tokyo", "sydney": "Australia/Sydney", "melbourne": "Australia/Melbourne",
    "auckland": "Pacific/Auckland", "new zealand": "Pacific/Auckland", "london": "Europe/London",
    "edinburgh": "Europe/London", "cardiff": "Europe/London", "belfast": "Europe/London",
}


def ordinal(n: int) -> str:
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def spoken_date(d) -> str:
    return f"{d.strftime('%A')} the {ordinal(d.day)} of {d.strftime('%B %Y')}"


@skill("wake.only")
async def wake_only(ctx: SkillContext) -> Reply:
    return Reply("Yes?", expect_follow_up=True)


@skill("control.stop")
async def stop(ctx: SkillContext) -> Reply:
    rt = ctx.rt
    stopped = rt.scheduler.dismiss()
    if stopped:
        return Reply("", data={"dismissed": [s.id for s in stopped]})
    if rt.music.state in ("playing", "paused"):
        await rt.music.stop()
    return Reply("")


@skill("control.cancel")
async def cancel(ctx: SkillContext) -> Reply:
    ctx.conversation.pending = None
    return Reply("Okay.")


@skill("control.repeat")
async def repeat(ctx: SkillContext) -> Reply:
    last = ctx.conversation.last_response
    return Reply(last) if last else Reply("I haven't said anything yet.")


@skill("confirm.yes", "confirm.no")
async def stray_confirmation(ctx: SkillContext) -> Reply:
    return Reply("There's nothing waiting for a yes or no at the moment.")


@skill("time.now")
async def time_now(ctx: SkillContext) -> Reply:
    place = ctx.slots.get("place")
    if place:
        tzname = WORLD_CLOCKS.get(place.strip().lower())
        if not tzname:
            return Reply(f"I don't know the time zone for {place}.")
        now = datetime.now(ZoneInfo(tzname))
        return Reply(f"It's {speak_time(now)} in {place.title()}.")
    return Reply(f"It's {speak_time(ctx.now())}.")


@skill("date.today")
async def date_today(ctx: SkillContext) -> Reply:
    offset = ctx.slots.get("offset_days", 0)
    d = (ctx.now() + timedelta(days=offset)).date()
    return Reply(f"{'Tomorrow is' if offset == 1 else 'Today is'} {spoken_date(d)}.")


@skill("smalltalk.thanks")
async def thanks(ctx: SkillContext) -> Reply:
    return Reply("You're welcome.")


@skill("smalltalk.greeting")
async def greeting(ctx: SkillContext) -> Reply:
    h = ctx.now().hour
    part = "morning" if h < 12 else "afternoon" if h < 18 else "evening"
    return Reply(f"Good {part}. How can I help?", expect_follow_up=True)


@skill("smalltalk.identity")
async def identity(ctx: SkillContext) -> Reply:
    name = ctx.rt.config.general.assistant_name
    ok, _ = ctx.rt.ai.available()
    brain = "Claude, made by Anthropic, for questions I can't answer myself" if ok else \
        "my built-in skills (Claude isn't connected yet)"
    return Reply(f"I'm {name}, your home assistant. I run on your own computer and use {brain}.")


@skill("help")
async def help_(ctx: SkillContext) -> Reply:
    return Reply("I can set timers, alarms and reminders, tell you the time, weather and news, play radio, "
                 "podcasts and your own music, control approved smart-home devices and answer questions using "
                 "Claude. Say 'use Sonnet for this' for harder questions. The Control Centre has everything else.")


@skill("system.status", permission="system.read")
async def status(ctx: SkillContext) -> Reply:
    rt = ctx.rt
    services = await rt.supervisor.status()
    bad = [s["name"] for s in services if s["state"] not in ("running", "finished")]
    ok, reason = rt.ai.available()
    parts = ["All systems are running normally." if not bad else f"These services have problems: {', '.join(bad)}."]
    parts.append(f"Claude is connected, using {rt.ai.default_model().display_name}." if ok
                 else "Claude isn't available, so I'm using built-in skills only.")
    online = [c for c in rt.devices.connections.values() if c.online]
    parts.append(f"{len(online)} device{'s' if len(online) != 1 else ''} connected.")
    nxt = rt.scheduler.next_alarm()
    if nxt:
        parts.append(f"Your next alarm is at {speak_time(nxt.local_due(), ctx.now())}.")
    return Reply(" ".join(parts), data={"services": services, "ai_available": ok, "ai_reason": reason})


@skill("maths.calculate")
async def calculate(ctx: SkillContext) -> Reply:
    return Reply(maths.answer(ctx.intent.slots["expression"]), intent="maths.calculate")


def spell_out(word: str) -> str:
    """'necessary' -> 'N, E, C, E, double S, A, R, Y', the way it's said in Britain."""
    names = {"'": "apostrophe", "-": "hyphen"}
    out: list[str] = []
    i = 0
    while i < len(word):
        ch = word[i]
        if ch.isalpha() and i + 1 < len(word) and word[i + 1] == ch:
            out.append(f"double {ch.upper()}")
            i += 2
            continue
        out.append(names.get(ch, ch.upper()))
        i += 1
    return ", ".join(out)


@skill("words.spell")
async def spell(ctx: SkillContext) -> Reply:
    word = ctx.intent.slots["word"]
    return Reply(f"{word.capitalize()} is spelt {spell_out(word)}.", intent="words.spell", data={"word": word})
