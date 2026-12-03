"""Calendars: iCalendar (ICS) feeds, Google Calendar and Microsoft Outlook (read-only).

* ICS: any calendar that offers an iCal address (Google's "secret address in iCal format",
  Outlook "publish calendar", iCloud public calendars, local ``.ics`` files). Secret addresses
  are stored in the encrypted secret store as ``calendar.ics.<name>``.
* Google / Microsoft: official APIs through the owner's own OAuth app (see ``oauth.py``).

Calendar content is private: only users with ``calendar.read`` hear it, and voice users only
when the owner enables ``security.voice_personal_data``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..nlu.numbers import speak_time
from ..skills.base import Reply, SkillContext
from .http import HttpError, get_bytes, request_json

WINDOWS_TZ = {"GMT Standard Time": "Europe/London", "W. Europe Standard Time": "Europe/Berlin",
              "Romance Standard Time": "Europe/Paris", "Eastern Standard Time": "America/New_York",
              "Pacific Standard Time": "America/Los_Angeles", "UTC": "UTC"}
DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
MAX_EXPANSION = 2000


class CalendarError(Exception):
    pass


@dataclass
class Event:
    title: str
    start: datetime          # aware
    end: datetime
    all_day: bool = False
    location: str | None = None
    calendar: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"title": self.title, "start": self.start.isoformat(), "end": self.end.isoformat(),
                "all_day": self.all_day, "location": self.location, "calendar": self.calendar}


# ---------------------------------------------------------------------------- ICS parsing
def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw:
            lines.append(raw)
    return lines


def _prop(line: str) -> tuple[str, dict[str, str], str]:
    m = re.match(r'^([A-Za-z0-9-]+)((?:;[^:;=]+=(?:"[^"]*"|[^:;]*))*):(.*)$', line)
    if not m:
        return "", {}, ""
    params = {}
    for p in re.findall(r';([^:;=]+)=("[^"]*"|[^:;]*)', m.group(2)):
        params[p[0].upper()] = p[1].strip('"')
    return m.group(1).upper(), params, m.group(3)


def _text(value: str) -> str:
    return value.replace("\\n", " ").replace("\\N", " ").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _zone(name: str | None, default: ZoneInfo) -> ZoneInfo:
    if not name:
        return default
    name = WINDOWS_TZ.get(name, name)
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return default


def _dt(value: str, params: dict[str, str], tz: ZoneInfo) -> tuple[datetime, bool]:
    value = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        d = datetime.strptime(value[:8], "%Y%m%d")
        return d.replace(tzinfo=tz), True
    if value.endswith("Z"):
        return datetime.strptime(value[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc), False
    return datetime.strptime(value[:15], "%Y%m%dT%H%M%S").replace(tzinfo=_zone(params.get("TZID"), tz)), False


def _duration(value: str) -> timedelta:
    m = re.fullmatch(r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value.strip())
    if not m:
        return timedelta(hours=1)
    sign = -1 if m.group(1) == "-" else 1
    w, d, h, mi, s = (int(x or 0) for x in m.groups()[1:])
    return sign * timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=s)


def parse_ics(text: str, tz: ZoneInfo, calendar: str = "") -> list[dict[str, Any]]:
    """Raw VEVENTs (before recurrence expansion)."""
    events, cur = [], None
    for line in _unfold(text):
        if line == "BEGIN:VEVENT":
            cur = {"exdates": set()}
            continue
        if line == "END:VEVENT":
            if cur and "start" in cur:
                events.append(cur)
            cur = None
            continue
        if cur is None:
            continue
        name, params, value = _prop(line)
        try:
            if name == "SUMMARY":
                cur["title"] = _text(value)[:200]
            elif name == "LOCATION":
                cur["location"] = _text(value)[:200]
            elif name == "DTSTART":
                cur["start"], cur["all_day"] = _dt(value, params, tz)
            elif name == "DTEND":
                cur["end"], _ = _dt(value, params, tz)
            elif name == "DURATION":
                cur["duration"] = _duration(value)
            elif name == "RRULE":
                cur["rrule"] = dict(part.split("=", 1) for part in value.split(";") if "=" in part)
            elif name == "EXDATE":
                for v in value.split(","):
                    cur["exdates"].add(_dt(v, params, tz)[0])
            elif name == "STATUS":
                cur["status"] = value.upper()
            elif name == "UID":
                cur["uid"] = value
            elif name == "RECURRENCE-ID":
                cur["recurrence_id"] = _dt(value, params, tz)[0]
        except ValueError:
            continue
    for e in events:
        e["calendar"] = calendar
        if "end" not in e:
            e["end"] = e["start"] + (e.get("duration") or (timedelta(days=1) if e.get("all_day") else timedelta()))
    return events


def _same_local(a: datetime, b: datetime) -> bool:
    return a.astimezone(timezone.utc) == b.astimezone(timezone.utc)


def _occurrences(ev: dict[str, Any], start: datetime, end: datetime) -> list[datetime]:
    first: datetime = ev["start"]
    rule = ev.get("rrule")
    if not rule:
        return [first] if first < end and ev["end"] > start else []
    freq = rule.get("FREQ", "").upper()
    interval = max(1, int(rule.get("INTERVAL", "1") or 1))
    count = int(rule["COUNT"]) if rule.get("COUNT", "").isdigit() else None
    until = None
    if rule.get("UNTIL"):
        until, _ = _dt(rule["UNTIL"], {}, first.tzinfo)  # type: ignore[arg-type]
    byday = [d[-2:] for d in rule.get("BYDAY", "").split(",") if d]
    bymonthday = [int(x) for x in rule.get("BYMONTHDAY", "").split(",") if x.lstrip("-").isdigit()]
    local = first.replace(tzinfo=None)
    tzinfo = first.tzinfo
    out, n, i = [], 0, 0
    length = ev["end"] - first

    def emit(candidate_local: datetime) -> bool:
        nonlocal n
        cand = candidate_local.replace(tzinfo=tzinfo)
        if cand < first:
            return True
        if until and cand > until:
            return False
        n += 1
        if count and n > count:
            return False
        if not any(_same_local(cand, x) for x in ev["exdates"]) and cand < end and cand + length > start:
            out.append(cand)
        return cand < end

    while i < MAX_EXPANSION:
        if freq == "DAILY":
            ok = emit(local + timedelta(days=i * interval))
        elif freq == "WEEKLY":
            week_start = local - timedelta(days=local.weekday()) + timedelta(weeks=i * interval)
            days = byday or [DAYS[local.weekday()]]
            ok = True
            for d in sorted(days, key=DAYS.index):
                ok = emit(week_start + timedelta(days=DAYS.index(d)))
                if not ok:
                    break
        elif freq == "MONTHLY":
            y, m = divmod(local.month - 1 + i * interval, 12)
            year, month = local.year + y, m + 1
            ok = True
            if byday and re.match(r"^-?\d", rule.get("BYDAY", "")):
                for spec in rule["BYDAY"].split(","):
                    mm = re.match(r"^(-?\d)([A-Z]{2})$", spec)
                    if mm:
                        d = _nth_weekday(year, month, DAYS.index(mm.group(2)), int(mm.group(1)))
                        if d:
                            ok = emit(datetime.combine(d, local.time()))
            else:
                for md in bymonthday or [local.day]:
                    try:
                        ok = emit(local.replace(year=year, month=month, day=md))
                    except ValueError:
                        continue  # e.g. the 31st in a 30-day month is skipped, as RFC 5545 says
        elif freq == "YEARLY":
            try:
                ok = emit(local.replace(year=local.year + i * interval))
            except ValueError:
                ok = True
        else:
            return [first] if first < end and ev["end"] > start else []
        if not ok:
            break
        i += 1
    return out


def _nth_weekday(year: int, month: int, weekday: int, nth: int) -> date | None:
    if nth > 0:
        d = date(year, month, 1)
        d += timedelta(days=(weekday - d.weekday()) % 7 + 7 * (nth - 1))
        return d if d.month == month else None
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    d = nxt - timedelta(days=1)
    d -= timedelta(days=(d.weekday() - weekday) % 7 + 7 * (-nth - 1))
    return d if d.month == month else None


def expand(raw: list[dict[str, Any]], start: datetime, end: datetime) -> list[Event]:
    overrides = {(e.get("uid"), e["recurrence_id"].astimezone(timezone.utc)) for e in raw if e.get("recurrence_id")}
    out = []
    for ev in raw:
        if ev.get("status") == "CANCELLED" and not ev.get("recurrence_id"):
            continue
        for occ in _occurrences(ev, start, end):
            if not ev.get("recurrence_id") and (ev.get("uid"), occ.astimezone(timezone.utc)) in overrides:
                continue
            if ev.get("status") == "CANCELLED":
                continue
            out.append(Event(ev.get("title", "Untitled event"), occ, occ + (ev["end"] - ev["start"]),
                             bool(ev.get("all_day")), ev.get("location"), ev.get("calendar", "")))
    return sorted(out, key=lambda e: (not e.all_day, e.start))


# ---------------------------------------------------------------------------- service
class CalendarService:
    name = "calendar"
    label = "Calendar"

    def __init__(self, rt):
        self.rt = rt

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.rt.config.general.timezone)

    def feeds(self) -> dict[str, str]:
        out = dict(self.rt.config.integrations.calendar.ics_feeds)
        for name in self.rt.secrets.names():
            if name.startswith("calendar.ics."):
                out[name.removeprefix("calendar.ics.")] = self.rt.secrets.get(name) or ""
        return out

    def _oauth(self):
        return getattr(self.rt, "oauth", None)

    def sources(self) -> list[str]:
        out = [f"ics:{n}" for n in self.feeds()]
        oauth = self._oauth()
        for p in ("google", "microsoft"):
            if oauth is not None and oauth.connected(p):
                out.append(p)
        return out

    def configured(self) -> bool:
        return bool(self.sources())

    def status(self) -> dict[str, Any]:
        return {"name": self.name, "label": self.label, "configured": self.configured(), "sources": self.sources()}

    async def _ics(self, name: str, url: str) -> list[dict[str, Any]]:
        if url.startswith(("http://", "https://", "webcal://")):
            raw = await get_bytes(url.replace("webcal://", "https://", 1), timeout=15, max_bytes=5_000_000)
        else:
            raw = Path(url).expanduser().read_bytes()
        return parse_ics(raw.decode("utf-8", errors="replace"), self.tz, name)

    async def _google(self, start: datetime, end: datetime) -> list[Event]:
        token = await self._oauth().access_token("google")
        data = await request_json("GET", "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                                  params={"timeMin": start.isoformat(), "timeMax": end.isoformat(),
                                          "singleEvents": "true", "orderBy": "startTime", "maxResults": "50"},
                                  headers={"Authorization": f"Bearer {token}"}, timeout=15)
        out = []
        for item in (data or {}).get("items", []):
            if item.get("status") == "cancelled":
                continue
            s, e = item.get("start", {}), item.get("end", {})
            if "date" in s:
                st = datetime.fromisoformat(s["date"]).replace(tzinfo=self.tz)
                en = datetime.fromisoformat(e.get("date", s["date"])).replace(tzinfo=self.tz)
                out.append(Event(item.get("summary", "Untitled event"), st, en, True, item.get("location"), "google"))
            else:
                out.append(Event(item.get("summary", "Untitled event"), datetime.fromisoformat(s["dateTime"]),
                                 datetime.fromisoformat(e["dateTime"]), False, item.get("location"), "google"))
        return out

    async def _microsoft(self, start: datetime, end: datetime) -> list[Event]:
        token = await self._oauth().access_token("microsoft")
        tzname = self.rt.config.general.timezone
        data = await request_json("GET", "https://graph.microsoft.com/v1.0/me/calendarView",
                                  params={"startDateTime": start.isoformat(), "endDateTime": end.isoformat(),
                                          "$top": "50", "$orderby": "start/dateTime"},
                                  headers={"Authorization": f"Bearer {token}",
                                           "Prefer": f'outlook.timezone="{tzname}"'}, timeout=15)
        out = []
        for item in (data or {}).get("value", []):
            if item.get("isCancelled"):
                continue
            st = datetime.fromisoformat(item["start"]["dateTime"][:19]).replace(tzinfo=self.tz)
            en = datetime.fromisoformat(item["end"]["dateTime"][:19]).replace(tzinfo=self.tz)
            loc = (item.get("location") or {}).get("displayName") or None
            out.append(Event(item.get("subject", "Untitled event"), st, en, bool(item.get("isAllDay")), loc,
                             "microsoft"))
        return out

    async def events(self, start: datetime, end: datetime) -> tuple[list[Event], list[str]]:
        out: list[Event] = []
        errors: list[str] = []
        for name, url in self.feeds().items():
            try:
                out += expand(await self._ics(name, url), start, end)
            except (HttpError, OSError, ValueError) as exc:
                errors.append(f"{name}: {exc}")
        oauth = self._oauth()
        for provider, fn in (("google", self._google), ("microsoft", self._microsoft)):
            if oauth is not None and oauth.connected(provider):
                try:
                    out += await fn(start, end)
                except Exception as exc:  # noqa: BLE001 - one account failing must not hide the others
                    errors.append(f"{provider}: {exc}")
        return sorted(out, key=lambda e: (not e.all_day, e.start)), errors

    async def agenda(self, day: date) -> dict[str, Any]:
        start = datetime.combine(day, time.min, self.tz)
        events, errors = await self.events(start, start + timedelta(days=1))
        return {"date": day.isoformat(), "events": [e.to_dict() for e in events], "errors": errors,
                "speech": speak_agenda(events, day, datetime.now(self.tz).date(), errors, self.tz)}

    async def handle_intent(self, ctx: SkillContext) -> Reply:
        today = ctx.now().date()
        day = today + timedelta(days=1) if ctx.slots.get("day") == "tomorrow" else today
        res = await self.agenda(day)
        return Reply(res["speech"], data={"events": res["events"]})


def speak_agenda(events: list[Event], day: date, today: date, errors: list[str] | None = None,
                 tz: ZoneInfo | None = None) -> str:
    label = "today" if day == today else "tomorrow" if day == today + timedelta(days=1) else day.strftime("on %A")
    if not events:
        s = f"You've nothing in your calendar {label}."
    else:
        parts = []
        for e in events[:6]:
            if e.all_day:
                parts.append(f"{e.title}, all day")
            else:
                parts.append(f"{e.title} at {speak_time(e.start.astimezone(tz) if tz else e.start)}")
        n = len(events)
        s = f"You have {n} event{'s' if n != 1 else ''} {label}: " + "; ".join(parts)
        s += f", and {n - 6} more." if n > 6 else "."
    if errors:
        s += " I couldn't reach one of your calendars, so this may be incomplete."
    return s
