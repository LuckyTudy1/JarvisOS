"""Home Assistant smart-home control through its REST API.

Safety model (the AI and voice never get unrestricted control):

* Only entities on the owner's allow-list (exact ids or ``domain.*``) can be controlled.
* Domains in ``blocked_domains`` (locks, alarm panels, covers/garage doors, valves, water
  heaters, sirens, cameras by default) can never be controlled by voice or AI, even if
  allow-listed. Use Home Assistant itself for those.
* Only a small set of services is ever called: turn_on / turn_off / toggle (with brightness
  or colour for lights) and scene/script activation. No arbitrary service calls.
* The long-lived access token lives in the encrypted secret store, never in config files.
"""

from __future__ import annotations

import re
import time
from fnmatch import fnmatch
from typing import Any

from ..skills.base import Reply, SkillContext
from .http import HttpError, request_json

SECRET = "homeassistant.token"
CONTROLLABLE = {"light", "switch", "fan", "input_boolean", "media_player", "scene", "script", "climate",
                "humidifier", "automation"}
ALWAYS_BLOCKED = {"lock", "alarm_control_panel", "siren"}  # cannot be unblocked from config
GENERIC = {"light", "lights", "lamp", "lamps", "the", "my", "all", "everything", "in", "on", "of"}


class HomeAssistantError(Exception):
    pass


class HomeAssistant:
    name = "homeassistant"
    label = "Home Assistant"

    def __init__(self, rt):
        self.rt = rt
        self._states: tuple[float, list[dict[str, Any]]] | None = None

    # ------------------------------------------------------------------ setup
    @property
    def cfg(self):
        return self.rt.config.integrations.homeassistant

    def configured(self) -> bool:
        return bool(self.cfg.url and self.rt.secrets.has(SECRET))

    def status(self) -> dict[str, Any]:
        return {"name": self.name, "label": self.label, "configured": self.configured(), "url": self.cfg.url,
                "allowed_entities": len(self.cfg.allowed_entities)}

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.rt.secrets.get(SECRET)}", "Content-Type": "application/json"}

    async def _call(self, method: str, path: str, body: Any = None) -> Any:
        if not self.configured():
            raise HomeAssistantError("Home Assistant isn't linked.")
        url = self.cfg.url.rstrip("/") + path
        try:
            return await request_json(method, url, json_body=body, headers=self._headers(), timeout=10,
                                      verify=self.cfg.verify_tls)
        except HttpError as exc:
            if exc.status == 401:
                raise HomeAssistantError("Home Assistant rejected the access token.") from exc
            raise HomeAssistantError(f"Home Assistant didn't respond properly ({exc}).") from exc

    async def test(self) -> dict[str, Any]:
        info = await self._call("GET", "/api/")
        return {"ok": True, "message": (info or {}).get("message", "connected")}

    # ------------------------------------------------------------------ entities
    async def states(self, max_age: float = 10.0) -> list[dict[str, Any]]:
        if self._states and time.time() - self._states[0] < max_age:
            return self._states[1]
        data = await self._call("GET", "/api/states") or []
        self._states = (time.time(), data)
        return data

    def blocked(self, entity_id: str) -> bool:
        domain = entity_id.split(".", 1)[0]
        return domain in ALWAYS_BLOCKED or domain in set(self.cfg.blocked_domains) or domain not in CONTROLLABLE

    def allowed(self, entity_id: str) -> bool:
        if self.blocked(entity_id):
            return False
        return any(entity_id == pat or fnmatch(entity_id, pat) for pat in self.cfg.allowed_entities)

    async def entities(self) -> list[dict[str, Any]]:
        out = []
        for s in await self.states():
            eid = s.get("entity_id", "")
            out.append({"entity_id": eid, "name": _friendly(s), "state": s.get("state"),
                        "allowed": self.allowed(eid), "blocked": self.blocked(eid)})
        return sorted(out, key=lambda e: e["entity_id"])

    async def resolve(self, target: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Entities matching a spoken name: (allowed matches, matches that are not allowed)."""
        target = target.lower().strip()
        alias = {k.lower(): v for k, v in self.cfg.aliases.items()}.get(target)
        states = await self.states()
        if alias:
            ids = [alias] if isinstance(alias, str) else list(alias)
            hits = [s for s in states if s.get("entity_id") in ids]
        else:
            hits = _match(target, states)
        return [h for h in hits if self.allowed(h["entity_id"])], [h for h in hits if not self.allowed(h["entity_id"])]

    @staticmethod
    def _in_room(room: str | None, allowed: list[dict[str, Any]], refused: list[dict[str, Any]]):
        """Narrow matches to entities whose name has every word of the room's name, if any do."""
        words = _words(room or "")
        if not words:
            return allowed, refused
        here = [e for e in allowed if words <= _entity_words(e)]
        return (here, [e for e in refused if words <= _entity_words(e)]) if here else (allowed, refused)

    # ------------------------------------------------------------------ actions
    async def set_power(self, entity: dict[str, Any], on: bool) -> None:
        eid = entity["entity_id"]
        domain = eid.split(".", 1)[0]
        if domain in ("scene", "script"):
            if not on:
                raise HomeAssistantError(f"{_friendly(entity)} can't be turned off.")
            await self._call("POST", f"/api/services/{domain}/turn_on", {"entity_id": eid})
        else:
            await self._call("POST", f"/api/services/{domain}/{'turn_on' if on else 'turn_off'}", {"entity_id": eid})
        self._states = None

    async def set_light(self, entity: dict[str, Any], brightness_pct: int | None = None,
                        rgb: tuple[int, int, int] | None = None) -> None:
        eid = entity["entity_id"]
        if not eid.startswith("light."):
            raise HomeAssistantError(f"{_friendly(entity)} isn't a light.")
        body: dict[str, Any] = {"entity_id": eid}
        if brightness_pct is not None:
            body["brightness_pct"] = max(0, min(100, int(brightness_pct)))
        if rgb is not None:
            body["rgb_color"] = list(rgb)
        await self._call("POST", "/api/services/light/turn_on", body)
        self._states = None

    # ------------------------------------------------------------------ voice
    async def handle_intent(self, ctx: SkillContext) -> Reply:
        intent, slots = ctx.intent.name, ctx.slots
        target = slots.get("target", "")
        try:
            allowed, refused = await self.resolve(target)
            if not _words(target):  # "the lights": prefer the ones in the room this device is in
                allowed, refused = self._in_room(_device_room(ctx), allowed, refused)
        except HomeAssistantError as exc:
            return Reply(str(exc), error=True)
        if not allowed:
            if refused:
                return Reply(f"I'm not allowed to control {_friendly(refused[0])}. The owner can change that in the "
                             "Control Centre, except for locks, alarms and other safety devices.")
            return Reply(f"I couldn't find anything called {target}.")
        plural = bool(re.search(r"\b(lights|lamps|all|everything)\b", target))
        if len(allowed) > 1 and not plural and intent != "smarthome.state":
            return Reply(f"I found {len(allowed)} matches: {_join([_friendly(e) for e in allowed])}. "
                         "Which one did you mean?")
        names = _join([_friendly(e) for e in allowed])
        try:
            if intent == "smarthome.state":
                parts = [f"{_friendly(e)} is {_spoken_state(e)}" for e in allowed[:4]]
                return Reply(_cap("; ".join(parts)) + ".")
            if intent == "smarthome.power":
                for e in allowed:
                    await self.set_power(e, bool(slots.get("on")))
                verb = "on" if slots.get("on") else "off"
                if all(e["entity_id"].split(".")[0] in ("scene", "script") for e in allowed):
                    return Reply(f"Okay, {names} activated.")
                return Reply(f"Okay, {names} {'is' if len(allowed) == 1 else 'are'} {verb}.")
            if intent == "smarthome.brightness":
                pct = int(slots.get("percent", 100))
                for e in allowed:
                    if pct == 0:
                        await self.set_power(e, False)
                    else:
                        await self.set_light(e, brightness_pct=pct)
                return Reply(f"Okay, {names} set to {pct} percent.")
            if intent == "smarthome.colour":
                rgb = _hex(slots.get("hex", "#ffffff"))
                for e in allowed:
                    await self.set_light(e, rgb=rgb)
                return Reply(f"Okay, {names} {'is' if len(allowed) == 1 else 'are'} now {slots.get('colour')}.")
        except HomeAssistantError as exc:
            return Reply(str(exc), error=True)
        return Reply("I'm not sure what to do with that device.")


def _friendly(state: dict[str, Any]) -> str:
    return ((state.get("attributes") or {}).get("friendly_name") or state.get("name") or
            state.get("entity_id", "").split(".", 1)[-1].replace("_", " "))


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in GENERIC}


def _entity_words(s: dict[str, Any]) -> set[str]:
    return _words(_friendly(s)) | _words(s.get("entity_id", "").split(".", 1)[-1].replace("_", " "))


def _device_room(ctx: SkillContext) -> str | None:
    conn = ctx.rt.devices.connections.get(ctx.device_id) if ctx.device_id and hasattr(ctx.rt, "devices") else None
    return getattr(conn, "room", None)


def _match(target: str, states: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tw = _words(target)
    wants_light = bool(re.search(r"\b(light|lights|lamp|lamps)\b", target))
    scored = []
    for s in states:
        eid = s.get("entity_id", "")
        names = _entity_words(s)
        if not tw:  # "the lights": every light (never switches, which may power other things)
            if wants_light and eid.startswith("light."):
                scored.append((1.0, s))
            continue
        if wants_light and not eid.startswith(("light.", "switch.")):  # a lamp may be on a smart plug
            continue
        overlap = len(tw & names) / len(tw)
        if overlap > 0:
            scored.append((overlap, s))
    if not scored:
        return []
    best = max(score for score, _ in scored)
    return [s for score, s in scored if score == best]


def _spoken_state(s: dict[str, Any]) -> str:
    st = s.get("state", "unknown")
    if st in ("on", "off"):
        return st
    return {"unavailable": "unavailable", "unknown": "in an unknown state"}.get(st, st)


def _join(items: list[str]) -> str:
    items = items[:5]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _hex(value: str) -> tuple[int, int, int]:
    v = value.lstrip("#")
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)
