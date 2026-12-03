"""Timers, alarms and reminders."""

from __future__ import annotations

from ..nlu.numbers import speak_duration, speak_time
from ..scheduler import SchedulerError, describe_recurrence
from .base import Reply, SkillContext, skill


def _who(ctx: SkillContext) -> str:
    return ctx.principal.username


def _approx(seconds: float) -> str:
    seconds = int(seconds)
    if seconds >= 120:
        seconds = int(round(seconds / 60.0)) * 60 if seconds < 3600 else seconds - seconds % 60
    return speak_duration(seconds)


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _label(item) -> str:
    return f"{item.name} timer" if item.name else "timer"


# ---------------------------------------------------------------------------- timers
@skill("timer.set", permission="scheduler.use")
async def timer_set(ctx: SkillContext) -> Reply:
    secs, name = ctx.slots.get("seconds"), ctx.slots.get("name")
    try:
        item = ctx.rt.scheduler.create_timer(secs, name, ctx.device_id, _who(ctx))
    except SchedulerError as exc:
        return Reply(str(exc), error=True)
    dur = speak_duration(secs)
    speech = f"{_cap(name)} timer set for {dur}." if name else f"Timer set for {dur}."
    return Reply(speech, data={"schedule": item.to_dict()})


def _pick_timer(ctx: SkillContext, verb: str):
    sch = ctx.rt.scheduler
    name = ctx.slots.get("name")
    timers = sch.list("timer")
    if name:
        item = sch.find("timer", name=name)
        return (item, None) if item else (None, f"You don't have a {name} timer.")
    if not timers:
        return None, "You don't have any timers running."
    if len(timers) == 1:
        return timers[0], None
    names = [t.name or speak_duration(t.duration_seconds or 0) for t in timers]
    ctx.conversation.pending = {"type": "slot", "intent": ctx.intent.name, "slot": "name"}
    return None, f"You have {len(timers)} timers: {', '.join(names[:-1])} and {names[-1]}. Which one should I {verb}?"


@skill("timer.query", permission="scheduler.use")
async def timer_query(ctx: SkillContext) -> Reply:
    sch = ctx.rt.scheduler
    if not ctx.slots.get("name"):
        timers = sch.list("timer")
        if len(timers) > 1:
            parts = [f"{_approx(t.remaining() or 0)} on the {_label(t)}" + (" (paused)" if t.state == "paused" else "")
                     for t in timers]
            return Reply("There's " + ", ".join(parts[:-1]) + " and " + parts[-1] + ".")
    item, problem = _pick_timer(ctx, "check")
    if not item:
        return Reply(problem, expect_follow_up=ctx.conversation.pending is not None)
    if item.state == "ringing":
        return Reply(f"Your {_label(item)} has finished.")
    paused = " It's paused." if item.state == "paused" else ""
    return Reply(f"About {_approx(item.remaining() or 0)} left on your {_label(item)}.{paused}")


@skill("timer.cancel", permission="scheduler.use")
async def timer_cancel(ctx: SkillContext) -> Reply:
    sch = ctx.rt.scheduler
    if ctx.slots.get("all"):
        n = sch.cancel_all("timer")
        return Reply(f"Cancelled {n} timer{'s' if n != 1 else ''}." if n else "You don't have any timers running.")
    ringing = [t for t in sch.ringing() if t.kind == "timer"]
    if ringing and not ctx.slots.get("name"):
        sch.dismiss(ringing[0].id)
        return Reply("")
    item, problem = _pick_timer(ctx, "cancel")
    if not item:
        return Reply(problem, expect_follow_up=ctx.conversation.pending is not None)
    sch.cancel(item.id)
    return Reply(f"{_cap(_label(item))} cancelled.")


@skill("timer.pause", permission="scheduler.use")
async def timer_pause(ctx: SkillContext) -> Reply:
    item, problem = _pick_timer(ctx, "pause")
    if not item:
        return Reply(problem, expect_follow_up=ctx.conversation.pending is not None)
    try:
        ctx.rt.scheduler.pause(item.id)
    except SchedulerError as exc:
        return Reply(str(exc))
    return Reply(f"{_cap(_label(item))} paused with {_approx(item.remaining() or 0)} left.")


@skill("timer.resume", permission="scheduler.use")
async def timer_resume(ctx: SkillContext) -> Reply:
    item, problem = _pick_timer(ctx, "resume")
    if not item:
        return Reply(problem, expect_follow_up=ctx.conversation.pending is not None)
    try:
        item = ctx.rt.scheduler.resume(item.id)
    except SchedulerError as exc:
        return Reply(str(exc))
    return Reply(f"{_cap(_label(item))} resumed.")


@skill("timer.list", permission="scheduler.use")
async def timer_list(ctx: SkillContext) -> Reply:
    timers = ctx.rt.scheduler.list("timer")
    if not timers:
        return Reply("You don't have any timers running.")
    parts = [f"a {_label(t)} with {_approx(t.remaining() or 0)} left" for t in timers]
    return Reply(f"You have {len(timers)} timer{'s' if len(timers) > 1 else ''}: " + "; ".join(parts) + ".",
                 data={"timers": [t.to_dict() for t in timers]})


# ---------------------------------------------------------------------------- alarms
@skill("alarm.set", permission="scheduler.use")
async def alarm_set(ctx: SkillContext) -> Reply:
    when, rec = ctx.slots.get("when"), ctx.slots.get("recurrence")
    if not when:
        ctx.conversation.pending = {"type": "slot", "intent": "alarm.set", "slot": "when", "recurrence": rec}
        return Reply("What time should I set the alarm for?", expect_follow_up=True)
    try:
        item = ctx.rt.scheduler.create_alarm(when, rec, None, ctx.device_id, _who(ctx))
    except SchedulerError as exc:
        return Reply(str(exc), error=True)
    rec_text = describe_recurrence(rec)
    when_text = speak_time(item.local_due(), ctx.now()) if not rec else speak_time(item.local_due())
    return Reply(f"Alarm set for {when_text}{' ' + rec_text if rec_text else ''}.", data={"schedule": item.to_dict()})


@skill("alarm.cancel", permission="scheduler.use")
async def alarm_cancel(ctx: SkillContext) -> Reply:
    sch = ctx.rt.scheduler
    if sch.dismiss():
        return Reply("")
    if ctx.slots.get("all"):
        n = sch.cancel_all("alarm")
        return Reply(f"Cancelled {n} alarm{'s' if n != 1 else ''}." if n else "You don't have any alarms set.")
    when = ctx.slots.get("when")
    item = sch.find("alarm", when=when) if when else sch.find("alarm")
    alarms = sch.list("alarm")
    if item is None:
        if not alarms:
            return Reply("You don't have any alarms set.")
        if when:
            return Reply(f"You don't have an alarm at {speak_time(when)}.")
        times = [speak_time(a.local_due(), ctx.now()) for a in alarms]
        ctx.conversation.pending = {"type": "slot", "intent": "alarm.cancel", "slot": "when"}
        return Reply(f"You have alarms at {', '.join(times[:-1])} and {times[-1]}. Which one should I cancel?",
                     expect_follow_up=True)
    sch.cancel(item.id)
    return Reply(f"Your {speak_time(item.local_due(), ctx.now())} alarm is cancelled.")


@skill("alarm.list", permission="scheduler.use")
async def alarm_list(ctx: SkillContext) -> Reply:
    alarms = ctx.rt.scheduler.list("alarm")
    if not alarms:
        return Reply("You don't have any alarms set.")
    parts = [speak_time(a.local_due(), ctx.now()) + (f" ({describe_recurrence(a.recurrence)})" if a.recurrence else "")
             for a in alarms]
    if len(parts) == 1:
        return Reply(f"You have one alarm, at {parts[0]}.")
    return Reply(f"You have {len(parts)} alarms: {', '.join(parts[:-1])} and {parts[-1]}.",
                 data={"alarms": [a.to_dict() for a in alarms]})


@skill("alarm.snooze", permission="scheduler.use")
async def alarm_snooze(ctx: SkillContext) -> Reply:
    try:
        ctx.rt.scheduler.snooze(seconds=ctx.slots.get("seconds"))
    except SchedulerError as exc:
        return Reply(str(exc))
    mins = (ctx.slots.get("seconds") or ctx.rt.config.scheduler.default_snooze_minutes * 60) / 60
    return Reply(f"Snoozing for {speak_duration(mins * 60)}.")


# ---------------------------------------------------------------------------- reminders
@skill("reminder.set", permission="scheduler.use")
async def reminder_set(ctx: SkillContext) -> Reply:
    when, msg, rec = ctx.slots.get("when"), ctx.slots.get("message", "your reminder"), ctx.slots.get("recurrence")
    if not when:
        ctx.conversation.pending = {"type": "slot", "intent": "reminder.set", "slot": "when", "message": msg,
                                    "recurrence": rec}
        return Reply("When should I remind you?", expect_follow_up=True)
    try:
        item = ctx.rt.scheduler.create_reminder(when, msg, rec, ctx.device_id, _who(ctx))
    except SchedulerError as exc:
        return Reply(str(exc), error=True)
    rec_text = describe_recurrence(rec)
    at = speak_time(item.local_due(), ctx.now() if not rec else None)
    return Reply(f"Okay, I'll remind you to {msg} at {at}{' ' + rec_text if rec_text else ''}."
                 if not msg.startswith("you ") else f"Okay, I'll remind you that {msg} at {at}.",
                 data={"schedule": item.to_dict()})


@skill("reminder.list", permission="scheduler.use")
async def reminder_list(ctx: SkillContext) -> Reply:
    items = ctx.rt.scheduler.list("reminder")
    if not items:
        return Reply("You don't have any reminders.")
    parts = [f"{r.message} at {speak_time(r.local_due(), ctx.now())}" for r in items[:5]]
    more = f", and {len(items) - 5} more" if len(items) > 5 else ""
    return Reply(f"You have {len(items)} reminder{'s' if len(items) > 1 else ''}: " + "; ".join(parts) + more + ".",
                 data={"reminders": [r.to_dict() for r in items]})


@skill("reminder.cancel", permission="scheduler.use")
async def reminder_cancel(ctx: SkillContext) -> Reply:
    sch = ctx.rt.scheduler
    if ctx.slots.get("all"):
        n = sch.cancel_all("reminder")
        return Reply(f"Cancelled {n} reminder{'s' if n != 1 else ''}." if n else "You don't have any reminders.")
    q = (ctx.slots.get("query") or "").replace("the ", "").strip()
    item = sch.find("reminder", name=q) if q else sch.find("reminder")
    if item is None:
        items = sch.list("reminder")
        if not items:
            return Reply("You don't have any reminders.")
        return Reply(f"I'm not sure which reminder you mean. You have {len(items)}. Try saying which one, for "
                     "example 'cancel the bins reminder'.")
    sch.cancel(item.id)
    return Reply(f"Okay, I've cancelled the reminder to {item.message}.")
