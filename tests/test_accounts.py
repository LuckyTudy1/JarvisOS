"""Home Assistant, calendars, email, paired computers, Spotify and OAuth - against fakes.

No real accounts are used: every external service is replaced by a local fake or a mocked
HTTP layer, so these tests show the logic and the safety rules, not live connectivity.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import pytest

from conftest import OWNER_PASSWORD
from jarvis.integrations import calendar as cal_mod
from jarvis.integrations import homeassistant as ha_mod
from jarvis.integrations import oauth as oauth_mod
from jarvis.integrations import spotify as sp_mod
from jarvis.integrations.calendar import expand, parse_ics, speak_agenda
from jarvis_companion.protocol import Verifier, sign

LONDON = ZoneInfo("Europe/London")


# ---------------------------------------------------------------------------- Home Assistant
STATES = [
    {"entity_id": "light.bedroom", "state": "off", "attributes": {"friendly_name": "Bedroom Light"}},
    {"entity_id": "light.kitchen", "state": "on", "attributes": {"friendly_name": "Kitchen Light"}},
    {"entity_id": "switch.desk_lamp", "state": "off", "attributes": {"friendly_name": "Desk Lamp"}},
    {"entity_id": "switch.heater", "state": "off", "attributes": {"friendly_name": "Garage Heater"}},
    {"entity_id": "lock.front_door", "state": "locked", "attributes": {"friendly_name": "Front Door"}},
    {"entity_id": "cover.garage_door", "state": "closed", "attributes": {"friendly_name": "Garage Door"}},
]


@pytest.fixture
def ha(runtime, monkeypatch):
    calls = []

    async def fake_request(method, url, json_body=None, headers=None, timeout=10, verify=True, **kw):
        assert headers["Authorization"] == "Bearer ha-token"
        if url.endswith("/api/states"):
            return STATES
        calls.append((method, url.split("8123")[1], json_body))  # service calls only
        return []

    monkeypatch.setattr(ha_mod, "request_json", fake_request)
    runtime.config_manager.update("integrations.homeassistant.url", "http://ha.local:8123")
    runtime.config_manager.update("integrations.homeassistant.allowed_entities",
                                  ["light.*", "switch.desk_lamp", "lock.front_door", "cover.garage_door"])
    runtime.secrets.set("homeassistant.token", "ha-token")
    return runtime, calls


async def say(rt, text, principal=None):
    return await rt.assistant.handle(text, principal=principal or _owner(rt))


async def test_ha_controls_only_allowed_devices(ha):
    rt, calls = ha
    r = await say(rt, "turn on the bedroom light")
    assert r.speech == "Okay, Bedroom Light is on."
    assert calls[-1] == ("POST", "/api/services/light/turn_on", {"entity_id": "light.bedroom"})
    r = await say(rt, "turn off the lights")  # every allowed light, never switches
    assert "Bedroom Light and Kitchen Light are off" in r.speech
    assert [c[2]["entity_id"] for c in calls[-2:]] == ["light.bedroom", "light.kitchen"]
    r = await say(rt, "turn on the desk lamp")  # a lamp on a smart plug
    assert calls[-1][1] == "/api/services/switch/turn_on"
    n = len(calls)
    r = await say(rt, "turn on the garage heater")  # exists but not allow-listed
    assert "not allowed to control Garage Heater" in r.speech and len(calls) == n
    r = await say(rt, "set the bedroom light to 40 percent")
    assert calls[-1][2] == {"entity_id": "light.bedroom", "brightness_pct": 40}
    r = await say(rt, "turn the kitchen light blue")
    assert calls[-1][2]["rgb_color"] == [0, 0, 255]


async def test_ha_lights_from_a_device_mean_the_lights_in_its_room(ha):
    from types import SimpleNamespace

    rt, calls = ha
    rt.devices.connections["kitchen-dot"] = SimpleNamespace(room="Kitchen")
    rt.devices.connections["hall-dot"] = SimpleNamespace(room="Hall")  # no lights named "hall"
    try:
        r = await rt.assistant.handle("turn off the lights", device_id="kitchen-dot", principal=_owner(rt))
        assert r.speech == "Okay, Kitchen Light is off."
        assert calls[-1][2] == {"entity_id": "light.kitchen"}
        n = len(calls)
        await rt.assistant.handle("turn off the lights", device_id="hall-dot", principal=_owner(rt))
        assert [c[2]["entity_id"] for c in calls[n:]] == ["light.bedroom", "light.kitchen"]  # all of them
        await rt.assistant.handle("turn on the bedroom light", device_id="kitchen-dot", principal=_owner(rt))
        assert calls[-1][2] == {"entity_id": "light.bedroom"}  # a named light is never narrowed to the room
    finally:
        rt.devices.connections.pop("kitchen-dot")
        rt.devices.connections.pop("hall-dot")


async def test_ha_safety_domains_are_never_controlled(ha):
    rt, calls = ha
    n = len(calls)
    # allow-listed by mistake, but locks and covers are blocked for voice and AI regardless
    r = await say(rt, "turn off the front door")
    assert "not allowed" in r.speech and len(calls) == n
    r = await say(rt, "turn on the garage door")
    assert "not allowed" in r.speech and len(calls) == n
    ha_ = rt.integrations.get("homeassistant")
    rt.config_manager.update("integrations.homeassistant.blocked_domains", [])
    assert not ha_.allowed("lock.front_door")  # cannot be unblocked from config
    from jarvis.ai.providers.base import ToolCall

    out = await rt.ai.tools.execute(ToolCall("t1", "control_home_device", {"name": "front door", "action": "off"}),
                                    _owner(rt))
    assert "Not permitted" in out.content and len(calls) == n


async def test_ha_unlinked_is_explicit(runtime):
    r = await runtime.assistant.handle("turn on the bedroom light", principal=_owner(runtime))
    assert "isn't set up yet" in r.speech


def _owner(rt):
    from jarvis.security.auth import Principal

    return Principal(user_id=1, username="owner", role="owner", kind="user")


# ---------------------------------------------------------------------------- calendars
ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:dentist
DTSTART;TZID=Europe/London:20261203T093000
DTEND;TZID=Europe/London:20261203T101500
SUMMARY:Dentist\\, Dr Patel
LOCATION:High Street
END:VEVENT
BEGIN:VEVENT
UID:bins
DTSTART;VALUE=DATE:20261203
DTEND;VALUE=DATE:20261204
SUMMARY:Bin day
RRULE:FREQ=WEEKLY;BYDAY=TH
END:VEVENT
BEGIN:VEVENT
UID:standup
DTSTART:20261123T140000Z
DURATION:PT15M
SUMMARY:Team stand-up
RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;UNTIL=20261231T235959Z
EXDATE:20261204T140000Z
END:VEVENT
BEGIN:VEVENT
UID:standup
RECURRENCE-ID:20261207T140000Z
DTSTART:20261207T160000Z
DURATION:PT15M
SUMMARY:Team stand-up (moved)
END:VEVENT
BEGIN:VEVENT
UID:cancelled
DTSTART:20261203T180000Z
DTEND:20261203T190000Z
SUMMARY:Cancelled thing
STATUS:CANCELLED
END:VEVENT
BEGIN:VEVENT
UID:monthly
DTSTART;TZID=GMT Standard Time:20261005T190000
DURATION:PT1H
SUMMARY:Book club
RRULE:FREQ=MONTHLY;BYDAY=1SA;COUNT=6
END:VEVENT
END:VCALENDAR
"""


def _day(d: date):
    start = datetime(d.year, d.month, d.day, tzinfo=LONDON)
    return start, start + timedelta(days=1)


def test_ics_parsing_and_recurrence():
    raw = parse_ics(ICS, LONDON, "home")
    today = expand(raw, *_day(date(2026, 12, 3)))
    assert [e.title for e in today] == ["Bin day", "Dentist, Dr Patel", "Team stand-up"]
    assert today[0].all_day and today[1].location == "High Street"
    assert "Cancelled thing" not in [e.title for e in today]
    friday = expand(raw, *_day(date(2026, 12, 4)))
    assert [e.title for e in friday] == []  # EXDATE removed the stand-up
    monday = expand(raw, *_day(date(2026, 12, 7)))
    assert [e.title for e in monday] == ["Team stand-up (moved)"]  # override replaces the instance
    weekend = expand(raw, *_day(date(2026, 12, 5)))
    assert [e.title for e in weekend] == ["Book club"]  # first Saturday of December
    assert weekend[0].start.astimezone(LONDON).hour == 19
    assert len(expand(raw, *_day(date(2027, 4, 3)))) == 1  # 6th and last (Nov..Apr)
    assert expand(raw, *_day(date(2027, 5, 1))) == []  # COUNT=6 reached
    speech = speak_agenda(today, date(2026, 12, 3), date(2026, 12, 3), tz=LONDON)
    assert speech == "You have 3 events today: Bin day, all day; Dentist, Dr Patel at 9:30am; Team stand-up at 2pm."


def test_ics_dst_and_floating_times():
    ics = ("BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:x\nDTSTART:20261024T083000\nDURATION:PT30M\nSUMMARY:Run\n"
           "RRULE:FREQ=DAILY;COUNT=3\nEND:VEVENT\nEND:VCALENDAR")
    raw = parse_ics(ics, LONDON)
    # floating local time stays at 8:30 local across the end of BST (25 Oct 2026)
    for d in (date(2026, 10, 24), date(2026, 10, 25), date(2026, 10, 26)):
        ev = expand(raw, *_day(d))
        assert len(ev) == 1 and ev[0].start.astimezone(LONDON).strftime("%H:%M") == "08:30"


async def test_calendar_voice_and_privacy(runtime, tmp_path):
    f = tmp_path / "home.ics"
    f.write_text(ICS)
    runtime.secrets.set("calendar.ics.home", str(f))
    cal = runtime.integrations.get("calendar")
    res = await cal.agenda(date(2026, 12, 3))
    assert "Dentist" in res["speech"] and not res["errors"]
    # anonymous voice users don't get private calendar data unless the owner opts in
    from jarvis.devices.simulated import SimulatedDevice

    dev = SimulatedDevice()
    await runtime.devices.attach(dev)
    voice = runtime.devices.voice_principal(dev)
    r = await runtime.assistant.handle("what's on my calendar today", principal=voice)
    assert "Dentist" not in r.speech and "calendar" in r.speech.lower()


async def test_google_and_microsoft_calendars(runtime, monkeypatch):
    async def fake_token(provider):
        return f"{provider}-token"

    async def fake_request(method, url, params=None, headers=None, **kw):
        if "googleapis" in url:
            assert params["singleEvents"] == "true" and headers["Authorization"] == "Bearer google-token"
            return {"items": [{"summary": "School run", "start": {"dateTime": "2026-12-03T08:15:00+00:00"},
                               "end": {"dateTime": "2026-12-03T08:45:00+00:00"}},
                              {"summary": "Gone", "status": "cancelled", "start": {"date": "2026-12-03"}}]}
        assert "graph.microsoft.com" in url and "outlook.timezone" in headers["Prefer"]
        return {"value": [{"subject": "Payroll", "isAllDay": False, "start": {"dateTime": "2026-12-03T11:00:00.0000000"},
                           "end": {"dateTime": "2026-12-03T12:00:00.0000000"}, "location": {"displayName": ""}}]}

    monkeypatch.setattr(cal_mod, "request_json", fake_request)
    monkeypatch.setattr(runtime.oauth, "connected", lambda p: p in ("google", "microsoft"))
    monkeypatch.setattr(runtime.oauth, "access_token", fake_token)
    res = await runtime.integrations.get("calendar").agenda(date(2026, 12, 3))
    assert [e["title"] for e in res["events"]] == ["School run", "Payroll"]


# ---------------------------------------------------------------------------- email
async def test_email_reading_and_approval_gated_sending(runtime, monkeypatch):
    mail = runtime.integrations.get("email")
    runtime.config_manager.update("integrations.email.imap_host", "imap.example.com")
    runtime.config_manager.update("integrations.email.smtp_host", "smtp.example.com")
    runtime.config_manager.update("integrations.email.imap_username", "me@example.com")
    runtime.config_manager.update("integrations.email.contacts", {"mum": "mum@example.com"})
    runtime.secrets.set("email.password", "app-password")
    monkeypatch.setattr(mail, "_fetch_unread", lambda token, limit: {"unread": 2, "messages": [
        {"from": "Royal Mail", "subject": "Your parcel is on its way"}, {"from": "Ann", "subject": "Lunch?"}]})
    sent = []
    monkeypatch.setattr(mail, "_send_now", lambda token, msg: sent.append(msg))
    owner = _owner(runtime)
    r = await runtime.assistant.handle("do i have any new emails", principal=owner)
    assert r.speech == "You have 2 unread emails. From Royal Mail: Your parcel is on its way. From Ann: Lunch?."
    r = await runtime.assistant.handle("send an email to mum saying I'll be home at six", principal=owner)
    assert "won't be sent until it's approved" in r.speech and sent == []
    pending = runtime.approvals.pending()
    assert pending[0]["action"] == "email.send" and pending[0]["details"]["to"] == "mum@example.com"
    a = await runtime.approvals.approve(pending[0]["id"], "owner")
    assert a.status == "approved" and sent[0]["To"] == "mum@example.com"
    assert "home at six" in sent[0].get_content()
    r = await runtime.assistant.handle("send an email to the bank saying hello", principal=owner)
    assert "don't have an email address for the bank" in r.speech


# ---------------------------------------------------------------------------- companion
def test_companion_signature_and_replay():
    v = Verifier("s3cret-s3cret-s3cret")
    h = sign("s3cret-s3cret-s3cret", "POST", "/v1/open", b'{"app":"x"}', nonce="n1")
    assert v.verify(h, "POST", "/v1/open", b'{"app":"x"}')
    assert not v.verify(h, "POST", "/v1/open", b'{"app":"x"}')  # replay
    h2 = sign("s3cret-s3cret-s3cret", "POST", "/v1/open", b'{"app":"x"}')
    assert not v.verify(h2, "POST", "/v1/open", b'{"app":"y"}')  # body tampered
    old = sign("s3cret-s3cret-s3cret", "GET", "/v1/stats", ts=time.time() - 120)
    assert not v.verify(old, "GET", "/v1/stats", b"")  # stale
    wrong = sign("other-secret-other", "GET", "/v1/stats")
    assert not v.verify(wrong, "GET", "/v1/stats", b"")


@pytest.fixture
def companion_server():
    from jarvis_companion import server as srv_mod

    launched = []
    cfg = {"name": "desktop", "secret": "pairing-secret-123456", "apps": {"firefox": ["firefox"]},
           "allow_lock": True, "allowed_clients": []}
    srv = srv_mod.make_server(cfg, "127.0.0.1", 0)
    srv.RequestHandlerClass.launcher = staticmethod(lambda argv: launched.append(argv))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", cfg, launched
    srv.shutdown()


async def test_companion_end_to_end(runtime, companion_server, monkeypatch):
    url, cfg, launched = companion_server
    runtime.config_manager.update("integrations.companions", [{"name": "desktop", "url": url}])
    runtime.secrets.set("companion.desktop", cfg["secret"])
    owner = _owner(runtime)
    r = await runtime.assistant.handle("open firefox on desktop", principal=owner)
    assert r.speech == "Opening firefox on desktop." and launched == [["firefox"]]
    # a second computer: names must match ("the desktop pc" is "desktop"), and JARVIS never guesses
    runtime.config_manager.update("integrations.companions", [{"name": "desktop", "url": url},
                                                              {"name": "Study Laptop", "url": "http://127.0.0.1:9"}])
    runtime.secrets.set("companion.Study Laptop", "another-secret-another")
    r = await runtime.assistant.handle("open firefox on the desktop pc", principal=owner)
    assert r.speech == "Opening firefox on desktop." and len(launched) == 2
    r = await runtime.assistant.handle("open firefox on the kitchen pc", principal=owner)
    assert r.speech == "I don't know a computer called kitchen pc. I know desktop and Study Laptop." and len(launched) == 2
    runtime.config_manager.update("integrations.companions", [{"name": "desktop", "url": url}])
    launched.pop()
    r = await runtime.assistant.handle("open the terminal on desktop", principal=owner)
    assert "isn't on the list of apps" in r.speech and len(launched) == 1  # never arbitrary commands
    r = await runtime.assistant.handle("how much ram is my computer using", principal=owner)
    assert "gigabytes of memory" in r.speech
    # psutil is optional on the PC; without it JARVIS says so instead of "is the companion running?"
    from jarvis_companion import server as srv_mod

    def no_psutil():
        raise ImportError("No module named 'psutil'")

    monkeypatch.setattr(srv_mod, "stats", no_psutil)
    r = await runtime.assistant.handle("how much ram is my computer using", principal=owner)
    assert "needs the psutil package" in r.speech and "running" not in r.speech
    runtime.secrets.set("companion.desktop", "wrong-secret-wrong-secret")
    r = await runtime.assistant.handle("open firefox on desktop", principal=owner)
    assert "rejected my credentials" in r.speech and len(launched) == 1


def test_companion_stats_on_a_computer_without_a_battery_folder(monkeypatch):
    """On Linux without /sys/class/power_supply, psutil raises instead of saying there's no
    battery. The memory and disk answers must not be lost with it (found on emulated ARM)."""
    psutil = pytest.importorskip("psutil")
    from jarvis_companion import server as srv_mod

    def missing():
        raise FileNotFoundError(2, "No such file or directory", "/sys/class/power_supply")

    monkeypatch.setattr(psutil, "sensors_battery", missing)
    out = srv_mod.stats()
    assert out["memory_total_gb"] > 0 and out["disk_total_gb"] > 0 and "battery_percent" not in out


# ---------------------------------------------------------------------------- OAuth + Spotify
async def test_oauth_pkce_flow_and_refresh(runtime, monkeypatch):
    posts = []

    async def fake_request(method, url, data=None, **kw):
        posts.append(data)
        if data["grant_type"] == "authorization_code":
            return {"access_token": "at-1", "refresh_token": "rt-1", "expires_in": 3600, "scope": "x"}
        return {"access_token": "at-2", "expires_in": 3600}

    monkeypatch.setattr(oauth_mod, "request_json", fake_request)
    om = runtime.oauth
    with pytest.raises(oauth_mod.OAuthError):
        om.start("spotify")  # no client id yet
    om.set_client("spotify", "my-client-id")
    url = om.start("spotify")
    q = parse_qs(urlparse(url).query)
    assert q["code_challenge_method"] == ["S256"] and q["client_id"] == ["my-client-id"]
    assert q["redirect_uri"][0].startswith("http://127.0.0.1:")
    # pasted-URL completion (browser on another computer)
    provider = await om.complete_from_url(f"http://127.0.0.1:8780/api/v1/oauth/callback?code=abc&state={q['state'][0]}")
    assert provider == "spotify" and posts[0]["code_verifier"] and "client_secret" not in posts[0]
    with pytest.raises(oauth_mod.OAuthError):
        await om.complete(q["state"][0], "abc")  # one-time state
    assert await om.access_token("spotify") == "at-1"
    rec = om.tokens("spotify")
    rec["expires_at"] = 0
    runtime.secrets.set("oauth.spotify.tokens", json.dumps(rec))
    assert await om.access_token("spotify") == "at-2" and om.tokens("spotify")["refresh_token"] == "rt-1"
    res = om.disconnect("spotify")
    assert not om.connected("spotify") and "spotify.com" in res["note"]
    assert "access_token" not in json.dumps(runtime.secrets.names())  # only names, never values


async def test_spotify_playback(runtime, monkeypatch):
    calls = []

    async def fake_token(provider):
        return "sp-token"

    async def fake_request(method, url, params=None, json_body=None, headers=None, **kw):
        path = url.replace(sp_mod.API, "")
        calls.append((method, path, json_body))
        if path == "/me/player/devices":
            return {"devices": [{"id": "dev1", "name": "Desktop", "is_active": False}]}
        if path == "/search":
            return {"tracks": {"items": []}, "playlists": {"items": [{"type": "playlist", "name": "Chill Vibes",
                                                                      "uri": "spotify:playlist:1"}]}}
        if path == "/me/player/pause" and runtime._premium is False:
            raise sp_mod.HttpError("HTTP 403", 403)
        return None

    runtime._premium = True
    monkeypatch.setattr(sp_mod, "request_json", fake_request)
    monkeypatch.setattr(runtime.oauth, "connected", lambda p: p == "spotify")
    monkeypatch.setattr(runtime.oauth, "access_token", fake_token)
    owner = _owner(runtime)
    r = await runtime.assistant.handle("play my chill playlist on spotify", principal=owner)
    assert r.speech == "Playing Chill Vibes on Spotify."
    assert calls[-1] == ("PUT", "/me/player/play", {"context_uri": "spotify:playlist:1"})
    runtime._premium = False
    r = await runtime.assistant.handle("pause", principal=owner)
    assert "Premium" in r.speech


# ---------------------------------------------------------------------------- API
def test_integrations_api_and_reauth_for_allow_list(owner_client, runtime, monkeypatch):
    r = owner_client.get("/api/v1/integrations")
    names = {i["name"] for i in r.json()["integrations"]}
    assert {"homeassistant", "calendar", "email", "companion", "spotify"} <= names
    assert {o["provider"] for o in r.json()["oauth"]} == {"google", "microsoft", "spotify"}
    body = {"allowed_entities": ["light.*"]}
    assert owner_client.put("/api/v1/integrations/homeassistant/allowed", json=body).status_code == 401
    r = owner_client.put("/api/v1/integrations/homeassistant/allowed", json=body | {"password": OWNER_PASSWORD})
    assert r.status_code == 200 and runtime.config.integrations.homeassistant.allowed_entities == ["light.*"]
    assert runtime.db.scalar("SELECT COUNT(*) FROM audit_log WHERE action='permissions.change'") == 1
    r = owner_client.get("/api/v1/oauth/callback?state=bogus&code=x")
    assert r.status_code == 200 and "expired" in r.text


def test_email_contacts_can_be_managed_in_the_control_centre(owner_client, runtime):
    """The voice reply for an unknown recipient sends people to the Control Centre, so it has to
    be possible there; contact addresses are personal data, so members can't read them."""
    c = owner_client
    r = c.put("/api/v1/integrations/email/contacts", json={"contacts": {"  My  Mum ": "mum@example.com"}})
    assert r.status_code == 200 and r.json()["contacts"] == {"my mum": "mum@example.com"}
    assert runtime.integrations.get("email").resolve_recipient("My Mum") == "mum@example.com"
    assert c.put("/api/v1/integrations/email/contacts", json={"contacts": {"bank": "not-an-address"}}).status_code == 400
    assert c.put("/api/v1/integrations/email/contacts",
                 json={"contacts": {f"p{i}": f"p{i}@example.com" for i in range(101)}}).status_code == 422
    assert c.get("/api/v1/integrations/email/contacts").json()["contacts"] == {"my mum": "mum@example.com"}
    assert c.get("/api/v1/audit?action=integration.email.contacts").json()[0]["details"] == {"count": 1}
    c.post("/api/v1/users", json={"username": "sam", "password": "Sam-Password-77", "role": "member",
                                  "confirm_pin": "4321"})
    c.headers.pop("Authorization")
    tok = c.post("/api/v1/auth/login", json={"username": "sam", "password": "Sam-Password-77"}).json()["token"]
    c.headers["Authorization"] = "Bearer " + tok
    assert c.get("/api/v1/integrations/email/contacts").status_code == 403
    assert c.put("/api/v1/integrations/email/contacts", json={"contacts": {}}).status_code == 403
