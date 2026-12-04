"""Quiet mode, for the night. The brief's bedtime routine (§20) ends with "activate quiet mode".

While it is on, JARVIS plays no chimes, speaks more softly, and routines don't make
announcements. Alarms and timers still ring as usual. It ends by itself at
``voice.quiet_until`` (07:00 by default), or when someone turns it off. The state is kept in the
database, so a restart doesn't end it early.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .db import utcnow

QUIET_GAIN_DB = -10.0  # speech is about a third as loud


class QuietMode:
    def __init__(self, rt):
        self.rt = rt

    def _now(self) -> datetime:
        return datetime.now(ZoneInfo(self.rt.config.general.timezone))

    def _load(self) -> dict[str, Any]:
        row = self.rt.db.query_one("SELECT value FROM kv WHERE namespace = 'quiet' AND key = 'state'")
        return json.loads(row["value"]) if row else {}

    def _save(self, state: dict[str, Any]) -> None:
        self.rt.db.execute("INSERT INTO kv(namespace, key, value, updated_at) VALUES ('quiet', 'state', ?, ?) "
                           "ON CONFLICT(namespace, key) DO UPDATE SET value = excluded.value, "
                           "updated_at = excluded.updated_at", (json.dumps(state), utcnow().isoformat()))

    def until(self) -> datetime | None:
        """When quiet mode ends, or None if it is off. Ends it if its time has passed."""
        state = self._load()
        if not state.get("on"):
            return None
        until = datetime.fromisoformat(state["until"])
        if self._now() >= until:
            self._save({"on": False})
            self.rt.events.publish_nowait("quiet.changed", {"on": False, "reason": "ended"}, "assistant")
            return None
        return until

    def active(self) -> bool:
        return self.until() is not None

    def turn_on(self, by: str = "voice") -> datetime:
        now = self._now()
        hour, minute = (int(x) for x in self.rt.config.voice.quiet_until.split(":"))
        end = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if end <= now:
            end += timedelta(days=1)
        self._save({"on": True, "until": end.isoformat(), "since": now.isoformat(), "by": by})
        self.rt.events.publish_nowait("quiet.changed", {"on": True, "until": end.isoformat(), "by": by}, "assistant")
        return end

    def turn_off(self, by: str = "voice") -> bool:
        was_on = self.active()
        self._save({"on": False})
        if was_on:
            self.rt.events.publish_nowait("quiet.changed", {"on": False, "reason": "turned off", "by": by},
                                          "assistant")
        return was_on

    def status(self) -> dict[str, Any]:
        until = self.until()
        return {"on": until is not None, "until": until.isoformat() if until else None,
                "ends_at": self.rt.config.voice.quiet_until}
