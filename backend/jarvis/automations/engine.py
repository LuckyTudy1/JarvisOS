"""Routines: triggers -> conditions -> actions.

A routine is a JSON document (built in the Control Centre's routine builder or written by
hand)::

    {"name": "Good morning",
     "triggers":   [{"type": "phrase", "phrases": ["good morning"]},
                    {"type": "time", "at": "07:00", "days": ["mon", "tue", "wed", "thu", "fri"]},
                    {"type": "event", "topic": "alarm.stopped", "match": {"reason": "dismissed"}}],
     "conditions": [{"type": "time_between", "after": "05:00", "before": "11:00"}],
     "actions":    [{"type": "say", "text": "Good morning."}, {"type": "weather"},
                    {"type": "news", "category": "uk", "count": 3}, {"type": "agenda"},
                    {"type": "smarthome", "target": "kitchen lights", "action": "on"},
                    {"type": "music", "query": "radio 4"}]}

Loop prevention: a routine never runs concurrently with itself, nesting is limited to
``MAX_DEPTH`` and may not revisit a routine already in the chain, event triggers ignore events
caused by that routine's own actions, and each routine is rate-limited.

Actions are a fixed vocabulary. There is no "run a shell command" action. Smart-home actions
go through the Home Assistant allow-list; anything needing an approval still needs one.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, UTC
from typing import Any
from zoneinfo import ZoneInfo

from ..db import utcnow
from ..events import topic_matches
from ..nlu.parser import normalise
from ..scheduler import next_occurrence
from ..security.auth import Principal
from ..security.rbac import VOICE_ROLE
from ..nlu.numbers import speak_time
from ..services import Service
from ..skills.base import Reply

log = logging.getLogger("jarvis.automations")

MAX_DEPTH = 3
MAX_ACTIONS = 40
MAX_RUNS_PER_MINUTE = 6
DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
TRIGGER_TYPES = {"phrase", "time", "event", "manual"}
CONDITION_TYPES = {"time_between", "days", "device_online", "music_playing", "home_state"}
ACTION_TYPES = {"say", "notify", "weather", "news", "agenda", "smarthome", "music", "music_stop", "volume", "wait",
                "timer", "command", "run_routine", "next_alarm", "quiet_mode"}
EVENT_TOPIC_ALLOW = re.compile(r"^(timer|alarm|reminder|device|music|voice|schedule|ai|system|plugin|automation|"
                               r"integration|quiet)\.[a-z_.*]+$|^\*$")


class AutomationError(ValueError):
    pass


@dataclass
class RunContext:
    trigger: str
    device_id: str | None = None
    depth: int = 0
    chain: tuple[int, ...] = ()
    spoken: list[str] = field(default_factory=list)
    log: list[str] = field(default_factory=list)


def _hhmm(value: Any, what: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
        raise AutomationError(f"{what} must be a 24-hour time like 07:30")
    return value


def _days(value: Any) -> list[str]:
    days = [str(d).lower()[:3] for d in (value or [])]
    bad = [d for d in days if d not in DAY_NAMES]
    if bad:
        raise AutomationError(f"unknown day(s): {', '.join(bad)}")
    return days


def validate(defn: dict[str, Any]) -> dict[str, Any]:
    """Checks and normalises a routine definition (raises AutomationError)."""
    if not isinstance(defn, dict):
        raise AutomationError("a routine must be an object")
    name = str(defn.get("name", "")).strip()
    if not name or len(name) > 60:
        raise AutomationError("a routine needs a name (up to 60 characters)")
    triggers, conditions, actions = defn.get("triggers") or [], defn.get("conditions") or [], defn.get("actions") or []
    if not actions:
        raise AutomationError("a routine needs at least one action")
    if len(actions) > MAX_ACTIONS:
        raise AutomationError(f"a routine can have at most {MAX_ACTIONS} actions")
    out_t = []
    for t in triggers:
        kind = t.get("type")
        if kind not in TRIGGER_TYPES:
            raise AutomationError(f"unknown trigger type {kind!r}")
        if kind == "phrase":
            phrases = [normalise(p) for p in t.get("phrases") or [] if normalise(p)]
            if not phrases:
                raise AutomationError("a phrase trigger needs at least one phrase")
            out_t.append({"type": "phrase", "phrases": phrases[:10]})
        elif kind == "time":
            out_t.append({"type": "time", "at": _hhmm(t.get("at"), "trigger time"), "days": _days(t.get("days"))})
        elif kind == "event":
            topic = str(t.get("topic", ""))
            if not EVENT_TOPIC_ALLOW.match(topic):
                raise AutomationError(f"routines can't listen to event {topic!r}")
            match = t.get("match") or {}
            if not isinstance(match, dict):
                raise AutomationError("event match must be an object")
            out_t.append({"type": "event", "topic": topic, "match": match})
        else:
            out_t.append({"type": "manual"})
    out_c = []
    for c in conditions:
        kind = c.get("type")
        if kind not in CONDITION_TYPES:
            raise AutomationError(f"unknown condition type {kind!r}")
        if kind == "time_between":
            out_c.append({"type": kind, "after": _hhmm(c.get("after"), "after"), "before": _hhmm(c.get("before"), "before")})
        elif kind == "days":
            out_c.append({"type": kind, "days": _days(c.get("days"))})
        elif kind == "home_state":
            entity = str(c.get("entity_id", "")).strip().lower()
            if not re.match(r"^[a-z_]+\.[a-z0-9_]+$", entity):
                raise AutomationError("a home_state condition needs a Home Assistant entity id like binary_sensor.front_door")
            out_c.append({"type": kind, "entity_id": entity, "state": str(c.get("state", "on")).strip()[:40] or "on"})
        elif kind == "device_online":
            out_c.append({"type": kind, "device_id": str(c.get("device_id", "")).strip()[:80]})
        else:
            out_c.append({"type": kind, "value": bool(c.get("value", True))})
    out_a = []
    for a in actions:
        kind = a.get("type")
        if kind not in ACTION_TYPES:
            raise AutomationError(f"unknown action type {kind!r}")
        a = dict(a)
        if kind in ("say", "notify") and not str(a.get("text", "")).strip():
            raise AutomationError(f"a {kind} action needs text")
        if kind == "wait":
            a["seconds"] = max(0.0, min(600.0, float(a.get("seconds", 1))))
        if kind == "timer" and not (1 <= int(a.get("seconds", 0)) <= 86400):
            raise AutomationError("a timer action needs 1 to 86400 seconds")
        if kind == "command" and not str(a.get("text", "")).strip():
            raise AutomationError("a command action needs the words to run")
        if kind == "run_routine" and not str(a.get("name", "")).strip():
            raise AutomationError("run_routine needs the routine's name")
        if kind == "quiet_mode":
            a["on"] = bool(a.get("on", True))
        out_a.append(a)
    return {"name": name, "description": str(defn.get("description", ""))[:300], "triggers": out_t,
            "conditions": out_c, "actions": out_a, "device": defn.get("device") or "trigger"}


class AutomationEngine(Service):
    name = "automations"
    description = "Runs routines on phrases, times and events"

    def __init__(self, rt):
        self.rt = rt
        self._running: set[int] = set()
        self._recent: dict[int, list[float]] = {}
        self._next_time: dict[tuple[int, int], datetime] = {}
        self._unsubscribe = rt.events.subscribe("*", self._on_event)
        self._refresh_phrases()

    # ------------------------------------------------------------------ storage
    def list(self) -> list[dict[str, Any]]:
        rows = self.rt.db.query("SELECT * FROM routines ORDER BY name")
        return [self._row(r) for r in rows]

    def _row(self, r: dict[str, Any]) -> dict[str, Any]:
        return {"id": r["id"], "name": r["name"], "enabled": bool(r["enabled"]),
                "definition": json.loads(r["definition"]), "updated_at": r["updated_at"], "last_run": r["last_run"]}

    def get(self, routine_id: int) -> dict[str, Any] | None:
        r = self.rt.db.query_one("SELECT * FROM routines WHERE id = ?", (routine_id,))
        return self._row(r) if r else None

    def find(self, name: str) -> dict[str, Any] | None:
        r = self.rt.db.query_one("SELECT * FROM routines WHERE name = ? COLLATE NOCASE", (name.strip(),))
        return self._row(r) if r else None

    def save(self, defn: dict[str, Any], routine_id: int | None = None, enabled: bool = True) -> dict[str, Any]:
        clean = validate(defn)
        clash = self.find(clean["name"])
        if clash and clash["id"] != routine_id:
            raise AutomationError(f"there's already a routine called {clean['name']}")
        self._check_phrase_clashes(clean, routine_id)
        now = utcnow()
        if routine_id is None:
            routine_id = self.rt.db.insert("routines", {"name": clean["name"], "enabled": enabled,
                                                        "definition": json.dumps(clean), "created_at": now,
                                                        "updated_at": now})
        else:
            if not self.get(routine_id):
                raise AutomationError("no such routine")
            self.rt.db.update("routines", "id", routine_id, {"name": clean["name"], "enabled": enabled,
                                                             "definition": json.dumps(clean), "updated_at": now})
        self._next_time = {k: v for k, v in self._next_time.items() if k[0] != routine_id}
        self._refresh_phrases()
        return self.get(routine_id)

    def delete(self, routine_id: int) -> bool:
        n = self.rt.db.execute("DELETE FROM routines WHERE id = ?", (routine_id,)).rowcount
        self._refresh_phrases()
        return n > 0

    def set_enabled(self, routine_id: int, enabled: bool) -> None:
        self.rt.db.update("routines", "id", routine_id, {"enabled": enabled})
        self._refresh_phrases()

    def runs(self, routine_id: int | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if routine_id:
            rows = self.rt.db.query("SELECT * FROM routine_runs WHERE routine_id = ? ORDER BY id DESC LIMIT ?",
                                    (routine_id, limit))
        else:
            rows = self.rt.db.query("SELECT * FROM routine_runs ORDER BY id DESC LIMIT ?", (limit,))
        for r in rows:
            r["log"] = json.loads(r["log"]) if r["log"] else []
        return rows

    def _check_phrase_clashes(self, clean: dict[str, Any], routine_id: int | None) -> None:
        mine = {p for t in clean["triggers"] if t["type"] == "phrase" for p in t["phrases"]}
        for other in self.list():
            if other["id"] == routine_id:
                continue
            theirs = {p for t in other["definition"]["triggers"] if t["type"] == "phrase" for p in t["phrases"]}
            both = mine & theirs
            if both:
                raise AutomationError(f"the phrase '{sorted(both)[0]}' already runs {other['name']}")

    def _refresh_phrases(self) -> None:
        parser = getattr(getattr(self.rt, "assistant", None), "parser", None)
        if parser is None:
            return
        parser.remove_rules("automations")
        for r in self.list():
            if not r["enabled"]:
                continue
            for t in r["definition"]["triggers"]:
                if t["type"] == "phrase":
                    for phrase in t["phrases"]:
                        parser.add_rule(rf"^(?P<name>{re.escape(phrase)})$", "routine.run", "automations")

    # ------------------------------------------------------------------ triggers
    async def run_by_phrase(self, phrase: str, ctx) -> Reply | None:
        """Called by the routine.run skill. Returns None when no routine matches."""
        norm = normalise(phrase)
        for r in self.list():
            if not r["enabled"]:
                continue
            d = r["definition"]
            phrases = {p for t in d["triggers"] if t["type"] == "phrase" for p in t["phrases"]}
            if norm in phrases or norm == normalise(r["name"]):
                rc = RunContext(trigger=f"phrase:{norm}", device_id=ctx.device_id)
                result = await self.run_routine(r["id"], rc)
                speech = " ".join(rc.spoken) if result["status"] != "skipped" else result.get("reason", "")
                return Reply(speech or "Done.", data={"routine": r["name"], "status": result["status"]})
        return None

    async def _on_event(self, event) -> None:
        if event.topic.startswith("automation.") or event.source.startswith("automation:"):
            return  # never trigger routines from routine bookkeeping or from their own actions
        if getattr(self.rt, "safe_mode", False):
            return  # safe mode: only routines started by hand or by phrase
        for r in self.list():
            if not r["enabled"]:
                continue
            for t in r["definition"]["triggers"]:
                if t["type"] != "event" or not topic_matches(t["topic"], event.topic):
                    continue
                if all(event.data.get(k) == v for k, v in t["match"].items()):
                    asyncio.create_task(self.run_routine(r["id"], RunContext(trigger=f"event:{event.topic}",
                                                                      device_id=event.data.get("device_id"))))

    def _due_time_triggers(self, now: datetime) -> list[tuple[int, str]]:
        tz_name = self.rt.config.general.timezone
        due = []
        for r in self.list():
            if not r["enabled"]:
                continue
            for i, t in enumerate(r["definition"]["triggers"]):
                if t["type"] != "time":
                    continue
                key = (r["id"], i)
                rec = {"type": "weekly", "days": [DAY_NAMES.index(d) for d in t["days"]]} if t["days"] else None
                nxt = self._next_time.get(key)
                if nxt is None:
                    self._next_time[key] = next_occurrence(t["at"], tz_name, rec, now)
                    continue
                if now >= nxt:
                    due.append((r["id"], t["at"]))
                    self._next_time[key] = next_occurrence(t["at"], tz_name, rec, now)
        return due

    async def run(self) -> None:  # type: ignore[override]  # Service loop
        while True:
            now = datetime.now(UTC)
            for routine_id, at in self._due_time_triggers(now):
                if not getattr(self.rt, "safe_mode", False):
                    asyncio.create_task(self.run_routine(routine_id, RunContext(trigger=f"time:{at}")))
            await asyncio.sleep(10)

    # ------------------------------------------------------------------ execution
    async def execute(self, routine_id: int, rc: RunContext) -> dict[str, Any]:
        return await self.run_routine(routine_id, rc)

    async def run_routine(self, routine_id: int, rc: RunContext) -> dict[str, Any]:
        r = self.get(routine_id)
        if r is None:
            return {"status": "missing"}
        if routine_id in rc.chain:
            return self._finish(r, rc, "skipped", f"{r['name']} is already running in this chain (loop prevented)")
        if rc.depth > MAX_DEPTH:
            return self._finish(r, rc, "skipped", "routines are nested too deeply (loop prevented)")
        if routine_id in self._running and rc.depth == 0:
            return self._finish(r, rc, "skipped", f"{r['name']} is already running")
        now = time.time()
        recent = [t for t in self._recent.get(routine_id, []) if now - t < 60]
        if len(recent) >= MAX_RUNS_PER_MINUTE:
            return self._finish(r, rc, "skipped", f"{r['name']} ran too often in the last minute (rate limited)")
        self._recent[routine_id] = recent + [now]
        d = r["definition"]
        failed = await self._failed_condition(d["conditions"], rc)
        if failed:
            return self._finish(r, rc, "skipped", f"condition not met: {failed}", spoken=False)
        self._running.add(routine_id)
        rc.chain = rc.chain + (routine_id,)
        status = "ok"
        try:
            for action in d["actions"]:
                try:
                    await self._action(action, rc, d)
                except Exception as exc:  # noqa: BLE001 - one failed step doesn't stop the routine
                    status = "partial"
                    rc.log.append(f"{action['type']}: failed ({exc})")
                    log.warning("routine %s action %s failed: %s", r["name"], action["type"], exc)
        finally:
            self._running.discard(routine_id)
        if rc.depth == 0 and not rc.trigger.startswith("phrase:") and rc.spoken:
            await self.rt.devices.announce(" ".join(rc.spoken), None if d["device"] in ("all", "trigger")
                                           else d["device"])
        return self._finish(r, rc, status, None)

    def _finish(self, r: dict[str, Any], rc: RunContext, status: str, reason: str | None,
                spoken: bool = True) -> dict[str, Any]:
        if reason:
            rc.log.append(reason)
        self.rt.db.insert("routine_runs", {"routine_id": r["id"], "ts": utcnow(), "trigger": rc.trigger,
                                           "status": status, "log": json.dumps(rc.log[-50:])})
        self.rt.db.update("routines", "id", r["id"], {"last_run": utcnow()})
        self.rt.events.publish_nowait("automation.run", {"id": r["id"], "name": r["name"], "status": status,
                                                         "trigger": rc.trigger}, "automations")
        return {"status": status, "reason": reason, "log": rc.log, "spoken": rc.spoken}

    def _principal(self, d: dict[str, Any]) -> Principal:
        role = VOICE_ROLE + ("+personal" if self.rt.config.security.voice_personal_data else "")
        return Principal(user_id=None, username=f"routine:{d['name']}", role=role, kind="routine")

    async def _failed_condition(self, conditions: list[dict[str, Any]], rc: RunContext) -> str | None:
        local = datetime.now(ZoneInfo(self.rt.config.general.timezone))
        hm = local.strftime("%H:%M")
        for c in conditions:
            kind = c["type"]
            if kind == "time_between":
                a, b = c["after"], c["before"]
                inside = a <= hm < b if a <= b else (hm >= a or hm < b)  # windows may cross midnight
                if not inside:
                    return f"time is outside {a}-{b}"
            elif kind == "days":
                if c["days"] and DAY_NAMES[local.weekday()] not in c["days"]:
                    return "not one of the selected days"
            elif kind == "device_online":
                if self.rt.devices.get(c.get("device_id", "")) is None:
                    return f"device {c.get('device_id')} is offline"
            elif kind == "music_playing":
                playing = self.rt.music.state == "playing"
                if playing != bool(c.get("value", True)):
                    return "music state"
            elif kind == "home_state":
                # Reading a state is allowed for any entity (it controls nothing); unknown -> not met.
                ha = self.rt.integrations.get("homeassistant") if hasattr(self.rt, "integrations") else None
                if ha is None or not ha.configured():
                    return "Home Assistant isn't linked"
                try:
                    states = await ha.states()
                except Exception as exc:  # noqa: BLE001 - a failed lookup means the condition isn't met
                    return f"couldn't read {c['entity_id']}: {exc}"
                current = next((st.get("state") for st in states if st.get("entity_id") == c["entity_id"]), None)
                if current is None or str(current).lower() != str(c["state"]).lower():
                    return f"{c['entity_id']} is {current or 'unknown'}, not {c['state']}"
            else:
                return f"unsupported condition {kind}"
        return None

    async def _action(self, a: dict[str, Any], rc: RunContext, d: dict[str, Any]) -> None:
        rt, kind = self.rt, a["type"]
        target = rc.device_id if d["device"] == "trigger" else (None if d["device"] == "all" else d["device"])
        if kind == "say":
            rc.spoken.append(str(a["text"]))
        elif kind == "notify":
            if rt.quiet.active():
                rc.log.append("notify: not announced, because quiet mode is on")
                return
            await rt.devices.announce(str(a["text"]), target, a.get("sound", "notification"))
        elif kind == "next_alarm":
            now = datetime.now(ZoneInfo(rt.config.general.timezone))
            nxt = rt.scheduler.next_alarm()
            rc.spoken.append(f"Your next alarm is at {speak_time(nxt.local_due(), now)}." if nxt
                             else "You don't have an alarm set.")
        elif kind == "quiet_mode":
            if a["on"]:
                until = rt.quiet.turn_on(by=f"routine:{d['name']}")
                rc.log.append(f"quiet_mode: on until {until.strftime('%H:%M')}")
            else:
                rt.quiet.turn_off(by=f"routine:{d['name']}")
                rc.log.append("quiet_mode: off")
        elif kind == "weather":
            res = await rt.weather.answer(a.get("day", "today"), "general", a.get("location"))
            rc.spoken.append(res["speech"])
        elif kind == "news":
            res = await rt.news.briefing(a.get("category", "general"), int(a.get("count", 3)))
            rc.spoken.append(res["speech"])
        elif kind == "agenda":
            cal = rt.integrations.get("calendar")
            if not self._principal(d).can("calendar.read"):
                # Routines speak to whoever is near the speaker, like any voice request.
                rc.log.append("agenda: calendar summaries aren't allowed by voice "
                              "(Settings → Security → let anyone near a speaker hear them)")
            elif cal is not None and cal.configured():
                day = datetime.now(ZoneInfo(rt.config.general.timezone)).date()
                if a.get("day") == "tomorrow":
                    day += timedelta(days=1)
                res = await cal.agenda(day)
                rc.spoken.append(res["speech"])
            else:
                rc.log.append("agenda: no calendar linked")
        elif kind in ("smarthome", "command", "music"):
            text = {"smarthome": lambda: _smarthome_text(a), "music": lambda: f"play {a.get('query', '')}".strip(),
                    "command": lambda: str(a["text"])}[kind]()
            intent = rt.assistant.parser.parse(text)
            if intent is None and not a.get("allow_ai"):
                rc.log.append(f"{kind}: '{text}' needs Claude, which this routine isn't allowed to use")
                return
            reply = await rt.assistant.handle(text, device_id=rc.device_id, principal=self._principal(d),
                                              source="routine", conversation_key=f"routine:{d['name']}")
            rc.log.append(f"{kind}: {text} -> {reply.speech[:120]}")
            if reply.speech and a.get("speak", kind == "command"):
                rc.spoken.append(reply.speech)
        elif kind == "music_stop":
            await rt.music.stop()
        elif kind == "volume":
            for p in ([rt.devices.pipeline(target)] if target else rt.devices.speakers()):
                if p is not None:
                    await p.device.set_volume(int(a.get("level", 40)))
        elif kind == "wait":
            await asyncio.sleep(a["seconds"])
        elif kind == "timer":
            rt.scheduler.create_timer(int(a["seconds"]), a.get("name"), rc.device_id, f"routine:{d['name']}")
        elif kind == "run_routine":
            other = self.find(a["name"])
            if other is None:
                rc.log.append(f"run_routine: no routine called {a['name']}")
                return
            sub = RunContext(trigger=f"routine:{d['name']}", device_id=rc.device_id, depth=rc.depth + 1,
                             chain=rc.chain)
            await self.run_routine(other["id"], sub)
            rc.spoken += sub.spoken
            rc.log += [f"  {line}" for line in sub.log]


def _smarthome_text(a: dict[str, Any]) -> str:
    target, action = a.get("target", ""), a.get("action", "on")
    if action == "brightness":
        return f"set the {target} to {int(a.get('value', 100))} percent"
    if action == "colour":
        return f"turn the {target} {a.get('value', 'white')}"
    return f"turn {action} the {target}"


def builtin_examples() -> list[dict[str, Any]]:
    """Starter routines offered (not installed) in the routine builder."""
    return [
        {"name": "Good morning", "triggers": [{"type": "phrase", "phrases": ["good morning"]}],
         "actions": [{"type": "say", "text": "Good morning."}, {"type": "weather"}, {"type": "agenda"},
                     {"type": "news", "category": "uk", "count": 3}]},
        # The brief's bedtime routine (§20).
        {"name": "Goodnight", "triggers": [{"type": "phrase", "phrases": ["goodnight", "good night"]}],
         "actions": [{"type": "smarthome", "target": "lights", "action": "off"}, {"type": "music_stop"},
                     {"type": "agenda", "day": "tomorrow"}, {"type": "next_alarm"},
                     {"type": "quiet_mode", "on": True}, {"type": "say", "text": "Goodnight."}]},
        {"name": "Weekday wake-up briefing", "triggers": [{"type": "event", "topic": "alarm.stopped",
                                                           "match": {"reason": "dismissed"}}],
         "conditions": [{"type": "days", "days": ["mon", "tue", "wed", "thu", "fri"]},
                        {"type": "time_between", "after": "05:00", "before": "10:00"}],
         "actions": [{"type": "weather"}, {"type": "agenda"}]},
    ]


__all__ = ["AutomationEngine", "AutomationError", "RunContext", "validate", "builtin_examples"]
