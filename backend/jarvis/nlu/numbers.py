"""Spoken-number, duration and time-of-day parsing for British English.

Speech recognisers return a mixture of words and digits ("set a timer for 10 minutes",
"half past six", "quarter to eight", "seven tomorrow morning"); everything here accepts both.
All datetimes are timezone-aware in the household timezone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

UNITS = {
    "zero": 0, "oh": 0, "nought": 0, "one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
            "ninth": 9, "tenth": 10}
WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}

NUMBER_WORD = r"(?:\d+(?:\.\d+)?|" + "|".join(sorted(list(UNITS) + list(TENS) + ["hundred", "and", "half", "couple"],
                                                    key=len, reverse=True)) + r")"


def words_to_number(text: str) -> float | None:
    """'twenty five' -> 25, 'one and a half' -> 1.5, '2.5' -> 2.5, 'a couple of' -> 2."""
    t = text.lower().replace("-", " ").strip()
    t = re.sub(r"\ba couple of\b|\bcouple of\b|\ba couple\b", "2", t)
    if not t:
        return None
    try:
        return float(t)
    except ValueError:
        pass
    total = 0.0
    current = 0.0
    seen = False
    words = t.split()
    i = 0
    while i < len(words):
        w = words[i]
        if w in ("and",):
            i += 1
            continue
        if w == "half" or (w == "a" and i + 1 < len(words) and words[i + 1] == "half"):
            current += 0.5
            seen = True
            i += 2 if w == "a" else 1
            continue
        if w == "quarter" or (w == "a" and i + 1 < len(words) and words[i + 1] == "quarter"):
            current += 0.25
            seen = True
            i += 2 if w == "a" else 1
            continue
        if re.fullmatch(r"\d+(\.\d+)?", w):
            current += float(w)
            seen = True
        elif w in UNITS:
            current += UNITS[w]
            seen = True
        elif w in TENS:
            current += TENS[w]
            seen = True
        elif w == "hundred":
            current = (current or 1) * 100
            seen = True
        elif w == "thousand":
            total += (current or 1) * 1000
            current = 0
            seen = True
        else:
            return None
        i += 1
    return total + current if seen else None


_UNIT_SECONDS = {
    "second": 1, "sec": 1, "s": 1,
    "minute": 60, "min": 60, "m": 60,
    "hour": 3600, "hr": 3600, "h": 3600,
    "day": 86400, "week": 604800,
}
_DUR_UNIT = r"(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|[smh])"
_DUR_RE = re.compile(r"((?:" + NUMBER_WORD + r"|a|an|quarter|of|\s)+?)\s*" + _DUR_UNIT + r"\b")


def parse_duration(text: str) -> int | None:
    """Return seconds for phrases such as 'ten minutes', 'an hour and a half', '1h 30m',
    'half an hour', 'a quarter of an hour', 'ninety seconds'."""
    t = " " + text.lower().replace("-", " ") + " "
    t = re.sub(r"\bhalf an? (hour|minute)\b", r"0.5 \1", t)
    t = re.sub(r"\ba quarter of an? (hour)\b", r"0.25 \1", t)
    t = re.sub(r"\bquarter of an? (hour)\b", r"0.25 \1", t)
    t = re.sub(r"\bthree quarters of an? (hour)\b", r"0.75 \1", t)
    t = re.sub(r"\b(\d+)(h|m|s)\b", r"\1 \2", t)
    total = 0.0
    found = False
    for m in _DUR_RE.finditer(t):
        qty_text = re.sub(r"\b(of)\b", " ", m.group(1)).strip()
        # "a 5 minute timer": the article is not a quantity when a number follows it
        qty_text = re.sub(r"^(?:a|an)\s+(?=\d|(?!couple|half|quarter)[a-z])", "", qty_text)
        unit = m.group(2).rstrip("s") if len(m.group(2)) > 1 else m.group(2)
        unit = {"sec": "sec", "min": "min", "hr": "hr"}.get(unit, unit)
        qty = words_to_number(qty_text) if qty_text else None
        if qty is None:
            # e.g. "an hour" handled by words_to_number("an") = 1; anything else is not a duration
            continue
        seconds = _UNIT_SECONDS.get(unit) or _UNIT_SECONDS.get(unit.rstrip("s"))
        if seconds is None:
            continue
        total += qty * seconds
        found = True
        # "an hour and a half" -> trailing "and a half" applies to the previous unit
        tail = t[m.end():m.end() + 14]
        if re.match(r"\s+and a half\b", tail):
            total += 0.5 * seconds
    if not found:
        return None
    return int(round(total))


@dataclass
class TimeSpec:
    """A parsed point in time plus how it was expressed (for confirmations)."""

    when: datetime
    explicit_date: bool
    explicit_meridiem: bool


_HOUR_WORDS = {**UNITS, "noon": 12, "midday": 12, "midnight": 0}
_MINUTE_WORDS = (r"(?:\d{1,2}|(?:twenty|thirty|forty|fifty)(?: (?:one|two|three|four|five|six|seven|eight|nine))?"
                 r"|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen"
                 r"|sixteen|seventeen|eighteen|nineteen)")
_TIME_RE = re.compile(
    r"\b(?:(?P<qual>half past|quarter past|quarter to|(?P<mins_word>" + _MINUTE_WORDS + r") (?:minutes? )?(?P<rel>past|to))\s+)?"
    r"(?P<hour>\d{1,2}|" + "|".join(sorted(_HOUR_WORDS, key=len, reverse=True)) + r")"
    r"(?:[:.](?P<min>\d{2})| (?P<min_word>(?:o'?clock|oh [a-z]+|fifteen|thirty|forty five|forty-five|"
    r"twenty(?: [a-z]+)?|ten|five|fifty(?: [a-z]+)?|forty(?: [a-z]+)?)))?"
    r"\s*(?P<mer>a\.?m\.?|p\.?m\.?)?(?![a-z0-9])"
)
_DAYPART = {"morning": "am", "afternoon": "pm", "evening": "pm", "tonight": "pm", "night": "pm"}


def _minutes_from_words(w: str | None) -> int | None:
    if not w:
        return 0
    w = w.strip()
    if w in ("o'clock", "oclock", "o clock"):
        return 0
    if w.startswith("oh "):
        n = words_to_number(w[3:])
        return int(n) if n is not None else None
    n = words_to_number(w)
    return int(n) if n is not None and 0 <= n < 60 else None


def _target_date(text: str, now: datetime) -> tuple[date | None, bool]:
    t = text
    today = now.date()
    if "day after tomorrow" in t:
        return today + timedelta(days=2), True
    if re.search(r"\btomorrow\b", t):
        return today + timedelta(days=1), True
    if re.search(r"\b(today|tonight|this (morning|afternoon|evening))\b", t):
        return today, True
    m = re.search(r"\b(?:on |next |this )?(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", t)
    if m:
        wd = WEEKDAYS[m.group(1)]
        delta = (wd - today.weekday()) % 7
        if delta == 0 or re.search(r"\bnext " + m.group(1), t):
            delta = delta or 7
        return today + timedelta(days=delta), True
    return None, False


def parse_clock(text: str) -> tuple[int, int, str | None] | None:
    """Find a clock time in text: returns (hour, minute, 'am'|'pm'|None)."""
    t = text.lower()
    for m in _TIME_RE.finditer(t):
        hour_s = m.group("hour")
        # Avoid treating "a" (one) or "an" as an hour.
        if hour_s in ("a", "an", "oh", "nought", "zero"):
            continue
        hour = int(hour_s) if hour_s.isdigit() else _HOUR_WORDS.get(hour_s)
        if hour is None or hour > 23:
            continue
        minute = 0
        qual = m.group("qual")
        mer = m.group("mer")
        mer = mer.replace(".", "")[0] + "m" if mer else None
        if hour_s in ("noon", "midday"):
            mer = "pm"
        if hour_s == "midnight":
            mer = "am"
        if m.group("min"):
            minute = int(m.group("min"))
        elif m.group("min_word"):
            mw = _minutes_from_words(m.group("min_word"))
            if mw is None:
                continue
            minute = mw
        if qual:
            if qual == "half past":
                minute = 30
            elif qual == "quarter past":
                minute = 15
            elif qual == "quarter to":
                minute = -15
            else:
                mins = words_to_number(m.group("mins_word") or "")
                if mins is None or not 0 < mins < 60:
                    continue
                minute = int(mins) if m.group("rel") == "past" else -int(mins)
        if minute < 0:
            hour = (hour - 1) % 24 if hour != 0 else 23
            minute += 60
        if minute >= 60:
            continue
        # Bare numbers only count as a time when introduced by 'at'/'for' or followed by am/pm etc.
        start = m.start()
        before = t[max(0, start - 6):start]
        is_bare = not (qual or m.group("min") or m.group("min_word") or mer or hour_s in ("noon", "midday", "midnight"))
        if is_bare and not re.search(r"\b(at|for|by|until|till)\s*$", before):
            continue
        return hour, minute, mer
    return None


def parse_time(text: str, now: datetime, prefer: str = "next") -> TimeSpec | None:
    """Resolve phrases like 'at seven tomorrow morning', 'half past six', '6:30pm',
    'on Monday at 9', 'at noon', 'in twenty minutes' to an aware datetime after ``now``.

    ``prefer`` resolves a bare hour with no am/pm: ``"next"`` picks the next upcoming of the
    two readings (reminders: "at six" at 3pm means 6pm); ``"morning"`` reads 1-11 as am
    (alarms: "wake me up at seven" means 7am)."""
    t = text.lower()
    rel = re.search(r"\bin (.+?)(?: time)?(?:$|,| to | that | and )", t + " ")
    if rel:
        secs = parse_duration(rel.group(1))
        if secs:
            return TimeSpec(now + timedelta(seconds=secs), explicit_date=False, explicit_meridiem=True)
    clock = parse_clock(t)
    target_date, explicit_date = _target_date(t, now)
    if clock is None:
        if target_date and re.search(r"\b(morning)\b", t):
            clock = (8, 0, "am")
        else:
            return None
    hour, minute, mer = clock
    if mer is None:
        for word, m in _DAYPART.items():
            if re.search(r"\b" + word + r"\b", t):
                mer = m
                break
    explicit_mer = mer is not None
    if mer == "pm" and hour < 12:
        hour += 12
    elif mer == "am" and hour == 12:
        hour = 0
    tz = now.tzinfo
    day = target_date or now.date()

    def make(d: date, h: int) -> datetime:
        return datetime.combine(d, time(h % 24, minute), tzinfo=tz)

    candidate = make(day, hour)
    if not explicit_mer and 1 <= hour <= 11:
        am, pm = make(day, hour), make(day, hour + 12)
        if prefer == "morning":
            candidate = am
        elif explicit_date:
            # "tomorrow at 7" -> 7am; "on Monday at 3" -> 3pm (people rarely mean 1-6am).
            candidate = am if hour >= 7 else pm
        else:
            candidate = next((o for o in (am, pm) if o > now), make(day + timedelta(days=1), hour))
    if candidate <= now:
        if explicit_date:
            return None  # a past time on an explicit date ("today at 6am" when it's 9am)
        candidate = make(day + timedelta(days=1), candidate.hour)
    return TimeSpec(candidate, explicit_date, explicit_mer)


def parse_recurrence(text: str) -> dict | None:
    t = text.lower()
    if re.search(r"\bevery (week ?day|weekday)s?\b|\bon weekdays\b|\bweekdays\b", t):
        return {"type": "weekdays"}
    if re.search(r"\bevery weekend\b|\bon weekends\b|\bat weekends\b", t):
        return {"type": "weekends"}
    if re.search(r"\b(every ?day|daily|every morning|every night|every evening)\b", t):
        return {"type": "daily"}
    wd = r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
    days: list[str] = []
    for m in re.finditer(r"\bevery (" + wd + r"(?:(?:,\s*|\s+and\s+|\s*&\s*)" + wd + r")*)", t):
        days += re.findall(wd, m.group(1))
    days += re.findall(r"\b(" + wd[3:-1] + r")s\b", t)
    if days:
        return {"type": "weekly", "days": sorted({WEEKDAYS[d] for d in days})}
    return None


_RECURRENCE_PHRASE = re.compile(
    r"\b(?:every (?:week ?day|weekday)s?|on weekdays|weekdays|every weekend|on weekends|at weekends|every ?day|daily"
    r"|every (?:morning|night|evening)|every _WD_(?:(?:,\s*|\s+and\s+|\s*&\s*)_WD_)*"
    r"|(?:on )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)s)\b".replace(
        "_WD_", "(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"))
_RELATIVE_PHRASE = re.compile(r"\bin (?:(?:" + NUMBER_WORD + r"|a|an|quarter|of|\s)+?)\s*" + _DUR_UNIT + r"(?: time)?\b")
_DATE_PHRASE = re.compile(
    r"\b(?:the day after tomorrow|day after tomorrow|tomorrow(?: (?:morning|afternoon|evening|night))?|today|tonight"
    r"|this (?:morning|afternoon|evening)|in the (?:morning|afternoon|evening)"
    r"|(?:on |next |this )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b")


def strip_time_phrases(text: str) -> str:
    """Remove date/time/recurrence expressions, leaving the subject of a reminder:
    'every day at 8am to take my tablets' -> 'to take my tablets'."""
    t = " " + text.lower() + " "
    t = _RECURRENCE_PHRASE.sub(" ", t)
    t = _RELATIVE_PHRASE.sub(" ", t)
    for m in reversed(list(_TIME_RE.finditer(t))):
        if m.group("hour") in ("a", "an", "oh", "nought", "zero"):
            continue
        prefix = t[:m.start()]
        prep = re.search(r"\b(?:at|by|for|until|till|around|about|from)\s*$", prefix)
        strong = (m.group("mer") or m.group("min") or m.group("qual") or m.group("min_word")
                  or m.group("hour") in ("noon", "midday", "midnight"))
        if not (prep or strong):
            continue
        start = prep.start() if prep else m.start()
        t = t[:start] + " " + t[m.end():]
    t = _DATE_PHRASE.sub(" ", t)
    t = re.sub(r"\b(?:o'?clock|in the (?:morning|afternoon|evening))\b", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" ,.")
    return t


def speak_time(dt: datetime, now: datetime | None = None) -> str:
    """'7:30am tomorrow', '6pm', 'quarter past 9 on Monday' style British phrasing."""
    h = dt.hour % 12 or 12
    mer = "am" if dt.hour < 12 else "pm"
    if dt.hour == 12 and dt.minute == 0:
        clock = "midday"
    elif dt.hour == 0 and dt.minute == 0:
        clock = "midnight"
    elif dt.minute == 0:
        clock = f"{h}{mer}"
    else:
        clock = f"{h}:{dt.minute:02d}{mer}"
    if now is None:
        return clock
    days = (dt.date() - now.date()).days
    if days == 0:
        return clock
    if days == 1:
        return f"{clock} tomorrow"
    if 1 < days < 7:
        return f"{clock} on {dt.strftime('%A')}"
    return f"{clock} on {dt.strftime('%A')} {dt.day} {dt.strftime('%B')}"


def speak_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} second{'s' if seconds != 1 else ''}"
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if h:
        parts.append(f"{h} hour{'s' if h != 1 else ''}")
    if m:
        parts.append(f"{m} minute{'s' if m != 1 else ''}")
    if s and not h:
        parts.append(f"{s} second{'s' if s != 1 else ''}")
    return " and ".join(parts) if len(parts) <= 2 else ", ".join(parts[:-1]) + " and " + parts[-1]


def local_now(tz_name: str) -> datetime:
    return datetime.now(ZoneInfo(tz_name))
