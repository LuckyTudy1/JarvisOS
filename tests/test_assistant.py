"""End-to-end assistant behaviour through the API and terminal (text input; no audio)."""

from fakes import Script, ScriptedProvider


def ask(client, text, device_id=None):
    r = client.post("/api/v1/assistant/ask", json={"text": text, "device_id": device_id})
    assert r.status_code == 200, r.text
    return r.json()


def test_timer_conversation(owner_client, runtime):
    assert ask(owner_client, "Jarvis, set a timer for ten minutes.")["speech"] == "Timer set for 10 minutes."
    reply = ask(owner_client, "Jarvis, how long is left on my timer?")
    assert reply["speech"].startswith("About 10 minutes left") and reply["level"] == 1
    ask(owner_client, "set a pasta timer for 8 minutes")
    reply = ask(owner_client, "cancel my timer")
    assert "Which one" in reply["speech"] and reply["expect_follow_up"]
    reply = ask(owner_client, "the pasta one")
    assert reply["speech"] == "Pasta timer cancelled."
    assert len(runtime.scheduler.list("timer")) == 1


def test_alarm_slot_filling_and_reminder(owner_client, runtime):
    reply = ask(owner_client, "set an alarm")
    assert reply["speech"] == "What time should I set the alarm for?"
    reply = ask(owner_client, "half past six")
    assert reply["speech"].startswith("Alarm set for 6:30am")
    reply = ask(owner_client, "Jarvis, remind me to do my homework at six.")
    assert "remind you to do your homework at 6" in reply["speech"]
    assert len(runtime.scheduler.list("reminder")) == 1
    assert "6:30am" in ask(owner_client, "what alarms do I have")["speech"]


def test_repeat_and_time(owner_client):
    first = ask(owner_client, "what time is it")["speech"]
    assert first.startswith("It's ")
    assert ask(owner_client, "repeat that")["speech"] == first
    assert ask(owner_client, "what's the date")["speech"].startswith("Today is ")


def test_without_claude_is_honest(owner_client):
    reply = ask(owner_client, "explain how black holes form")
    assert "Claude isn't available" in reply["speech"] and reply["data"]["ai_unavailable"]
    reply = ask(owner_client, "Jarvis, what model are you using?")
    assert "built-in skills" in reply["speech"]
    reply = ask(owner_client, "Jarvis, use Sonnet for this question.")
    assert "can't use Claude Sonnet" in reply["speech"]


def test_claude_routing_and_model_commands(owner_client, runtime):
    provider = ScriptedProvider([Script("Black holes form when massive stars collapse."), Script("Deep answer."),
                                 Script("Sonnet answer."), Script("Sticky sonnet."), Script("Back to haiku.")])
    runtime.ai.provider = provider
    reply = ask(owner_client, "explain how black holes form")
    assert reply["level"] == 2 and reply["model"] == "claude-haiku-5-5"
    reply = ask(owner_client, "think deeply about this: is P equal to NP?")
    assert reply["level"] == 4 and provider.requests[-1].model == "claude-opus-5-5"
    reply = ask(owner_client, "Jarvis, use Sonnet for this question.")
    assert "what would you like to ask Claude Sonnet" in reply["speech"]
    reply = ask(owner_client, "why is the sky blue")
    assert reply["level"] == 3 and provider.requests[-1].model == "claude-sonnet-5-5"
    ask(owner_client, "use sonnet from now on")
    ask(owner_client, "tell me a fact")
    assert provider.requests[-1].model == "claude-sonnet-5-5"
    assert "Switched back to Claude Haiku 5.5" in ask(owner_client, "switch back to haiku")["speech"]
    ask(owner_client, "another fact")
    assert provider.requests[-1].model == "claude-haiku-5-5"
    # follow-ups carry plain-text history
    assert any(m["content"] == "tell me a fact" for m in provider.requests[-1].messages)
    reply = ask(owner_client, "Jarvis, what model are you using?")
    assert "Claude Haiku 5.5 by default" in reply["speech"]


def test_change_default_model_needs_confirmation(owner_client, runtime):
    runtime.ai.provider = ScriptedProvider()
    reply = ask(owner_client, "change the default model to sonnet")
    assert "Say yes to confirm" in reply["speech"] and "costs more" in reply["speech"]
    assert ask(owner_client, "no")["speech"] == "Okay, I won't."
    assert runtime.config.ai.default_model == "latest:haiku"
    ask(owner_client, "change the default model to sonnet")
    assert "now the default" in ask(owner_client, "yes")["speech"]
    assert runtime.config.ai.default_model == "latest:sonnet"


def test_forget_conversation_and_memories(owner_client, runtime):
    runtime.ai.provider = ScriptedProvider([Script("A"), Script("B")])
    ask(owner_client, "tell me about Leeds")
    assert ask(owner_client, "Jarvis, forget this conversation.")["speech"] == "Okay, I've forgotten this conversation."
    ask(owner_client, "and its population")
    assert len(runtime.ai.provider.requests[-1].messages) == 1  # no earlier history
    assert ask(owner_client, "remember that the spare key is under the plant pot")["speech"].startswith("Okay")
    assert runtime.conversations.memories()[0]["text"] == "the spare key is under the plant pot"
    assert "spare key" in ask(owner_client, "what have you saved")["speech"]
    assert "Say yes" in ask(owner_client, "forget everything you saved")["speech"]
    assert "deleted 1" in ask(owner_client, "yes")["speech"]



def test_conversations_are_temporary(owner_client, runtime, monkeypatch):
    """Acceptance criterion: temporary conversations create no unnecessary permanent history.
    A Claude conversation is kept in memory only, carried into a follow-up, never written to the
    database, and gone after the inactivity timeout."""
    import time as real_time

    import jarvis.conversation as conv_mod

    runtime.ai.provider = ScriptedProvider([Script("Zanzibar is an archipelago."), Script("About two million."),
                                           Script("Hello again.")])
    ask(owner_client, "tell me about Zanzibar")
    ask(owner_client, "and how many people live there")
    follow_up = runtime.ai.provider.requests[-1].messages
    assert len(follow_up) == 3 and "Zanzibar" in follow_up[0]["content"]  # carried in memory

    db = runtime.db
    for table in [r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type = 'table'")]:
        for row in db.query(f'SELECT * FROM "{table}"'):
            assert "zanzibar" not in str(row).lower(), f"conversation text written to {table}"
            assert "two million" not in str(row).lower(), f"reply text written to {table}"

    timeout = runtime.config.conversation.timeout_seconds
    later = real_time.time() + timeout + 1
    monkeypatch.setattr(conv_mod.time, "time", lambda: later)
    assert runtime.conversations.active() == []  # expired, and purged from memory
    ask(owner_client, "what was I asking about")
    assert len(runtime.ai.provider.requests[-1].messages) == 1  # nothing earlier was kept

def test_unlinked_integrations_say_so(owner_client):
    assert "isn't set up yet" in ask(owner_client, "turn off the kitchen lights")["speech"]
    assert "No computer is paired" in ask(owner_client, "open spotify on my computer")["speech"]
    assert "No calendar" in ask(owner_client, "what's on my calendar today")["speech"]


def test_voice_principal_cannot_read_private_data(runtime):
    import asyncio

    from jarvis.devices.simulated import SimulatedDevice

    async def go():
        dev = SimulatedDevice()
        await runtime.devices.attach(dev)
        p = runtime.devices.voice_principal(dev)
        reply = await runtime.assistant.handle("what's on my calendar today", device_id=dev.id, principal=p,
                                               source="voice")
        assert "For privacy" in reply.speech
        reply = await runtime.assistant.handle("what's the date", device_id=dev.id, principal=p, source="voice")
        assert reply.speech.startswith("Today is")
        assert not p.can("config.write") and not p.can("terminal.use")

    asyncio.run(go())


def test_terminal_feature_commands(owner_client, runtime):
    out = owner_client.post("/api/v1/terminal/exec", json={"command": "models list"}).json()
    assert "claude-haiku-5-5" in out["output"] and "yes" in out["output"]
    out = owner_client.post("/api/v1/terminal/exec", json={"command": "models current"}).json()
    assert "Claude Haiku 5.5" in out["output"]
    out = owner_client.post("/api/v1/terminal/exec", json={"command": 'ask "set a timer for 2 minutes"'}).json()
    assert out["ok"] and "Timer set for 2 minutes" in out["output"]
    out = owner_client.post("/api/v1/terminal/exec", json={"command": "voice train"}).json()
    assert "Training examples: 0" in out["output"] and "not retrained" in out["output"]
    out = owner_client.post("/api/v1/terminal/exec", json={"command": "devices list"}).json()
    assert out["ok"]


def test_ai_api(owner_client, runtime):
    st = owner_client.get("/api/v1/ai/status").json()
    assert st["available"] is False and st["default_model"] == "claude-haiku-5-5"
    models = owner_client.get("/api/v1/ai/models").json()
    assert models["default"] == "claude-haiku-5-5" and any(m["family"] == "opus" for m in models["models"])
    r = owner_client.put("/api/v1/ai/credential", json={"api_key": "not-a-real-key-123456789"})
    assert r.status_code == 400
    r = owner_client.put("/api/v1/ai/default", json={"model": "latest:opus"})
    assert r.status_code == 200 and r.json()["default"] == "claude-opus-5-5"
    assert owner_client.put("/api/v1/ai/default", json={"model": "gpt-5"}).status_code == 400


def test_passwords_pins_and_cards_are_not_remembered(owner_client, runtime):
    from jarvis.conversation import looks_like_a_secret

    for secret in ("my netflix password is hunter2", "the wifi password: Blue-Fox-77", "my PIN is 4821",
                   "Mum's bank pin number is 1234", "card 4111 1111 1111 1111 expires 09/29",
                   "the alarm security code = 9911", "our account number is 12345678 and sort code is 12-34-56"):
        assert looks_like_a_secret(secret), secret
    for fine in ("the spare key is under the plant pot", "the drawing pin box is in the kitchen drawer",
                 "bins go out on Tuesday", "Gran's birthday is 14 March 1951", "call the plumber on 0161 496 0000",
                 "I forgot my password last week, remind me to reset it"):
        assert not looks_like_a_secret(fine), fine
    reply = ask(owner_client, "remember that my bank PIN is 4821")["speech"]
    assert "won't remember" in reply and "4821" not in reply
    r = owner_client.post("/api/v1/assistant/memories", json={"text": "the wifi password is Blue-Fox-77"})
    assert r.status_code == 400
    assert runtime.conversations.memories() == []


def test_quiet_mode(owner_client, runtime, monkeypatch):
    from datetime import datetime, timedelta

    r = ask(owner_client, "Jarvis, quiet mode")["speech"]
    assert r.startswith("Quiet mode is on until") and r.endswith("Alarms and timers will still ring.")
    assert runtime.quiet.active()
    assert ask(owner_client, "is quiet mode on")["speech"].startswith("Yes, until")
    st = owner_client.get("/api/v1/assistant/quiet").json()
    until = datetime.fromisoformat(st["until"])
    assert st["on"] and (until.hour, until.minute) == (7, 0) and st["ends_at"] == "07:00"
    # it ends by itself
    monkeypatch.setattr(runtime.quiet, "_now", lambda: until + timedelta(minutes=1))
    assert owner_client.get("/api/v1/assistant/quiet").json()["on"] is False
    monkeypatch.undo()
    assert owner_client.put("/api/v1/assistant/quiet", json={"on": True}).json()["on"] is True
    assert ask(owner_client, "turn off quiet mode")["speech"] == "Quiet mode is off."
    assert ask(owner_client, "turn off quiet mode")["speech"] == "Quiet mode wasn't on."
    # the built-in goodnight (no routine called Goodnight) confirms the alarm and turns it on
    r = ask(owner_client, "goodnight")["speech"]
    assert "You don't have an alarm set." in r and "Quiet mode is on until" in r and runtime.quiet.active()


def test_simple_questions_are_looked_up_when_claude_is_unavailable(owner_client, runtime, monkeypatch):
    """Brief §25: without Claude, JARVIS keeps doing what it can locally. A plain "who was / what
    is" question is answered from a reference look-up, which names its source."""
    asked = []

    async def lookup(query):
        asked.append(query)
        return {"found": True, "speech": "According to Wikipedia, Ada Lovelace was an English mathematician.",
                "source": "Wikipedia", "title": "Ada Lovelace", "url": "https://en.wikipedia.org/wiki/Ada_Lovelace"}

    monkeypatch.setattr(runtime.search, "lookup", lookup)
    r = ask(owner_client, "Jarvis, who was Ada Lovelace?")
    assert r["speech"].startswith("According to Wikipedia") and r["intent"] == "search.query"
    assert asked == ["ada lovelace"]
    assert "Claude isn't available" in ask(owner_client, "explain how black holes form")["speech"]
    for personal in ("what is my name", "who are you", "what was that"):
        ask(owner_client, personal)
    assert asked == ["ada lovelace"]  # never looked up
    runtime.config_manager.update("integrations.search_enabled", False)
    assert "Claude isn't available" in ask(owner_client, "who was Isambard Kingdom Brunel")["speech"]
