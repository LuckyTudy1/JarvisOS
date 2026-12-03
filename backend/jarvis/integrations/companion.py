"""Client for paired computers running ``jarvis-companion``.

Each paired computer has an entry in ``integrations.companions`` (name + URL) and a pairing
secret in the secret store (``companion.<name>``). JARVIS can only ask for the fixed actions the
companion implements: stats, open an app from the companion's own allow-list, lock.
"""

from __future__ import annotations

import json
import re
from typing import Any

from jarvis_companion.protocol import sign

from ..skills.base import Reply, SkillContext
from .http import HttpError, client


class CompanionError(Exception):
    pass


class CompanionService:
    name = "companion"
    label = "Computers"

    def __init__(self, rt):
        self.rt = rt

    def entries(self) -> list[Any]:
        return [c for c in self.rt.config.integrations.companions if self.rt.secrets.has(f"companion.{c.name}")]

    def configured(self) -> bool:
        return bool(self.entries())

    def status(self) -> dict[str, Any]:
        return {"name": self.name, "label": self.label, "configured": self.configured(),
                "computers": [{"name": c.name, "url": c.url} for c in self.rt.config.integrations.companions],
                "paired": [c.name for c in self.entries()]}

    def pick(self, name: str | None) -> Any:
        entries = self.entries()
        if not entries:
            raise CompanionError("No computer is paired with me yet.")
        generic = ("computer", "pc", "laptop", "desktop")
        if name and name.lower() not in generic:
            wanted = name.lower().strip()
            short = re.sub(r"\s+(?:computer|pc|laptop|desktop)$", "", wanted)  # "the study pc" -> "study"
            for c in entries:
                if c.name.lower() in (wanted, short):
                    return c
            if len(entries) > 1:  # never guess which computer: it might be someone else's
                names = [c.name for c in entries]
                known = ", ".join(names[:-1]) + " and " + names[-1]
                raise CompanionError(f"I don't know a computer called {name}. I know {known}.")
        return entries[0]

    async def request(self, entry, method: str, path: str, payload: dict | None = None) -> dict[str, Any]:
        secret = self.rt.secrets.get(f"companion.{entry.name}") or ""
        body = json.dumps(payload).encode() if payload is not None else b""
        headers = sign(secret, method, path, body)
        if body:
            headers["Content-Type"] = "application/json"
        try:
            async with client(8.0, headers=headers) as c:
                r = await c.request(method, entry.url.rstrip("/") + path, content=body or None)
        except Exception as exc:  # noqa: BLE001
            raise CompanionError(f"I couldn't reach {entry.name}. Is the companion running?") from exc
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code == 401:
            raise CompanionError(f"{entry.name} rejected my credentials. Pair it again in the Control Centre.")
        if r.status_code >= 400 and r.status_code != 403:
            raise CompanionError(data.get("error") or f"{entry.name} returned an error.")
        data["_status"] = r.status_code
        return data

    async def handle_intent(self, ctx: SkillContext) -> Reply:
        try:
            entry = self.pick(ctx.slots.get("computer"))
            if ctx.intent.name == "computer.open":
                app = (ctx.slots.get("app") or "").strip()
                res = await self.request(entry, "POST", "/v1/open", {"app": app})
                if res["_status"] == 403:
                    allowed = res.get("allowed") or []
                    hint = f" Allowed apps are: {', '.join(allowed[:6])}." if allowed else ""
                    return Reply(f"{app.capitalize()} isn't on the list of apps I may open on {entry.name}.{hint}")
                return Reply(f"Opening {app} on {entry.name}.")
            if ctx.intent.name == "computer.lock":
                res = await self.request(entry, "POST", "/v1/lock", {})
                if res["_status"] == 403:
                    return Reply(f"Locking isn't available on {entry.name}.")
                return Reply(f"{entry.name.capitalize()} is locked.")
            s = await self.request(entry, "GET", "/v1/stats")
            return Reply(speak_stats(entry.name, s, ctx.slots.get("metric", "all")), data={"stats": s})
        except CompanionError as exc:
            return Reply(str(exc), error=True)
        except HttpError as exc:
            return Reply(f"That didn't work: {exc}", error=True)


def speak_stats(name: str, s: dict[str, Any], metric: str) -> str:
    cpu = f"{round(s.get('cpu_percent', 0))} percent CPU"
    mem = f"{s.get('memory_used_gb')} of {s.get('memory_total_gb')} gigabytes of memory"
    disk = f"{s.get('disk_free_gb')} gigabytes of disk space free"
    if metric in ("cpu",):
        return f"{name.capitalize()} is using {cpu}."
    if metric in ("ram", "memory"):
        return f"{name.capitalize()} is using {mem}."
    if metric in ("disk", "storage", "disk space"):
        return f"{name.capitalize()} has {disk}."
    if metric == "gpu":
        return f"I can't read GPU usage on {name} yet. It's using {cpu}."
    out = f"{name.capitalize()} is using {cpu} and {mem}, with {disk}."
    if "battery_percent" in s:
        out += f" The battery is at {s['battery_percent']} percent."
    return out
