"""Persistent timers, alarms and reminders.

Everything is stored in SQLite as UTC instants plus, for alarms and recurring reminders, the
wall-clock time and IANA timezone they were set in. Recurrences are recomputed in local time
with :mod:`zoneinfo`, so "7am every weekday" stays 7am across BST/GMT changes. A wall-clock
time that does not exist on a spring-forward day (e.g. 01:30) rings at the first valid instant
after it; an ambiguous autumn time rings once, at its first occurrence.

Nothing is silently discarded after a power cut: items that fell due while JARVIS was off are
marked ``missed`` and announced once the system is back. So are items the clock jumps past by
more than :data:`TOO_LATE_TO_RING` (a computer with no battery-backed clock, such as a Raspberry
Pi, starts with an old time after a power cut and corrects it once it reaches the internet).
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, UTC
from typing import Any
from zoneinfo import ZoneInfo

from .db import Database, iso, parse_iso, utcnow
from .events import EventBus
from .services import Service

log = logging.getLogger("jarvis.scheduler")

ACTIVE = "active"
PAUSED = "paused"
RINGING = "ringing"
DONE = "done"
CANCELLED = "cancelled"
MISSED = "missed"
LIVE_STATES = (ACTIVE, PAUSED, RINGING)
KINDS = ("timer", "alarm", "reminder")
MAX_TIMER_SECONDS = 24 * 3600
MISSED_TIMER_GRACE = timedelta(seconds=30)
# Ringing this late is worse than saying it was missed. It happens when the clock jumps forward:
# a Raspberry Pi has no battery-backed clock, so after a power cut it starts with an old time and
# corrects it from the internet a little later.
TOO_LATE_TO_RING = timedelta(minutes=5)


class SchedulerError(Exception):
    pass


@dataclass
class Item:
    id: int
    kind: str
    name: str | None
    message: str | None
    state: str
    due_at: datetime | None
    duration_seconds: int | None
    remaining_seconds: int | None
    recurrence: dict | None
    local_time: str | None
    tz: str
    sound: str | None
    device_id: str | None
    snooze_count: int
    created_by: str | None
    created_at: datetime

    @classmethod
    def from_row(cls, row: dict) -> "Item":
        return cls(
            id=row["id"], kind=row["kind"], name=row["name"], message=row["message"], state=row["state"],
            due_at=parse_iso(row["due_at"]) if row["due_at"] else None,
            duration_seconds=row["duration_seconds"], remaining_seconds=row["remaining_seconds"],
            recurrence=json.loads(row["recurrence"]) if row["recurrence"] else None,
            local_time=row["local_time"], tz=row["tz"], sound=row["sound"], device_id=row["device_id"],
            snooze_count=row["snooze_count"], created_by=row["created_by"], created_at=parse_iso(row["created_at"]),
        )

    def remaining(self, now: datetime | None = None) -> float | None:
        if self.state == PAUSED:
            return float(self.remaining_seconds or 0)
        if self.due_at is None:
            return None
        return max(0.0, (self.due_at - (now or utcnow())).total_seconds())

    def local_due(self) -> datetime | None:
        return self.due_at.astimezone(ZoneInfo(self.tz)) if self.due_at else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "kind": self.kind, "name": self.name, "message": self.message, "state": self.state,
            "due_at": iso(self.due_at) if self.due_at else None,
            "local_due": self.local_due().isoformat() if self.due_at else None,
            "remaining_seconds": self.remaining(), "duration_seconds": self.duration_seconds,
            "recurrence": self.recurrence, "local_time": self.local_time, "tz": self.tz, "sound": self.sound,
            "device_id": self.device_id, "snooze_count": self.snooze_count, "created_by": self.created_by,
            "created_at": iso(self.created_at),
        }


def localise(d: date, t: time, tz: ZoneInfo) -> datetime:
    """Wall-clock date+time -> aware datetime, resolving DST gaps forward and overlaps to the first."""
    naive = datetime.combine(d, t)
    aware = naive.replace(tzinfo=tz, fold=0)
    round_trip = aware.astimezone(UTC).astimezone(tz)
    if round_trip.replace(tzinfo=None) != naive:
        # Non-existent local time (spring forward): use the instant the clocks jumped to.
        return round_trip
    return aware


def next_occurrence(local_time: str, tz_name: str, recurrence: dict | None, after: datetime) -> datetime:
    """Next instant strictly after ``after`` at ``local_time`` matching ``recurrence``."""
    tz = ZoneInfo(tz_name)
    hh, mm = (int(x) for x in local_time.split(":"))
    t = time(hh, mm)
    start = after.astimezone(tz).date()
    for offset in range(0, 15):
        d = start + timedelta(days=offset)
        if not _day_matches(d, recurrence):
            continue
        candidate = localise(d, t, tz)
        if candidate > after:
            return candidate.astimezone(UTC)
    raise SchedulerError("could not compute the next occurrence")


def _day_matches(d: date, recurrence: dict | None) -> bool:
    if not recurrence:
        return True
    kind = recurrence.get("type")
    wd = d.weekday()
    if kind == "daily":
        return True
    if kind == "weekdays":
        return wd < 5
    if kind == "weekends":
        return wd >= 5
    if kind == "weekly":
        return wd in set(recurrence.get("days") or [])
    return True


def describe_recurrence(recurrence: dict | None) -> str:
    if not recurrence:
        return ""
    kind = recurrence.get("type")
    if kind == "daily":
        return "every day"
    if kind == "weekdays":
        return "every weekday"
    if kind == "weekends":
        return "at weekends"
    if kind == "weekly":
        names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        days = [names[d] + "s" for d in recurrence.get("days") or []]
        return "on " + (" and ".join(days) if len(days) <= 2 else ", ".join(days[:-1]) + " and " + days[-1])
    return ""


class Scheduler(Service):
    name = "scheduler"
    description = "Timers, alarms and reminders"
    critical = True

    def __init__(self, db: Database, events: EventBus, config_getter):
        self.db = db
        self.events = events
        self._config = config_getter
        self._wake = asyncio.Event()
        self._missed_announcements: list[dict] = []

    # ------------------------------------------------------------------ helpers
    @property
    def tz_name(self) -> str:
        return self._config().general.timezone

    def _row(self, item_id: int) -> Item:
        row = self.db.query_one("SELECT * FROM schedules WHERE id = ?", (item_id,))
        if not row:
            raise SchedulerError("No such timer, alarm or reminder.")
        return Item.from_row(row)

    def _save(self, item_id: int, **values: Any) -> Item:
        values["updated_at"] = utcnow()
        if "recurrence" in values and isinstance(values["recurrence"], dict):
            values["recurrence"] = json.dumps(values["recurrence"])
        self.db.update("schedules", "id", item_id, values)
        self._wake.set()
        item = self._row(item_id)
        self.events.publish_nowait("schedule.updated", item.to_dict(), source="scheduler")
        return item

    def _insert(self, **values: Any) -> Item:
        now = utcnow()
        values.setdefault("tz", self.tz_name)
        values.setdefault("state", ACTIVE)
        values.update(created_at=now, updated_at=now)
        if isinstance(values.get("recurrence"), dict):
            values["recurrence"] = json.dumps(values["recurrence"])
        item_id = self.db.insert("schedules", values)
        self._wake.set()
        item = self._row(item_id)
        self.events.publish_nowait("schedule.created", item.to_dict(), source="scheduler")
        return item

    # ------------------------------------------------------------------ creation
    def create_timer(self, seconds: float, name: str | None = None, device_id: str | None = None,
                     created_by: str | None = None) -> Item:
        seconds = int(round(seconds))
        if seconds <= 0:
            raise SchedulerError("A timer needs a duration.")
        if seconds > MAX_TIMER_SECONDS:
            raise SchedulerError("Timers can run for up to 24 hours. For longer, set an alarm or a reminder.")
        if name and self.find(kind="timer", name=name):
            raise SchedulerError(f"You already have a {name} timer.")
        return self._insert(kind="timer", name=name, due_at=utcnow() + timedelta(seconds=seconds),
                            duration_seconds=seconds, device_id=device_id, created_by=created_by, sound="alarm")

    def create_alarm(self, when: datetime, recurrence: dict | None = None, label: str | None = None,
                     device_id: str | None = None, created_by: str | None = None, sound: str = "alarm") -> Item:
        tz = ZoneInfo(self.tz_name)
        local = when.astimezone(tz)
        local_time = f"{local.hour:02d}:{local.minute:02d}"
        due = next_occurrence(local_time, self.tz_name, recurrence, utcnow()) if recurrence else when.astimezone(UTC)
        if due <= utcnow():
            raise SchedulerError("That time has already passed.")
        dup = self.db.query_one("SELECT id FROM schedules WHERE kind='alarm' AND state IN ('active','paused') "
                                "AND due_at = ?", (iso(due),))
        if dup:
            raise SchedulerError("You already have an alarm set for then.")
        return self._insert(kind="alarm", name=label, due_at=due, recurrence=recurrence, local_time=local_time,
                            device_id=device_id, created_by=created_by, sound=sound)

    def create_reminder(self, when: datetime, message: str, recurrence: dict | None = None,
                        device_id: str | None = None, created_by: str | None = None) -> Item:
        tz = ZoneInfo(self.tz_name)
        local = when.astimezone(tz)
        local_time = f"{local.hour:02d}:{local.minute:02d}"
        due = when.astimezone(UTC)
        if recurrence:
            due = next_occurrence(local_time, self.tz_name, recurrence, utcnow() - timedelta(seconds=1))
            if due < when.astimezone(UTC) - timedelta(minutes=1):
                due = next_occurrence(local_time, self.tz_name, recurrence, when - timedelta(seconds=1))
        if due <= utcnow():
            raise SchedulerError("That time has already passed.")
        return self._insert(kind="reminder", message=message.strip()[:500], due_at=due, recurrence=recurrence,
                            local_time=local_time, device_id=device_id, created_by=created_by, sound="notification")

    # ------------------------------------------------------------------ queries
    def list(self, kind: str | None = None, include_finished: bool = False, limit: int = 200) -> list[Item]:
        sql = "SELECT * FROM schedules"
        clauses, params = [], []
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        if not include_finished:
            clauses.append("state IN ('active','paused','ringing')")
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY CASE WHEN due_at IS NULL THEN 1 ELSE 0 END, due_at, id LIMIT ?"
        params.append(limit)
        return [Item.from_row(r) for r in self.db.query(sql, tuple(params))]

    def get(self, item_id: int) -> Item:
        return self._row(item_id)

    def find(self, kind: str, name: str | None = None, when: datetime | None = None) -> Item | None:
        items = self.list(kind)
        if name:
            name = name.lower().strip()
            for it in items:
                if (it.name or "").lower() == name:
                    return it
            for it in items:
                if name in (it.name or "").lower() or name in (it.message or "").lower():
                    return it
            return None
        if when:
            for it in items:
                if it.due_at and abs((it.due_at - when).total_seconds()) < 60:
                    return it
            local_hm = when.astimezone(ZoneInfo(self.tz_name)).strftime("%H:%M")
            for it in items:
                if it.local_time == local_hm:
                    return it
            return None
        return items[0] if len(items) == 1 else None

    def ringing(self) -> list[Item]:
        return [i for i in self.list() if i.state == RINGING]

    def next_alarm(self) -> Item | None:
        alarms = [a for a in self.list("alarm") if a.state == ACTIVE and a.due_at]
        return alarms[0] if alarms else None

    # ------------------------------------------------------------------ actions
    def cancel(self, item_id: int) -> Item:
        item = self._row(item_id)
        if item.state not in LIVE_STATES:
            raise SchedulerError("That has already finished.")
        return self._save(item_id, state=CANCELLED)

    def cancel_all(self, kind: str) -> int:
        items = self.list(kind)
        for it in items:
            self._save(it.id, state=CANCELLED)
        return len(items)

    def pause(self, item_id: int) -> Item:
        item = self._row(item_id)
        if item.kind != "timer":
            raise SchedulerError("Only timers can be paused.")
        if item.state != ACTIVE:
            raise SchedulerError("That timer isn't running.")
        remaining = int(round(item.remaining() or 0))
        return self._save(item_id, state=PAUSED, remaining_seconds=remaining, due_at=None)

    def resume(self, item_id: int) -> Item:
        item = self._row(item_id)
        if item.state != PAUSED:
            raise SchedulerError("That timer isn't paused.")
        return self._save(item_id, state=ACTIVE, due_at=utcnow() + timedelta(seconds=item.remaining_seconds or 0),
                          remaining_seconds=None)

    def snooze(self, item_id: int | None = None, seconds: int | None = None) -> Item:
        targets = [self._row(item_id)] if item_id else self.ringing()
        if not targets:
            raise SchedulerError("Nothing is ringing.")
        item = targets[0]
        if item.kind == "timer":
            raise SchedulerError("Timers can't be snoozed. Set a new timer instead.")
        seconds = seconds or self._config().scheduler.default_snooze_minutes * 60
        due = utcnow() + timedelta(seconds=seconds)
        self.events.publish_nowait("alarm.stopped", {"id": item.id, "reason": "snoozed"}, source="scheduler")
        if item.recurrence:
            # keep the recurring alarm and add a one-off snooze alarm
            self._advance_recurring(item)
            return self._insert(kind=item.kind, name=item.name, message=item.message, due_at=due,
                                local_time=None, device_id=item.device_id, created_by=item.created_by,
                                sound=item.sound, snooze_count=item.snooze_count + 1)
        return self._save(item.id, state=ACTIVE, due_at=due, snooze_count=item.snooze_count + 1)

    def dismiss(self, item_id: int | None = None) -> list[Item]:
        targets = [self._row(item_id)] if item_id else self.ringing()
        out = []
        for item in targets:
            if item.state != RINGING:
                continue
            self.events.publish_nowait("alarm.stopped", {"id": item.id, "reason": "dismissed"}, source="scheduler")
            out.append(self._finish(item))
        return out

    def _finish(self, item: Item) -> Item:
        if item.recurrence and item.local_time:
            return self._advance_recurring(item)
        return self._save(item.id, state=DONE)

    def _advance_recurring(self, item: Item) -> Item:
        due = next_occurrence(item.local_time, item.tz, item.recurrence, max(utcnow(), item.due_at or utcnow()))
        return self._save(item.id, state=ACTIVE, due_at=due, snooze_count=0)

    def take_missed_announcements(self) -> list[dict]:
        out, self._missed_announcements = self._missed_announcements, []
        return out

    # ------------------------------------------------------------------ service
    async def start(self) -> None:
        self.recover_after_restart()

    def recover_after_restart(self) -> None:
        """Mark items that fell due while JARVIS was not running; nothing is dropped silently."""
        now = utcnow()
        for item in self.list():
            if item.state == RINGING:
                # Was ringing when we stopped: treat as missed (do not ring indefinitely after reboot)
                self._mark_missed(item)
            elif item.state == ACTIVE and item.due_at and item.due_at < now - MISSED_TIMER_GRACE:
                self._mark_missed(item)

    def _mark_missed(self, item: Item) -> None:
        info = item.to_dict()
        self._missed_announcements.append(info)
        log.warning("%s %s fell due while JARVIS was offline (due %s)", item.kind, item.id, info["local_due"])
        if item.recurrence and item.local_time:
            self._advance_recurring(item)
            self.db.insert("activity", {"ts": utcnow(), "kind": "schedule.missed",
                                        "summary": f"Missed {item.kind} at {info['local_due']}", "device_id": item.device_id})
        else:
            self._save(item.id, state=MISSED)
        self.events.publish_nowait("schedule.missed", info, source="scheduler")

    async def run(self) -> None:
        ring_limit = timedelta(minutes=self._config().scheduler.alarm_ring_minutes)
        while True:
            now = utcnow()
            next_due: datetime | None = None
            for item in self.list():
                if item.state == ACTIVE and item.due_at:
                    if item.due_at < now - TOO_LATE_TO_RING:
                        self._mark_missed(item)
                    elif item.due_at <= now:
                        await self._fire(item)
                    elif next_due is None or item.due_at < next_due:
                        next_due = item.due_at
                elif item.state == RINGING:
                    rang_for = now - (item.due_at or now)
                    if rang_for > ring_limit:
                        log.info("%s %s stopped ringing after %s", item.kind, item.id, ring_limit)
                        self.events.publish_nowait("alarm.stopped", {"id": item.id, "reason": "timeout"},
                                                   source="scheduler")
                        self._finish(item)
            delay = 1.0
            if next_due is not None:
                delay = min(delay, max(0.05, (next_due - utcnow()).total_seconds()))
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=delay)
            except TimeoutError:
                pass

    async def _fire(self, item: Item) -> None:
        data = item.to_dict()
        if item.kind == "reminder":
            self._finish(item) if item.recurrence else self._save(item.id, state=DONE)
            await self.events.publish("reminder.due", data, source="scheduler")
            return
        self._save(item.id, state=RINGING)
        topic = "timer.finished" if item.kind == "timer" else "alarm.ringing"
        await self.events.publish(topic, data, source="scheduler")

    async def health(self) -> dict[str, Any]:
        counts = {k: len(self.list(k)) for k in KINDS}
        return {"ok": True, **counts}

    def status_summary(self) -> dict[str, Any]:
        nxt = self.next_alarm()
        return {"timers": len(self.list("timer")), "alarms": len(self.list("alarm")),
                "reminders": len(self.list("reminder")), "ringing": len(self.ringing()),
                "next_alarm": nxt.to_dict()["local_due"] if nxt else None}
