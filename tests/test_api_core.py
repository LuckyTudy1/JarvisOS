"""Phase 1 API: setup, login, permissions, terminal, data controls, network guard."""

from __future__ import annotations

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
    r = c.post("/api/v1/users", json={"username": "kid", "password": "Kid-Password-9", "role": "child"})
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
    export = owner_client.get("/api/v1/data/export")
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
