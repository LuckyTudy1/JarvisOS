"""Registers account integrations and their AI tools with the runtime."""

from __future__ import annotations

from .calendar import CalendarService
from .companion import CompanionService
from .email import EmailService
from .homeassistant import HomeAssistant
from .oauth import OAuthManager
from .spotify import SpotifyService


def setup(rt) -> None:
    rt.oauth = OAuthManager(rt)
    for svc in (HomeAssistant(rt), CalendarService(rt), EmailService(rt), CompanionService(rt), SpotifyService(rt)):
        rt.integrations.add(svc.name, svc)
    rt.extensions["oauth"] = rt.oauth
    _register_tools(rt)


def _register_tools(rt) -> None:
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    from ..ai.tools import Tool

    tools = rt.ai.tools
    ha: HomeAssistant = rt.integrations.get("homeassistant")
    cal: CalendarService = rt.integrations.get("calendar")
    mail: EmailService = rt.integrations.get("email")

    async def home_state(inp, _p):
        if not ha.configured():
            return "Home Assistant is not linked."
        allowed, refused = await ha.resolve(inp["name"])
        out = [{"name": (e.get("attributes") or {}).get("friendly_name", e["entity_id"]), "state": e.get("state")}
               for e in allowed]
        return out or ("Not permitted to access that device." if refused else "No such device.")

    async def home_control(inp, _p):
        if not ha.configured():
            return "Home Assistant is not linked."
        allowed, refused = await ha.resolve(inp["name"])
        if not allowed:
            return "Not permitted to control that device." if refused else "No such device."
        if len(allowed) > 1 and not inp.get("all_matches"):
            return {"ambiguous": [(e.get("attributes") or {}).get("friendly_name", e["entity_id"]) for e in allowed]}
        for e in allowed:
            if inp["action"] in ("on", "off"):
                await ha.set_power(e, inp["action"] == "on")
            elif inp["action"] == "brightness":
                await ha.set_light(e, brightness_pct=int(inp.get("brightness_percent", 100)))
        return f"Done: {inp['action']} for {len(allowed)} device(s)."

    async def calendar_events(inp, _p):
        if not cal.configured():
            return "No calendar is linked."
        tz = ZoneInfo(rt.config.general.timezone)
        start = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=inp.get("offset_days", 0))
        events, errors = await cal.events(start, start + timedelta(days=max(1, min(14, inp.get("days", 1)))))
        return {"events": [e.to_dict() for e in events[:30]], "errors": errors}

    async def unread_email(_inp, _p):
        if not mail.configured():
            return "No email account is linked."
        return await mail.unread()

    tools.register(Tool("get_home_device_state", "Get the state of a smart-home device by its spoken name.",
                        {"type": "object", "properties": {"name": {"type": "string", "maxLength": 80}},
                         "required": ["name"], "additionalProperties": False}, home_state,
                        permission="smarthome.control", source="homeassistant"))
    tools.register(Tool("control_home_device",
                        "Turn an allow-listed smart-home device on or off or set a light's brightness. Locks, "
                        "alarms, doors and other safety devices can never be controlled.",
                        {"type": "object", "properties": {
                            "name": {"type": "string", "maxLength": 80},
                            "action": {"type": "string", "enum": ["on", "off", "brightness"]},
                            "brightness_percent": {"type": "integer", "minimum": 1, "maximum": 100},
                            "all_matches": {"type": "boolean"}},
                         "required": ["name", "action"], "additionalProperties": False}, home_control,
                        permission="smarthome.control", source="homeassistant"))
    tools.register(Tool("get_calendar_events", "List calendar events, starting offset_days from today for days days.",
                        {"type": "object", "properties": {"offset_days": {"type": "integer", "minimum": -1, "maximum": 30},
                                                          "days": {"type": "integer", "minimum": 1, "maximum": 14}},
                         "additionalProperties": False}, calendar_events, permission="calendar.read",
                        untrusted_output=True, source="calendar"))
    tools.register(Tool("get_unread_email_summary", "Unread email count with senders and subjects (no message bodies).",
                        {"type": "object", "properties": {}, "additionalProperties": False}, unread_email,
                        permission="email.read", untrusted_output=True, source="email"))
