"""Smart home, routines, computer companion, calendar and email.

These skills call integrations by name through ``rt.integrations``. When an integration is
not linked they say so plainly rather than pretending to act.
"""

from __future__ import annotations

from ..nlu.numbers import speak_time
from .base import Reply, SkillContext, skill


def _integration(ctx: SkillContext, name: str):
    reg = getattr(ctx.rt, "integrations", None)
    return reg.get(name) if reg else None


@skill("smarthome.power", "smarthome.brightness", "smarthome.colour", "smarthome.state",
       permission="smarthome.control")
async def smarthome(ctx: SkillContext) -> Reply:
    ha = _integration(ctx, "homeassistant")
    if ha is None or not ha.configured():
        return Reply("Smart-home control isn't set up yet. Link Home Assistant in the Control Centre and choose "
                     "which devices I'm allowed to control.")
    return await ha.handle_intent(ctx)


@skill("routine.run")
async def routine(ctx: SkillContext) -> Reply:
    engine = getattr(ctx.rt, "automations", None)
    name = ctx.slots.get("name", "")
    if engine is not None:
        res = await engine.run_by_phrase(name, ctx)
        if res is not None:
            return res
    if name == "good morning":
        return await _good_morning(ctx)
    if name == "goodnight":
        return await _goodnight(ctx)
    return Reply(f"I don't have a routine called {name}. You can create one in the Control Centre.")


async def _good_morning(ctx: SkillContext) -> Reply:
    from .core import spoken_date

    rt, now = ctx.rt, ctx.now()
    parts = [f"Good morning. It's {speak_time(now)} on {spoken_date(now.date())}."]
    try:
        w = await rt.weather.answer("today", "general", None)
        parts.append(w["speech"])
    except Exception:  # noqa: BLE001 - a briefing should never fail because one source is down
        parts.append("I couldn't get the weather.")
    reminders = [r for r in rt.scheduler.list("reminder") if r.local_due() and r.local_due().date() == now.date()]
    if reminders:
        parts.append(f"You have {len(reminders)} reminder{'s' if len(reminders) > 1 else ''} today, the first at "
                     f"{speak_time(reminders[0].local_due())}: {reminders[0].message}.")
    return Reply(" ".join(parts))


async def _goodnight(ctx: SkillContext) -> Reply:
    rt = ctx.rt
    if rt.music.state != "stopped":
        await rt.music.stop()
    nxt = rt.scheduler.next_alarm()
    alarm = f" Your alarm is set for {speak_time(nxt.local_due(), ctx.now())}." if nxt else " You don't have an alarm set."
    return Reply(f"Goodnight.{alarm}")


@skill("computer.open", "computer.stats", "computer.lock", permission="computer.control")
async def computer(ctx: SkillContext) -> Reply:
    comp = _integration(ctx, "companion")
    if comp is None or not comp.configured():
        return Reply("No computer is paired with me yet. Install the JARVIS companion on your computer and pair "
                     "it in the Control Centre.")
    return await comp.handle_intent(ctx)


@skill("calendar.agenda", permission="calendar.read")
async def calendar(ctx: SkillContext) -> Reply:
    cal = _integration(ctx, "calendar")
    if cal is None or not cal.configured():
        return Reply("No calendar is linked yet. You can add one in the Control Centre.")
    return await cal.handle_intent(ctx)


@skill("email.check", permission="email.read")
async def email_check(ctx: SkillContext) -> Reply:
    mail = _integration(ctx, "email")
    if mail is None or not mail.configured():
        return Reply("No email account is linked yet. You can add one in the Control Centre.")
    return await mail.handle_intent(ctx)


@skill("email.draft", permission="voice.use")
async def email_draft(ctx: SkillContext) -> Reply:
    mail = _integration(ctx, "email")
    if mail is None or not mail.configured():
        return Reply("No email account is linked yet. You can add one in the Control Centre.")
    return await mail.handle_intent(ctx)
