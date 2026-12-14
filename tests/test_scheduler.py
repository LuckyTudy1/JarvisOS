"""Timers, alarms and reminders: persistence, DST handling, firing and restart recovery."""

import asyncio
from datetime import datetime, timedelta, UTC
from zoneinfo import ZoneInfo

import pytest

from jarvis.db import iso, utcnow
from jarvis.scheduler import SchedulerError, localise, next_occurrence

LONDON = ZoneInfo("Europe/London")


def test_timer_lifecycle(runtime):
    sch = runtime.scheduler
    t = sch.create_timer(600, "pasta")
    assert t.state == "active" and 599 <= t.remaining() <= 600
    with pytest.raises(SchedulerError):
        sch.create_timer(60, "pasta")  # duplicate name
    paused = sch.pause(t.id)
    assert paused.state == "paused" and paused.due_at is None and paused.remaining_seconds in (599, 600)
    resumed = sch.resume(t.id)
    assert resumed.state == "active" and resumed.due_at is not None
    assert sch.find("timer", name="pasta").id == t.id
    sch.cancel(t.id)
    assert sch.list("timer") == []
    with pytest.raises(SchedulerError):
        sch.create_timer(0)
    with pytest.raises(SchedulerError):
        sch.create_timer(90000)


def test_localise_handles_dst_gap_and_overlap():
    # 29 March 2026: clocks go forward at 01:00 GMT -> 01:30 local does not exist
    gap = localise(datetime(2026, 3, 29).date(), datetime(2026, 3, 29, 1, 30).time(), LONDON)
    assert gap.astimezone(UTC) == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
    assert gap.hour == 2 and gap.minute == 30  # rings at the first valid instant after the gap
    # 25 October 2026: 01:30 happens twice -> first occurrence (BST)
    overlap = localise(datetime(2026, 10, 25).date(), datetime(2026, 10, 25, 1, 30).time(), LONDON)
    assert overlap.astimezone(UTC) == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)


def test_recurring_alarm_keeps_wall_clock_time_across_clock_change():
    # Daily 07:00 alarm across the end of BST (25 Oct 2026)
    before = datetime(2026, 10, 24, 7, 30, tzinfo=LONDON)
    first = next_occurrence("07:00", "Europe/London", {"type": "daily"}, before)
    assert first == datetime(2026, 10, 25, 7, 0, tzinfo=LONDON).astimezone(UTC)
    assert first.hour == 7  # 07:00 GMT on the 25th
    prev = next_occurrence("07:00", "Europe/London", {"type": "daily"}, datetime(2026, 10, 23, 8, 0, tzinfo=LONDON))
    assert prev.hour == 6  # 07:00 BST on the 24th is 06:00 UTC
    # Weekdays: Friday evening -> Monday
    fri = datetime(2026, 12, 4, 20, 0, tzinfo=LONDON)
    mon = next_occurrence("06:45", "Europe/London", {"type": "weekdays"}, fri)
    assert mon.astimezone(LONDON).weekday() == 0 and mon.astimezone(LONDON).strftime("%H:%M") == "06:45"
    weekly = next_occurrence("09:00", "Europe/London", {"type": "weekly", "days": [2]}, fri)
    assert weekly.astimezone(LONDON).weekday() == 2


def test_alarm_and_reminder_creation(runtime):
    sch = runtime.scheduler
    when = datetime.now(LONDON) + timedelta(hours=2)
    alarm = sch.create_alarm(when)
    assert alarm.local_time == when.strftime("%H:%M")
    with pytest.raises(SchedulerError):
        sch.create_alarm(when)  # duplicate
    with pytest.raises(SchedulerError):
        sch.create_alarm(datetime.now(LONDON) - timedelta(minutes=5))
    rec = sch.create_alarm(when + timedelta(minutes=1), {"type": "daily"})
    assert rec.recurrence == {"type": "daily"}
    rem = sch.create_reminder(when, "put the bins out")
    assert rem.message == "put the bins out"
    assert sch.next_alarm().id == alarm.id
    assert sch.find("alarm", when=when).id == alarm.id
    assert sch.cancel_all("alarm") == 2


async def test_timer_fires_rings_and_dismisses(runtime):
    sch = runtime.scheduler
    seen = []
    runtime.events.subscribe("timer.finished", lambda e: seen.append(e.data))
    runtime.events.subscribe("alarm.stopped", lambda e: seen.append(("stopped", e.data["reason"])))
    t = sch.create_timer(1, "eggs")
    task = asyncio.create_task(sch.run())
    try:
        for _ in range(60):
            await asyncio.sleep(0.05)
            if seen:
                break
        assert seen and seen[0]["name"] == "eggs"
        assert sch.get(t.id).state == "ringing"
        dismissed = sch.dismiss()
        assert [d.id for d in dismissed] == [t.id]
        assert sch.get(t.id).state == "done"
        await asyncio.sleep(0)
        assert ("stopped", "dismissed") in seen
    finally:
        task.cancel()


async def test_reminder_fires_once(runtime):
    sch = runtime.scheduler
    due = []
    runtime.events.subscribe("reminder.due", lambda e: due.append(e.data["message"]))
    item = sch.create_reminder(datetime.now(LONDON) + timedelta(seconds=1), "check the oven")
    task = asyncio.create_task(sch.run())
    try:
        for _ in range(60):
            await asyncio.sleep(0.05)
            if due:
                break
        await asyncio.sleep(0.2)
        assert due == ["check the oven"]
        assert sch.get(item.id).state == "done"
    finally:
        task.cancel()


def test_snooze(runtime):
    sch = runtime.scheduler
    alarm = sch.create_alarm(datetime.now(LONDON) + timedelta(hours=1))
    sch._save(alarm.id, state="ringing")
    snoozed = sch.snooze(seconds=300)
    assert snoozed.state == "active" and snoozed.snooze_count == 1
    assert 290 <= (snoozed.due_at - utcnow()).total_seconds() <= 300
    with pytest.raises(SchedulerError):
        sch.snooze()  # nothing ringing now


def test_missed_items_are_reported_not_dropped(runtime):
    sch = runtime.scheduler
    alarm = sch.create_alarm(datetime.now(LONDON) + timedelta(hours=1))
    daily = sch.create_alarm(datetime.now(LONDON) + timedelta(hours=1, minutes=1), {"type": "daily"})
    # simulate a power cut: both fell due an hour ago
    past = iso(utcnow() - timedelta(hours=1))
    runtime.db.execute("UPDATE schedules SET due_at = ? WHERE id IN (?, ?)", (past, alarm.id, daily.id))
    sch.recover_after_restart()
    assert sch.get(alarm.id).state == "missed"
    rescheduled = sch.get(daily.id)
    assert rescheduled.state == "active" and rescheduled.due_at > utcnow()
    missed = sch.take_missed_announcements()
    assert {m["id"] for m in missed} == {alarm.id, daily.id}
    assert sch.take_missed_announcements() == []


async def test_clock_jump_reports_missed_instead_of_ringing_hours_late(runtime):
    """A Raspberry Pi has no battery-backed clock: after a power cut it starts with an old time
    and corrects it from the internet later. An alarm the clock jumps past by hours is missed,
    not rung now; one only a minute late still rings."""
    sch = runtime.scheduler
    seen = []
    runtime.events.subscribe("alarm.ringing", lambda e: seen.append(("ringing", e.data["id"])))
    runtime.events.subscribe("schedule.missed", lambda e: seen.append(("missed", e.data["id"])))
    seven = sch.create_alarm(datetime.now(LONDON) + timedelta(hours=1))
    just_now = sch.create_alarm(datetime.now(LONDON) + timedelta(hours=1, minutes=1))
    task = asyncio.create_task(sch.run())
    try:
        await asyncio.sleep(0.05)
        assert seen == []
        # The clock jumps forward while JARVIS runs: one alarm is now 2 hours overdue, the other 1 minute.
        runtime.db.execute("UPDATE schedules SET due_at = ? WHERE id = ?", (iso(utcnow() - timedelta(hours=2)), seven.id))
        runtime.db.execute("UPDATE schedules SET due_at = ? WHERE id = ?", (iso(utcnow() - timedelta(minutes=1)), just_now.id))
        for _ in range(60):
            await asyncio.sleep(0.05)
            if len(seen) == 2:
                break
        assert sorted(seen) == [("missed", seven.id), ("ringing", just_now.id)]
        assert sch.get(seven.id).state == "missed"
        assert sch.get(just_now.id).state == "ringing"
        assert [m["id"] for m in sch.take_missed_announcements()] == [seven.id]
    finally:
        task.cancel()


async def test_missed_after_a_clock_jump_is_announced_on_a_connected_device(runtime):
    said = []

    class Pipe:
        async def announce(self, text):
            said.append(text)

    runtime.devices.pipelines["kitchen"] = Pipe()
    sch = runtime.scheduler
    alarm = sch.create_alarm(datetime.now(LONDON) + timedelta(hours=1))
    runtime.db.execute("UPDATE schedules SET due_at = ? WHERE id = ?", (iso(utcnow() - timedelta(hours=2)), alarm.id))
    task = asyncio.create_task(sch.run())
    try:
        for _ in range(60):
            await asyncio.sleep(0.05)
            if said:
                break
        assert len(said) == 1 and said[0].startswith("While I was offline, I missed an alarm at ")
        assert sch.take_missed_announcements() == []
    finally:
        task.cancel()
        runtime.devices.pipelines.pop("kitchen", None)


def test_schedules_api(owner_client):
    r = owner_client.post("/api/v1/schedules/timers", json={"seconds": 300, "name": "tea"})
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    assert owner_client.post(f"/api/v1/schedules/{tid}/pause").json()["state"] == "paused"
    assert owner_client.post(f"/api/v1/schedules/{tid}/resume").json()["state"] == "active"
    at = (datetime.now(LONDON) + timedelta(days=1)).replace(hour=7, minute=0, second=0, microsecond=0)
    r = owner_client.post("/api/v1/schedules/alarms", json={"at": at.isoformat(), "recurrence": {"type": "weekdays"}})
    assert r.status_code == 200, r.text
    r = owner_client.post("/api/v1/schedules/reminders", json={"at": at.replace(tzinfo=None).isoformat()})
    assert r.status_code == 400  # needs a message
    items = owner_client.get("/api/v1/schedules").json()
    assert {i["kind"] for i in items} == {"timer", "alarm"}
    out = owner_client.post("/api/v1/terminal/exec", json={"command": "timers list"}).json()
    assert "tea" in out["output"]


async def test_timers_alarms_and_reminders_survive_a_restart(runtime, data_dir):
    """Acceptance criterion: alarms and timers survive software restarts. A second JARVIS on the
    same data directory finds them active, with the same due times, and keeps counting down."""
    from jarvis.runtime import JarvisRuntime

    sch = runtime.scheduler
    timer = sch.create_timer(600, "pasta")
    at = (datetime.now(LONDON) + timedelta(days=1)).replace(hour=7, minute=0, second=0, microsecond=0)
    alarm = sch.create_alarm(at, {"type": "weekdays"})
    reminder = sch.create_reminder(at + timedelta(hours=12), "put the bins out")
    runtime.db.close()

    rt2 = JarvisRuntime(data_dir, environ=dict(runtime.environ), configure_logs=False, enable_network_services=False)
    try:
        await rt2.scheduler.start()
        for before in (timer, alarm, reminder):
            after = rt2.scheduler.get(before.id)
            assert after.state == "active" and after.due_at == before.due_at, before.kind
        assert rt2.scheduler.find("timer", name="pasta").remaining() <= 600
        assert rt2.scheduler.get(alarm.id).recurrence == {"type": "weekdays"}
        assert rt2.scheduler.take_missed_announcements() == []
    finally:
        rt2.db.close()
