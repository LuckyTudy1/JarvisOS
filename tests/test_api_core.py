"""Phase 1 API: setup, login, permissions, terminal, data controls, network guard."""

from __future__ import annotations

import pytest

from conftest import OWNER_PASSWORD


def test_health_is_public(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200 and r.json()["ok"]


def test_setup_requires_code_and_happens_once(client, runtime):
    status = client.get("/api/v1/setup/status").json()
    assert status["setup_required"] is True
    assert status["setup_code"] == runtime.auth.setup_code  # TestClient counts as local
    bad = client.post("/api/v1/setup", json={"setup_code": "WRONG", "username": "o", "password": OWNER_PASSWORD})
    assert bad.status_code == 400
    ok = client.post("/api/v1/setup", json={"setup_code": runtime.auth.setup_code, "username": "owner",
                                            "password": OWNER_PASSWORD})
    assert ok.status_code == 200
    again = client.post("/api/v1/setup", json={"setup_code": "x", "username": "o2", "password": OWNER_PASSWORD})
    assert again.status_code == 400


def test_weak_password_rejected(client, runtime):
    r = client.post("/api/v1/setup", json={"setup_code": runtime.auth.setup_code, "username": "o",
                                           "password": "short"})
    assert r.status_code == 400


def test_endpoints_require_auth(client):
    for path in ("/api/v1/status", "/api/v1/config", "/api/v1/logs", "/api/v1/users"):
        assert client.get(path).status_code == 401


def test_login_and_permissions(owner_client):
    c = owner_client
    r = c.post("/api/v1/users", json={"username": "kid", "password": "Kid-Password-9", "role": "child",
                                       "confirm_pin": "4321"})
    assert r.status_code == 200
    c.headers.pop("Authorization")
    login = c.post("/api/v1/auth/login", json={"username": "kid", "password": "Kid-Password-9"})
    assert login.status_code == 200
    c.headers["Authorization"] = "Bearer " + login.json()["token"]
    assert c.get("/api/v1/status").status_code == 200  # system.read
    assert c.get("/api/v1/config").status_code == 403  # no config.read
    assert c.get("/api/v1/users").status_code == 403
    out = c.post("/api/v1/terminal/exec", json={"command": "config show"})
    assert out.status_code == 403  # child lacks terminal.use


def test_login_lockout(owner_client):
    c = owner_client
    c.headers.pop("Authorization")
    codes = [c.post("/api/v1/auth/login", json={"username": "owner", "password": "nope"}).json()["detail"]
             for _ in range(6)]
    assert "too many attempts" in codes[-1]


def test_config_patch_and_audit(owner_client):
    r = owner_client.patch("/api/v1/config", json={"path": "voice.wake.threshold", "value": 0.65})
    assert r.status_code == 200
    assert owner_client.get("/api/v1/config").json()["voice"]["wake"]["threshold"] == 0.65
    bad = owner_client.patch("/api/v1/config", json={"path": "voice.wake.threshold", "value": "loud"})
    assert bad.status_code == 400
    audit = owner_client.get("/api/v1/audit").json()
    assert any(a["action"] == "config.update" for a in audit)


def test_sensitive_config_needs_reauth(owner_client, tmp_path):
    body = {"path": "security.voice_personal_data", "value": True}
    r = owner_client.patch("/api/v1/config", json=body)
    assert r.status_code == 401
    assert owner_client.get("/api/v1/config").json()["security"]["voice_personal_data"] is False
    assert owner_client.patch("/api/v1/config", json={**body, "pin": "0000"}).status_code == 401
    assert owner_client.patch("/api/v1/config", json={**body, "pin": "4321"}).status_code == 200
    assert owner_client.get("/api/v1/config").json()["security"]["voice_personal_data"] is True
    # turning off device approval would let any device on the network talk to JARVIS
    assert owner_client.patch("/api/v1/config", json={"path": "devices.require_approval", "value": False}).status_code == 401
    assert owner_client.get("/api/v1/config").json()["devices"]["require_approval"] is True
    # nor can a whole section be replaced to get round it
    whole = owner_client.get("/api/v1/config").json()["security"] | {"voice_personal_data": False}
    assert owner_client.patch("/api/v1/config", json={"path": "security", "value": whole}).status_code == 401
    assert owner_client.patch("/api/v1/config", json={"path": "updates", "value": {"source": "x"}}).status_code == 401
    assert owner_client.get("/api/v1/config").json()["security"]["voice_personal_data"] is True
    # ordinary settings don't need it
    assert owner_client.patch("/api/v1/config", json={"path": "updates.auto_check", "value": False}).status_code == 200
    audit = owner_client.get("/api/v1/audit?action=reauth").json()
    assert audit and audit[0]["result"] == "denied"


def test_terminal_refuses_security_settings(owner_client):
    r = owner_client.post("/api/v1/terminal/exec", json={"command": "config set security.voice_personal_data true"})
    assert r.status_code == 200 and r.json()["ok"] is False and "password or PIN" in r.json()["output"]
    r = owner_client.post("/api/v1/terminal/exec", json={"command": "config set devices.require_approval false"})
    assert r.json()["ok"] is False
    assert owner_client.get("/api/v1/config").json()["devices"]["require_approval"] is True
    # the smart-home allow-list is a permission: only "Choose devices" (with the PIN) changes it
    for cmd in ('config set integrations.homeassistant.allowed_entities "[switch.*]"',
                'config set integrations.homeassistant.blocked_domains "[]"'):
        assert owner_client.post("/api/v1/terminal/exec", json={"command": cmd}).json()["ok"] is False, cmd
    assert owner_client.patch("/api/v1/config", json={"path": "integrations.homeassistant.allowed_entities",
                                                      "value": ["switch.*"]}).status_code == 401
    ha = owner_client.get("/api/v1/config").json()["integrations"]["homeassistant"]
    assert ha["allowed_entities"] == [] and "lock" in ha["blocked_domains"]
    ok = owner_client.post("/api/v1/terminal/exec", json={"command": "config set voice.wake.threshold 0.6"}).json()
    assert ok["ok"] is True
    colour = owner_client.post("/api/v1/terminal/exec", json={"command": 'config set leds.colours.listening "#00ff88"'})
    assert colour.json()["ok"] is True
    assert owner_client.get("/api/v1/config").json()["leds"]["colours"]["listening"] == "#00ff88"


def test_events_websocket_refuses_other_sites(owner_client):
    from starlette.websockets import WebSocketDisconnect

    with owner_client.websocket_connect("/api/v1/events", headers={"origin": "http://testserver"}):
        pass  # the Control Centre's own page
    with pytest.raises(WebSocketDisconnect) as exc:
        with owner_client.websocket_connect("/api/v1/events", headers={"origin": "https://evil.example"}):
            pass
    assert exc.value.code == 1008


def test_sensitive_setting_paths():
    from jarvis.config import is_sensitive_setting

    for path in ("security", "security.voice_personal_data", "server.port", "devices", "updates", "updates.source", "",
                 "integrations", "integrations.homeassistant", "integrations.homeassistant.allowed_entities",
                 "integrations.homeassistant.blocked_domains"):
        assert is_sensitive_setting(path), path
    for path in ("updates.auto_check", "voice.wake.threshold", "general", "ai.default_model", "devicesx",
                 "integrations.search_enabled", "integrations.homeassistant.aliases", "integrations.email.contacts"):
        assert not is_sensitive_setting(path), path


def test_retired_settings_are_ignored(tmp_path):
    from jarvis.config import ConfigManager

    path = tmp_path / "config.yaml"
    path.write_text("security:\n  require_approval_for_sensitive: false\nupdates:\n  auto_install: true\n"
                    "ai:\n  monthly_spend_limit_usd: 5\n  local:\n    check_wikipedia: false\n")  # local: ADR-0009
    cfg = ConfigManager(path).config
    assert not hasattr(cfg.security, "require_approval_for_sensitive")
    assert not hasattr(cfg.ai, "local") and cfg.ai.monthly_spend_limit_usd == 5  # the rest of "ai" still applies


def test_terminal_core_commands(owner_client):
    def run(cmd, fmt="text"):
        r = owner_client.post("/api/v1/terminal/exec", json={"command": cmd, "format": fmt})
        assert r.status_code == 200, r.text
        return r.json()

    assert "JARVIS OS v0.1.0" in run("jarvis version")["output"]
    assert "help" in run("help")["output"]
    assert run("status")["ok"]
    assert run("services list")["ok"]
    js = run("version", "json")
    assert '"version": "0.1.0"' in js["output"]
    unknown = run("jarvis frobnicate")
    assert not unknown["ok"] and "Unknown command" in unknown["output"]
    assert run("config set voice.wake.threshold 0.55")["ok"]
    assert run("config show voice.wake.threshold")["output"].strip() == "0.55"
    # No shell: metacharacters are just arguments to a whitelisted command.
    out = run("logs ; rm -rf /")
    assert out["ok"]
    comp = owner_client.get("/api/v1/terminal/complete", params={"prefix": "serv"}).json()
    assert "services list" in comp


def test_secrets_api_never_returns_values(owner_client):
    owner_client.put("/api/v1/secrets", json={"name": "test.token", "value": "super-secret-value"})
    names = owner_client.get("/api/v1/secrets").json()
    assert names == {"names": ["test.token"]}
    assert owner_client.post("/api/v1/data/export", json={}).status_code == 401  # private: re-enter PIN
    export = owner_client.post("/api/v1/data/export", json={"pin": "4321"})
    assert export.status_code == 200
    assert "super-secret-value" not in export.text


def test_data_delete_needs_password(owner_client, runtime):
    runtime.db.insert("memories", {"ts": "2026-01-01T00:00:00+00:00", "text": "I like tea"})
    r = owner_client.post("/api/v1/data/delete", json={"categories": ["memories"], "password": "wrong"})
    assert r.status_code == 401
    r = owner_client.post("/api/v1/data/delete", json={"categories": ["memories"], "password": OWNER_PASSWORD})
    assert r.status_code == 200
    assert runtime.db.scalar("SELECT COUNT(*) FROM memories") == 0


async def test_approvals_need_password(owner_client, runtime):
    ran = []
    a = runtime.approvals.request("email.send", "Send email to Bob", "voice", lambda: ran.append(1) or "sent")
    r = owner_client.post(f"/api/v1/approvals/{a.id}/approve", json={"password": "wrong"})
    assert r.status_code == 401 and not ran
    r = owner_client.post(f"/api/v1/approvals/{a.id}/approve", json={"pin": "4321"})
    assert r.status_code == 200 and r.json()["status"] == "approved" and ran == [1]


def test_public_clients_are_refused(runtime):
    from fastapi.testclient import TestClient

    from jarvis.app import create_app

    app = create_app(runtime)
    with TestClient(app, client=("8.8.8.8", 5000)) as c:
        r = c.get("/api/v1/health")
        assert r.status_code == 403
    with TestClient(app, client=("192.168.1.50", 5000)) as c:
        assert c.get("/api/v1/health").status_code == 200


def test_security_headers(client):
    r = client.get("/api/v1/health")
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]


def test_user_changes_need_reauth(owner_client):
    c = owner_client
    new = {"username": "sam", "password": "Sam-Password-77", "role": "member"}
    assert c.post("/api/v1/users", json=new).status_code == 401
    sam = c.post("/api/v1/users", json={**new, "confirm_pin": "4321"}).json()
    # promoting or disabling someone is a permission change
    assert c.patch(f"/api/v1/users/{sam['id']}", json={"role": "admin"}).status_code == 401
    r = c.patch(f"/api/v1/users/{sam['id']}", json={"role": "admin", "confirm_password": "Correct-Horse-42"})
    assert r.status_code == 200 and r.json()["role"] == "admin"
    audit = c.get("/api/v1/audit?action=users.update").json()[0]
    assert "confirm_password" not in audit["details"]
    # an admin can't touch an owner's account
    c.headers.pop("Authorization")
    tok = c.post("/api/v1/auth/login", json={"username": "sam", "password": "Sam-Password-77"}).json()["token"]
    c.headers["Authorization"] = "Bearer " + tok
    owner_id = next(u["id"] for u in c.get("/api/v1/users").json() if u["role"] == "owner")
    r = c.patch(f"/api/v1/users/{owner_id}", json={"disabled": True, "confirm_password": "Sam-Password-77"})
    assert r.status_code == 403
    # own password change needs the current one
    assert c.patch(f"/api/v1/users/{sam['id']}", json={"password": "Brand-New-Pass-88"}).status_code == 401
    r = c.patch(f"/api/v1/users/{sam['id']}", json={"password": "Brand-New-Pass-88",
                                                    "confirm_password": "Sam-Password-77"})
    assert r.status_code == 200
    assert c.get("/api/v1/status").status_code == 401  # a password change signs out every session
    tok = c.post("/api/v1/auth/login", json={"username": "sam", "password": "Brand-New-Pass-88"}).json()["token"]
    c.headers["Authorization"] = "Bearer " + tok
    assert c.patch(f"/api/v1/users/{sam['id']}", json={"display_name": "Sam"}).status_code == 200
    assert c.request("DELETE", f"/api/v1/users/{sam['id']}", json={}).status_code == 400  # not yourself


def test_approving_a_device_needs_reauth(owner_client, runtime):
    from jarvis.devices.simulated import SimulatedDevice

    runtime.devices.record(SimulatedDevice("kitchen-pi"), approved=False)
    assert owner_client.patch("/api/v1/devices/kitchen-pi", json={"approved": True}).status_code == 401
    assert owner_client.patch("/api/v1/devices/kitchen-pi", json={"approved": True, "pin": "0000"}).status_code == 401
    assert not runtime.db.query_one("SELECT approved FROM devices WHERE id = 'kitchen-pi'")["approved"]
    r = owner_client.patch("/api/v1/devices/kitchen-pi", json={"approved": True, "pin": "4321"})
    assert r.status_code == 200
    assert runtime.db.query_one("SELECT approved FROM devices WHERE id = 'kitchen-pi'")["approved"]
    # renaming and revoking don't need it
    assert owner_client.patch("/api/v1/devices/kitchen-pi", json={"name": "Kitchen"}).status_code == 200
    assert owner_client.patch("/api/v1/devices/kitchen-pi", json={"approved": False}).status_code == 200
    audit = owner_client.get("/api/v1/audit?action=device.update").json()
    assert all("pin" not in (a.get("details") or {}) for a in audit)


def test_speech_text_is_only_for_owners_and_admins(owner_client, runtime):
    c = owner_client
    runtime.events.publish_nowait("voice.transcript", {"device_id": "kitchen", "text": "read my email"}, "voice")
    runtime.events.publish_nowait("voice.say", {"device_id": "kitchen", "text": "You have 2 emails from Dr Patel"}, "voice")
    owner_view = c.get("/api/v1/events/history?pattern=voice.*").json()
    assert {e["data"]["text"] for e in owner_view} == {"read my email", "You have 2 emails from Dr Patel"}
    c.post("/api/v1/users", json={"username": "teen", "password": "Teen-Password-9", "role": "member",
                                  "confirm_pin": "4321"})
    login = c.post("/api/v1/auth/login", json={"username": "teen", "password": "Teen-Password-9"})
    c.headers["Authorization"] = f"Bearer {login.json()['token']}"
    member_view = c.get("/api/v1/events/history?pattern=voice.*").json()
    assert member_view and all(e["data"]["text"] == "(hidden)" for e in member_view)
    assert all(e["data"]["device_id"] == "kitchen" for e in member_view)  # that something happened stays visible


def test_linked_calendar_and_email_are_only_for_people_the_owner_allows(owner_client, runtime):
    c = owner_client
    owner_token = c.headers["Authorization"]
    runtime.db.insert("training_examples", {"ts": "2026-01-01T00:00:00+00:00", "recognised": "read my email",
                                            "confirmed": 1, "outcome": "yes", "source": "voice", "is_test": 0})
    c.post("/api/v1/users", json={"username": "teen", "password": "Teen-Password-9", "role": "member",
                                  "confirm_pin": "4321"})
    teen = c.post("/api/v1/auth/login", json={"username": "teen", "password": "Teen-Password-9"}).json()["token"]
    as_teen = {"Authorization": f"Bearer {teen}"}

    def teen_perms():
        return set(c.get("/api/v1/auth/me", headers=as_teen).json()["permissions"])

    assert not {"calendar.read", "email.read", "data.export"} & teen_perms()
    assert "memories.manage" in teen_perms()  # household memories, which Claude also gets as context
    assert c.get("/api/v1/integrations/calendar/agenda", headers=as_teen).status_code == 403
    # the whole-household export (which includes recognised speech) is not theirs to take
    assert c.post("/api/v1/data/export", json={"password": "Teen-Password-9"}, headers=as_teen).status_code == 403
    assert c.get("/api/v1/assistant/memories", headers=as_teen).status_code == 200

    # The owner allows them. It's a security setting, so it needs the owner's PIN.
    grant = {"path": "security.personal_data_users", "value": ["teen"]}
    assert c.patch("/api/v1/config", json=grant, headers={"Authorization": owner_token}).status_code == 401
    assert c.patch("/api/v1/config", json=grant, headers=as_teen).status_code in (401, 403)  # not by themselves
    assert c.patch("/api/v1/config", json={**grant, "pin": "4321"},
                   headers={"Authorization": owner_token}).status_code == 200
    assert {"calendar.read", "email.read"} <= teen_perms()  # applies at once, no new sign-in
    assert "data.export" not in teen_perms()

    # Removing the person withdraws it, so a later account with the same name doesn't inherit it.
    teen_id = next(u["id"] for u in c.get("/api/v1/users").json() if u["username"] == "teen")
    assert c.request("DELETE", f"/api/v1/users/{teen_id}", json={"confirm_pin": "4321"}).status_code == 200
    assert runtime.config.security.personal_data_users == []
