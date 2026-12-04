"""Routines: validation, phrase/event/time triggers, conditions, actions and loop prevention."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, UTC

import pytest

from jarvis.automations.engine import AutomationError, RunContext, validate
from jarvis.devices.simulated import SimulatedDevice
from jarvis.security.auth import Principal


def owner():
    return Principal(user_id=1, username="owner", role="owner", kind="user")


def test_validation():
    with pytest.raises(AutomationError, match="needs a name"):
        validate({"actions": [{"type": "say", "text": "hi"}]})
    with pytest.raises(AutomationError, match="at least one action"):
        validate({"name": "x"})
    with pytest.raises(AutomationError, match="unknown action type 'shell'"):
        validate({"name": "x", "actions": [{"type": "shell", "cmd": "rm -rf /"}]})
    with pytest.raises(AutomationError, match="24-hour"):
        validate({"name": "x", "triggers": [{"type": "time", "at": "7am"}], "actions": [{"type": "say", "text": "a"}]})
    with pytest.raises(AutomationError, match="can't listen"):
        validate({"name": "x", "triggers": [{"type": "event", "topic": "secrets.read"}],
                  "actions": [{"type": "say", "text": "a"}]})
    ok = validate({"name": "Tea", "triggers": [{"type": "phrase", "phrases": ["Tea Time!"]}],
                   "actions": [{"type": "wait", "seconds": 9999}]})
    assert ok["triggers"][0]["phrases"] == ["tea time"] and ok["actions"][0]["seconds"] == 600


async def test_phrase_routine_replaces_builtin_and_runs_actions(runtime):
    eng = runtime.automations
    dev = SimulatedDevice()
    await runtime.devices.attach(dev)
    eng.save({"name": "Movie time", "triggers": [{"type": "phrase", "phrases": ["movie time", "film night"]}],
              "actions": [{"type": "volume", "level": 30}, {"type": "timer", "seconds": 7200, "name": "film"},
                          {"type": "smarthome", "target": "living room lights", "action": "off"},
                          {"type": "say", "text": "Enjoy the film."}]})
    r = await runtime.assistant.handle("film night", device_id="simulator", principal=owner())
    assert r.speech == "Enjoy the film." and r.data["status"] == "ok"
    assert dev.volume == 30 and runtime.scheduler.find("timer", name="film") is not None
    log = eng.runs()[0]["log"]
    assert any("smarthome: turn off the living room lights -> Smart-home control isn't set up" in line for line in log)
    # a user routine named "Good morning" takes over from the built-in briefing
    eng.save({"name": "Good morning", "triggers": [{"type": "phrase", "phrases": ["good morning"]}],
              "actions": [{"type": "say", "text": "Morning, sir."}]})
    r = await runtime.assistant.handle("good morning", principal=owner())
    assert r.speech == "Morning, sir."
    with pytest.raises(AutomationError, match="already runs"):
        eng.save({"name": "Other", "triggers": [{"type": "phrase", "phrases": ["film night"]}],
                  "actions": [{"type": "say", "text": "x"}]})


async def test_event_trigger_and_conditions(runtime):
    eng = runtime.automations
    said = []
    runtime.events.subscribe("voice.say", lambda e: said.append(e.data["text"]))
    dev = SimulatedDevice()
    await runtime.devices.attach(dev)
    eng.save({"name": "After alarm", "triggers": [{"type": "event", "topic": "alarm.stopped",
                                                   "match": {"reason": "dismissed"}}],
              "actions": [{"type": "say", "text": "Rise and shine."}]})
    await runtime.events.publish("alarm.stopped", {"id": 1, "reason": "snoozed"}, "scheduler")
    await runtime.events.publish("alarm.stopped", {"id": 1, "reason": "dismissed"}, "scheduler")
    for _ in range(50):
        await asyncio.sleep(0.02)
        if eng.runs():
            break
    runs = eng.runs()
    assert len(runs) == 1 and runs[0]["trigger"] == "event:alarm.stopped" and runs[0]["status"] == "ok"
    for _ in range(50):
        await asyncio.sleep(0.02)
        if "Rise and shine." in said:
            break
    assert "Rise and shine." in said  # announced on the device
    # a condition that can't be true right now -> skipped, nothing said
    now = datetime.now(runtime.automations.rt.assistant._now().tzinfo)
    a, b = (now + timedelta(hours=2)).strftime("%H:%M"), (now + timedelta(hours=3)).strftime("%H:%M")
    r = eng.save({"name": "Later", "triggers": [{"type": "manual"}],
                  "conditions": [{"type": "time_between", "after": a, "before": b}],
                  "actions": [{"type": "say", "text": "x"}]})
    res = await eng.run_routine(r["id"], RunContext("manual"))
    assert res["status"] == "skipped" and "condition not met" in res["reason"]


async def test_loop_prevention_and_rate_limit(runtime):
    eng = runtime.automations
    a = eng.save({"name": "A", "actions": [{"type": "say", "text": "a"}, {"type": "run_routine", "name": "B"}]})
    eng.save({"name": "B", "actions": [{"type": "say", "text": "b"}, {"type": "run_routine", "name": "A"}]})
    res = await eng.run_routine(a["id"], RunContext("manual"))
    assert res["spoken"] == ["a", "b"]
    assert any("loop prevented" in line for line in res["log"])
    statuses = [(await eng.run_routine(a["id"], RunContext("manual")))["status"] for _ in range(8)]
    assert "skipped" in statuses  # more than 6 runs a minute is refused


async def test_command_action_cannot_reach_claude_unless_allowed(runtime):
    eng = runtime.automations
    r = eng.save({"name": "Ask", "actions": [{"type": "command", "text": "write me a poem about the sea"},
                                             {"type": "command", "text": "what time is it"}]})
    res = await eng.run_routine(r["id"], RunContext("manual"))
    assert any("needs Claude" in line for line in res["log"])
    assert res["spoken"] and res["spoken"][0].startswith("It's")


def test_time_triggers(runtime):
    eng = runtime.automations
    r = eng.save({"name": "Wake", "triggers": [{"type": "time", "at": "07:00", "days": ["mon"]}],
                  "actions": [{"type": "say", "text": "x"}]})
    sunday_night = datetime(2026, 12, 6, 23, 0, tzinfo=UTC)  # Sunday 23:00 London
    assert eng._due_time_triggers(sunday_night) == []  # schedules the next Monday 07:00
    assert eng._next_time[(r["id"], 0)] == datetime(2026, 12, 7, 7, 0, tzinfo=UTC)
    assert eng._due_time_triggers(datetime(2026, 12, 7, 6, 59, tzinfo=UTC)) == []
    assert eng._due_time_triggers(datetime(2026, 12, 7, 7, 0, 5, tzinfo=UTC)) == [(r["id"], "07:00")]
    assert eng._next_time[(r["id"], 0)] == datetime(2026, 12, 14, 7, 0, tzinfo=UTC)


def test_automations_api(owner_client):
    body = {"definition": {"name": "Tea", "triggers": [{"type": "phrase", "phrases": ["tea time"]}],
                           "actions": [{"type": "timer", "seconds": 240, "name": "tea"}]}}
    r = owner_client.post("/api/v1/automations", json=body)
    assert r.status_code == 200
    rid = r.json()["id"]
    assert owner_client.post("/api/v1/automations", json=body).status_code == 400  # duplicate name
    bad = {"definition": {"name": "Bad", "actions": [{"type": "exec", "cmd": "ls"}]}}
    assert owner_client.post("/api/v1/automations", json=bad).status_code == 400
    run = owner_client.post(f"/api/v1/automations/{rid}/run").json()
    assert run["status"] == "ok"
    assert owner_client.get("/api/v1/automations/runs").json()["runs"][0]["routine_id"] == rid
    assert "say" in owner_client.get("/api/v1/automations/schema").json()["actions"]
    assert owner_client.delete(f"/api/v1/automations/{rid}").json()["ok"]


async def test_home_state_condition(runtime, monkeypatch):
    from jarvis.integrations import homeassistant as ha_mod

    states = [{"entity_id": "binary_sensor.front_door", "state": "off", "attributes": {}}]

    async def fake_request(method, url, **kw):
        return states

    monkeypatch.setattr(ha_mod, "request_json", fake_request)
    eng = runtime.automations
    with pytest.raises(AutomationError, match="entity id"):
        validate({"name": "x", "conditions": [{"type": "home_state", "entity_id": "front door"}],
                  "actions": [{"type": "say", "text": "a"}]})
    r = eng.save({"name": "Door", "conditions": [{"type": "home_state", "entity_id": "binary_sensor.front_door",
                                                   "state": "on"}],
                  "actions": [{"type": "say", "text": "The front door is open."}]})
    res = await eng.run_routine(r["id"], RunContext("manual"))
    assert res["status"] == "skipped" and "isn't linked" in res["reason"]  # unknown -> never silently true
    runtime.config_manager.update("integrations.homeassistant.url", "http://ha.local:8123")
    runtime.secrets.set("homeassistant.token", "t")
    res = await eng.run_routine(r["id"], RunContext("manual"))
    assert res["status"] == "skipped" and "is off, not on" in res["reason"]
    states[0] = {**states[0], "state": "on"}
    runtime.integrations.get("homeassistant")._states = None  # drop the 10-second state cache
    res = await eng.run_routine(r["id"], RunContext("manual"))
    assert res["status"] == "ok" and res["spoken"] == ["The front door is open."]


async def test_agenda_action_follows_the_voice_calendar_rule(runtime, monkeypatch):
    """Anyone near a speaker hears a routine, and members can write routines, so a routine
    may read the calendar aloud only when the owner allows calendar summaries by voice."""
    runtime.secrets.set("calendar.ics.home", "https://calendar.example/secret.ics")
    cal = runtime.integrations.get("calendar")

    asked = []

    async def agenda(day):
        asked.append(day)
        return {"speech": "At 10 am, Dentist.", "errors": []}

    monkeypatch.setattr(cal, "agenda", agenda)
    eng = runtime.automations
    r = eng.save({"name": "Morning", "actions": [{"type": "agenda"}]})
    res = await eng.run_routine(r["id"], RunContext("manual"))
    assert res["spoken"] == [] and any("aren't allowed by voice" in line for line in res["log"])
    runtime.config_manager.update("security.voice_personal_data", True)
    res = await eng.run_routine(r["id"], RunContext("manual"))
    assert res["spoken"] == ["At 10 am, Dentist."]
    # the builder offers "Tomorrow" too
    r = eng.save({"name": "Evening", "actions": [{"type": "agenda", "day": "tomorrow"}]})
    await eng.run_routine(r["id"], RunContext("manual"))
    assert asked[1] - asked[0] == timedelta(days=1)


def voice():
    return Principal(user_id=None, username="voice@Kitchen", role="voice", kind="voice")


async def test_routines_can_be_listed_and_turned_on_and_off_by_voice(runtime):
    """Brief §20: routines are configured through the dashboard and by voice. By voice they can be
    listed, run, and turned off and on again; building and editing them is in the Control Centre."""
    eng = runtime.automations
    eng.save({"name": "Movie time", "triggers": [{"type": "phrase", "phrases": ["film night"]}],
              "actions": [{"type": "say", "text": "Enjoy the film."}]})
    eng.save({"name": "Tea", "triggers": [{"type": "manual"}], "actions": [{"type": "say", "text": "Tea."}]})
    say = lambda text: runtime.assistant.handle(text, principal=voice())  # noqa: E731
    assert (await say("what routines do I have")).speech == "You have 2 routines: Movie time and Tea."
    assert (await say("Jarvis, turn off the movie time routine")).speech == "Okay, the Movie time routine is off."
    assert not eng.find("Movie time")["enabled"]
    assert (await say("film night")).speech != "Enjoy the film."  # its phrase no longer runs it
    assert (await say("list my routines")).speech == "You have 2 routines: Movie time (turned off) and Tea."
    assert (await say("disable the movie time routine")).speech == "The Movie time routine is already off."
    assert (await say("turn on the film night routine")).speech == "Okay, the Movie time routine is on."  # by phrase
    assert (await say("film night")).speech == "Enjoy the film."
    assert (await say("turn off the kettle routine")).speech == "I don't have a routine called kettle."
    audit = runtime.db.query("SELECT actor, action, target FROM audit_log WHERE action LIKE 'automation.%'")
    assert {"actor": "voice@Kitchen", "action": "automation.disable", "target": "Movie time"} in audit
    # children and guests can't, when signed in to the Control Centre
    guest = Principal(user_id=9, username="guest", role="guest", kind="user")
    r = await runtime.assistant.handle("turn off the tea routine", principal=guest)
    assert eng.find("Tea")["enabled"] and "not allowed" in r.speech.lower()


async def test_bedtime_routine_from_the_brief(runtime):
    """Brief §20's bedtime example: lights off, stop music, tomorrow's schedule, confirm the next
    alarm, quiet mode. (Lights and calendar aren't linked here, so those steps say so in the log.)"""
    from jarvis.automations.engine import builtin_examples

    eng = runtime.automations
    goodnight = next(e for e in builtin_examples() if e["name"] == "Goodnight")
    eng.save(goodnight)
    tomorrow = datetime.now(UTC) + timedelta(days=1)
    runtime.scheduler.create_alarm(tomorrow.replace(hour=7, minute=0, second=0, microsecond=0))
    r = await runtime.assistant.handle("good night", principal=voice())
    assert r.speech.startswith("Your next alarm is at") and r.speech.endswith("Goodnight.")
    assert runtime.quiet.active()
    log = eng.runs()[0]["log"]
    assert any(line.startswith("quiet_mode: on until 07:00") for line in log)
    assert any("agenda:" in line for line in log)  # skipped: calendar isn't shared by voice
    # while quiet, routines don't make announcements
    eng.save({"name": "Ping", "triggers": [{"type": "manual"}], "actions": [{"type": "notify", "text": "Ping"}]})
    await eng.run_routine(eng.find("Ping")["id"], RunContext(trigger="manual"))
    assert "notify: not announced, because quiet mode is on" in eng.runs()[0]["log"]
    eng.save({"name": "Morning", "triggers": [{"type": "manual"}],
              "actions": [{"type": "quiet_mode", "on": False}, {"type": "next_alarm"}]})
    await eng.run_routine(eng.find("Morning")["id"], RunContext(trigger="manual"))
    assert not runtime.quiet.active()
