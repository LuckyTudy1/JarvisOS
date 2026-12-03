"""Phase 1 core: configuration, storage, secrets, RBAC, events, supervision, tasks."""

from __future__ import annotations

import asyncio
import os
import stat

import pytest

from jarvis.config import ConfigError, ConfigManager, env_overrides
from jarvis.db import Database
from jarvis.db_migrations import MIGRATIONS
from jarvis.events import EventBus, topic_matches
from jarvis.security.passwords import hash_secret, verify_secret
from jarvis.security.ratelimit import RateLimiter
from jarvis.security.rbac import has_permission
from jarvis.security.redact import redact, redact_text
from jarvis.security.secrets_store import SecretStore, SecretStoreError
from jarvis.services import Service, Supervisor
from jarvis.tasks import TaskManager


# ------------------------------------------------------------------ config
def test_config_defaults_are_british(tmp_path):
    cm = ConfigManager(tmp_path / "config.yaml", environ={})
    c = cm.config
    assert c.general.language == "en-GB"
    assert c.general.timezone == "Europe/London"
    assert c.general.currency == "GBP"
    assert c.general.units == "metric"
    assert c.general.assistant_name == "Jarvis"


def test_config_update_persists_only_changes(tmp_path):
    path = tmp_path / "config.yaml"
    cm = ConfigManager(path, environ={})
    cm.update("voice.wake.threshold", 0.7)
    text = path.read_text()
    assert "threshold: 0.7" in text
    assert "timezone" not in text  # defaults are not written
    cm2 = ConfigManager(path, environ={})
    assert cm2.config.voice.wake.threshold == 0.7


def test_config_rejects_invalid_values(tmp_path):
    cm = ConfigManager(tmp_path / "config.yaml", environ={})
    with pytest.raises(ConfigError):
        cm.update("voice.wake.threshold", 5)
    with pytest.raises(ConfigError):
        cm.update("general.timezone", "Mars/Olympus")
    with pytest.raises(ConfigError):
        cm.update("no.such.setting", 1)
    assert cm.config.voice.wake.threshold == 0.5


def test_env_overrides():
    out = env_overrides({"JARVIS__SERVER__PORT": "9000", "JARVIS__SERVER__MDNS": "false", "OTHER": "x"})
    assert out == {"server": {"port": 9000, "mdns": False}}


# ------------------------------------------------------------------ database
def test_migrations_are_idempotent(tmp_path):
    db = Database(tmp_path / "t.db")
    assert db.migrate(MIGRATIONS) == [1]
    assert db.migrate(MIGRATIONS) == []
    assert db.schema_version() == 1


def test_transaction_rolls_back(tmp_path):
    db = Database(tmp_path / "t.db")
    db.migrate(MIGRATIONS)
    with pytest.raises(RuntimeError):
        with db.transaction():
            db.insert("rooms", {"name": "Kitchen"})
            raise RuntimeError("boom")
    assert db.scalar("SELECT COUNT(*) FROM rooms") == 0


# ------------------------------------------------------------------ secrets
def test_secret_store_encrypts_and_restricts_permissions(tmp_path):
    s = SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key", environ={})
    s.set("claude.api_key", "sk-ant-test-123456789")
    assert s.get("claude.api_key") == "sk-ant-test-123456789"
    assert b"sk-ant" not in (tmp_path / "secrets.enc").read_bytes()
    assert stat.S_IMODE(os.stat(tmp_path / "secret.key").st_mode) == 0o600
    s.rotate_key()
    assert SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key", environ={}).get("claude.api_key") \
        == "sk-ant-test-123456789"


def test_secret_store_wrong_key_fails_closed(tmp_path):
    s = SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key", environ={})
    s.set("a", "b")
    (tmp_path / "secret.key").unlink()
    with pytest.raises(SecretStoreError):
        SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key", environ={}).get("a")


# ------------------------------------------------------------------ security helpers
def test_password_hashing():
    h = hash_secret("Correct-Horse-42")
    assert h.startswith("scrypt$")
    assert verify_secret("Correct-Horse-42", h)
    assert not verify_secret("wrong", h)
    assert not verify_secret("x", None)


def test_rbac():
    assert has_permission("owner", "plugins.manage")
    assert not has_permission("child", "email.read")
    assert not has_permission("guest", "ai.use")
    assert has_permission("member", "smarthome.control")
    assert not has_permission("nonsense", "voice.use")


def test_redaction():
    assert "sk-ant" not in redact_text("key is sk-ant-abcdefghijkl1234")
    assert redact({"api_key": "abc", "nested": {"password": "p", "ok": 1}}) == \
        {"api_key": "***", "nested": {"password": "***", "ok": 1}}
    assert "secret123" not in redact_text("url?token=secret123&x=1")


def test_rate_limiter():
    rl = RateLimiter(1.0, burst=2)
    assert rl.allow("a", now=0) and rl.allow("a", now=0)
    assert not rl.allow("a", now=0)
    assert rl.allow("a", now=1.01)


# ------------------------------------------------------------------ events
def test_topic_matching():
    assert topic_matches("*", "x.y")
    assert topic_matches("timer.*", "timer.finished")
    assert not topic_matches("timer.*", "alarm.ringing")


async def test_event_bus_isolates_failing_handlers():
    bus = EventBus()
    seen = []

    def bad(_e):
        raise RuntimeError("handler bug")

    async def good(e):
        seen.append(e.topic)

    bus.subscribe("x.*", bad)
    bus.subscribe("x.*", good)
    await bus.publish("x.y", {"a": 1})
    assert seen == ["x.y"]
    assert bus.history("x.*")[-1]["data"] == {"a": 1}


# ------------------------------------------------------------------ supervision
class Flaky(Service):
    name = "flaky"

    def __init__(self, failures: int):
        self.failures = failures
        self.runs = 0

    async def run(self):
        self.runs += 1
        if self.runs <= self.failures:
            raise RuntimeError("crash")
        await asyncio.sleep(10)


async def test_supervisor_restarts_crashed_service():
    sup = Supervisor(base_backoff=0.01, max_backoff=0.02)
    svc = Flaky(failures=2)
    sup.add(svc)
    await sup.start_all()
    await asyncio.sleep(0.2)
    st = {s["name"]: s for s in await sup.status()}["flaky"]
    assert st["state"] == "running"
    assert st["restarts"] == 2
    await sup.stop_all()


async def test_supervisor_gives_up_after_retry_limit():
    events = []
    sup = Supervisor(max_crashes=3, base_backoff=0.01, max_backoff=0.01, on_event=lambda t, d: events.append(t))
    sup.add(Flaky(failures=100))
    await sup.start_all()
    await asyncio.sleep(0.3)
    st = (await sup.status())[0]
    assert st["state"] == "failed"
    assert "service.failed" in events
    await sup.stop_all()


# ------------------------------------------------------------------ tasks
async def test_task_progress_and_completion(tmp_path):
    db = Database(tmp_path / "t.db")
    db.migrate(MIGRATIONS)
    tm = TaskManager(db)

    async def body(ctx):
        await ctx.progress(0.5, "halfway")
        return {"answer": 42}

    tid = tm.submit("test", "demo", body)
    await asyncio.sleep(0.05)
    t = tm.get(tid)
    assert t["status"] == "completed" and t["progress"] == 1.0 and t["result"] == {"answer": 42}


async def test_task_cancel_and_interrupted_on_restart(tmp_path):
    db = Database(tmp_path / "t.db")
    db.migrate(MIGRATIONS)
    tm = TaskManager(db)

    async def slow(ctx):
        await asyncio.sleep(30)

    tid = tm.submit("test", "slow", slow)
    tid2 = tm.submit("test", "slow2", slow)
    await asyncio.sleep(0.02)
    assert await tm.cancel(tid)
    assert tm.get(tid)["status"] == "cancelled"
    # Simulate a crash: a new manager must not claim the running task completed.
    TaskManager(db)
    assert tm.get(tid2)["status"] == "interrupted"
    await tm.cancel_all()


def test_db_helpers_refuse_unsafe_identifiers(tmp_path):
    import pytest

    from jarvis.db import Database

    db = Database(tmp_path / "t.db")
    with pytest.raises(ValueError):
        db.insert("users; DROP TABLE users", {"username": "x"})
    with pytest.raises(ValueError):
        db.update("users", "id", 1, {"role = 'owner' --": "x"})
    db.close()
