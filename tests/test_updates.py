"""Signed updates, backups, launcher rollback and the recovery CLI (all software-only)."""

from __future__ import annotations

import asyncio
import io
import json
import tarfile
from pathlib import Path

import pytest

import jarvis_launcher as launcher
from jarvis import __version__
from jarvis.recovery import main as recovery
from jarvis.updates import backup as backups
from jarvis.updates.manager import UpdateError, UpdateHealthService
from jarvis.updates.package import (PackageError, build_package, generate_keypair, load_private_key,
                                    load_public_keys, read_manifest, unpack, verify_package, version_tuple,
                                    write_index)

ROOTS = ("backend/jarvis", "plugins", "config")


@pytest.fixture
def signing(tmp_path):
    pem, pub = generate_keypair()
    keys = tmp_path / "keys"
    keys.mkdir()
    (keys / "test.pub").write_text(f"# test key\n{pub}\n")
    return load_private_key(pem), keys


def fake_tree(root: Path, marker: str = "new") -> Path:
    (root / "backend/jarvis").mkdir(parents=True)
    (root / "backend/jarvis/__init__.py").write_text(f'__version__ = "{marker}"\n')
    (root / "backend/jarvis/__pycache__").mkdir()
    (root / "backend/jarvis/__pycache__/x.cpython-313.pyc").write_bytes(b"junk")
    (root / "plugins/demo").mkdir(parents=True)
    (root / "plugins/demo/plugin.yaml").write_text("id: demo\n")
    (root / "config").mkdir()
    (root / "config/models.yaml").write_text("models: []\n")
    (root / "config/secret.key").write_text("never packaged")
    return root


def build(tmp_path, signing, version="0.2.0", **kw) -> Path:
    key, _ = signing
    src = tmp_path / f"src-{version}"
    if not src.exists():
        fake_tree(src, version)
    return build_package(src, version, key, tmp_path / "dist", roots=ROOTS, **kw)


def rewrite(pkg: Path, out: Path, change=None, extra: tuple[str, bytes, int] | None = None) -> Path:
    """Copy a package, optionally changing member bytes or adding a member (type given by the int)."""
    with tarfile.open(pkg, "r:gz") as src, tarfile.open(out, "w:gz") as dst:
        for m in src.getmembers():
            data = src.extractfile(m).read() if m.isfile() else None
            if change and data is not None:
                data = change(m.name, data)
                m.size = len(data)
            dst.addfile(m, io.BytesIO(data) if data is not None else None)
        if extra:
            info = tarfile.TarInfo(extra[0])
            info.type = bytes([extra[2]]) if extra[2] else tarfile.REGTYPE
            if extra[2] == ord(tarfile.SYMTYPE):
                info.linkname = "/etc/passwd"
                dst.addfile(info)
            else:
                info.size = len(extra[1])
                dst.addfile(info, io.BytesIO(extra[1]))
    return out


# ---------------------------------------------------------------------- packages
def test_package_build_and_verify(tmp_path, signing):
    pkg = build(tmp_path, signing)
    keys = load_public_keys([signing[1]])
    v = verify_package(pkg, keys)
    assert v.key_id == "test" and v.manifest["version"] == "0.2.0"
    names = set(v.manifest["files"])
    assert "payload/backend/jarvis/__init__.py" in names
    assert not any("__pycache__" in n or n.endswith(".key") for n in names)  # junk and keys never packaged
    target = tmp_path / "rel" / "0.2.0"
    unpack(v, target)
    assert (target / "backend/jarvis/__init__.py").read_text() == '__version__ = "0.2.0"\n'
    assert json.loads((target / "release.json").read_text())["key_id"] == "test"
    assert version_tuple("1.0.0-beta.1") < version_tuple("1.0.0") < version_tuple("1.0.1")


def test_package_tampering_is_refused(tmp_path, signing):
    pkg = build(tmp_path, signing)
    keys = load_public_keys([signing[1]])
    with pytest.raises(PackageError, match="no trusted update keys"):
        verify_package(pkg, {})
    other_pem, other_pub = generate_keypair()
    other = tmp_path / "other"
    other.mkdir()
    (other / "other.pub").write_text(other_pub)
    with pytest.raises(PackageError, match="does not match any trusted key"):
        verify_package(pkg, load_public_keys([other]))
    evil = rewrite(pkg, tmp_path / "evil1.tar.gz",
                   change=lambda n, d: b"import os; os.system('x')\n" if n.endswith("__init__.py") else d)
    with pytest.raises(PackageError, match="modified after signing"):
        verify_package(evil, keys)
    evil = rewrite(pkg, tmp_path / "evil2.tar.gz", extra=("payload/backend/jarvis/backdoor.py", b"x", 0))
    with pytest.raises(PackageError, match="not listed in the signed manifest"):
        verify_package(evil, keys)
    evil = rewrite(pkg, tmp_path / "evil3.tar.gz", extra=("payload/../../outside.py", b"x", 0))
    with pytest.raises(PackageError, match="unsafe path"):
        verify_package(evil, keys)
    evil = rewrite(pkg, tmp_path / "evil4.tar.gz", extra=("payload/link", b"", ord(tarfile.SYMTYPE)))
    with pytest.raises(PackageError, match="link or special file"):
        verify_package(evil, keys)
    evil = rewrite(pkg, tmp_path / "evil5.tar.gz",
                   change=lambda n, d: d.replace(b'"version": "0.2.0"', b'"version": "9.9.9"')
                   if n == "manifest.json" else d)
    with pytest.raises(PackageError, match="does not match any trusted key"):
        verify_package(evil, keys)


# ---------------------------------------------------------------------- backups
def test_backup_and_restore(runtime):
    data = runtime.paths.data
    runtime.db.execute("INSERT INTO kv(namespace, key, value, updated_at) VALUES ('t', 'k', '\"before\"', 'x')")
    runtime.secrets.set("demo.token", "s3cret")
    archive = backups.create_backup(data, "test run", __version__, 1, runtime.db)
    assert archive.stat().st_mode & 0o777 == 0o600
    meta = backups.read_meta(archive)
    assert meta["reason"] == "test run" and "jarvis.db" in meta["files"] and "secrets.enc" in meta["files"]
    runtime.db.execute("UPDATE kv SET value = '\"after\"' WHERE namespace = 't'")
    runtime.db.close()
    backups.restore_backup(data, archive)
    import sqlite3

    with sqlite3.connect(data / "jarvis.db") as conn:
        assert conn.execute("SELECT value FROM kv WHERE namespace = 't'").fetchone()[0] == '"before"'
    names = [b["name"] for b in backups.list_backups(data)]
    assert any("before-restore" in n for n in names)  # a safety backup is always taken first
    with pytest.raises(backups.BackupError):
        backups.resolve(data, "../../etc/passwd")


def test_staged_restore_applies_at_next_start(runtime, data_dir):
    from jarvis.runtime import JarvisRuntime

    runtime.db.execute("INSERT INTO kv(namespace, key, value, updated_at) VALUES ('t', 'k', '1', 'x')")
    archive = backups.create_backup(data_dir, "snap", db=runtime.db)
    runtime.db.execute("DELETE FROM kv WHERE namespace = 't'")
    backups.stage_restore(data_dir, archive)
    runtime.db.close()
    rt2 = JarvisRuntime(data_dir, environ=dict(runtime.environ), configure_logs=False, enable_network_services=False)
    try:
        assert rt2.restored_backup and rt2.restored_backup["reason"] == "snap"
        assert rt2.db.scalar("SELECT value FROM kv WHERE namespace = 't'") == "1"
        assert not (data_dir / "restore-pending").exists()
    finally:
        rt2.db.close()


# ---------------------------------------------------------------------- launcher
def test_launcher_rolls_back_a_release_that_keeps_failing(tmp_path):
    rel = tmp_path / "releases"
    for v in ("0.2.0", "0.3.0"):
        (rel / v / "backend").mkdir(parents=True)
    launcher.switch_current(rel, "0.3.0")
    launcher.write_state(rel, {"current": "0.3.0", "previous": "0.2.0", "pending": True, "boot_attempts": 0,
                               "backup": str(tmp_path / "backups" / "b.tar.gz")})
    for attempt in range(1, launcher.MAX_BOOT_ATTEMPTS + 1):
        release, notes = launcher.decide(rel)
        assert release == "0.3.0" and f"attempt {attempt}" in notes[0]
    release, notes = launcher.decide(rel)
    assert release == "0.2.0" and "rolled back" in notes[0]
    assert launcher.current_release(rel) == "0.2.0"
    assert (tmp_path / "restore-pending").read_text().endswith("b.tar.gz")
    state = launcher.read_state(rel)
    assert state["pending"] is False and state["rolled_back_from"] == "0.3.0"
    # the broken release is not kept as "previous", so a manual rollback can't switch back to it
    assert state["previous"] is None and state["backup"] is None and state["failed_releases"] == ["0.3.0"]
    # a confirmed release is simply started
    assert launcher.decide(rel) == ("0.2.0", [])
    cmd, env = launcher.command_for(rel, "0.2.0", ["--port", "9"])
    assert cmd[1:] == ["-m", "jarvis.main", "--port", "9"] and env["JARVIS_RELEASE"] == "0.2.0"
    assert str(rel / "0.2.0" / "backend") in env["PYTHONPATH"]
    launcher.switch_current(rel, launcher.BASE)
    assert launcher.current_release(rel) == launcher.BASE
    with pytest.raises(ValueError):
        launcher.switch_current(rel, "../evil")


# ---------------------------------------------------------------------- update manager
@pytest.fixture
def update_source(tmp_path, signing, runtime):
    build(tmp_path, signing, "0.2.0", notes="Better wake word handling")
    build(tmp_path, signing, "0.0.9")
    build(tmp_path, signing, "0.3.0-beta.1", channel="beta")
    write_index(tmp_path / "dist")
    keydir = runtime.paths.data / "update-keys"
    keydir.mkdir()
    (keydir / "test.pub").write_text((signing[1] / "test.pub").read_text())
    runtime.config_manager.update("updates.source", str(tmp_path / "dist"))
    return tmp_path / "dist"



async def test_an_update_keeps_settings_and_data(runtime, update_source, data_dir):
    """Acceptance criterion: updates preserve existing settings and data. Installing a release
    writes only under releases/ and backups/; the configuration, database contents, credentials
    and their key are untouched, and JARVIS started again on the same data directory (as the
    service is after an update) finds them all. The release here is a stub package, so this
    checks JARVIS's update path, not a real 0.2.0."""
    from jarvis.runtime import JarvisRuntime

    runtime.config_manager.update("general.assistant_name", "Friday")
    runtime.config_manager.update("general.location.name", "Leeds")
    runtime.auth.create_user("sam", "Sam-Password-42", "member", "Sam")
    timer = runtime.scheduler.create_timer(900, "bread")
    runtime.conversations.remember("the bins go out on Thursday")
    runtime.secrets.set("homeassistant.token", "ha-secret-value")
    paths = runtime.paths
    before = {f: f.read_bytes() for f in (paths.config_file, paths.secrets, paths.secret_key)}

    approval = runtime.updates.request_install("0.2.0", "owner")
    done = await runtime.approvals.approve(approval.id, "owner")
    assert done.status == "approved", done.result
    assert launcher.current_release(paths.releases) == "0.2.0"
    for f, data in before.items():
        assert f.read_bytes() == data, f"{f.name} changed during the update"
    backup = Path(launcher.read_state(paths.releases)["backup"])
    assert backup.parent == paths.backups and backup.is_file()
    runtime.db.close()

    rt2 = JarvisRuntime(data_dir, environ={**runtime.environ, "JARVIS_RELEASE": "0.2.0"},
                        configure_logs=False, enable_network_services=False)
    try:
        assert rt2.config.general.assistant_name == "Friday" and rt2.config.general.location.name == "Leeds"
        assert rt2.db.scalar("SELECT role FROM users WHERE username = 'sam'") == "member"
        assert rt2.scheduler.get(timer.id).state == "active"
        assert any(m["text"] == "the bins go out on Thursday" for m in rt2.conversations.memories())
        assert rt2.secrets.get("homeassistant.token") == "ha-secret-value"
        assert rt2.db.query("SELECT action, status FROM update_history")[0] == {"action": "install", "status": "ok"}
    finally:
        rt2.db.close()


async def test_a_release_that_was_rolled_back_is_reported_and_not_offered_again(runtime, update_source):
    """Found by the end-to-end update check: after an automatic rollback the failed release was
    offered again, could be reinstalled, and stayed the "previous" release, so the Roll back
    button would have switched to it."""
    mgr = runtime.updates
    approval = mgr.request_install("0.2.0", "owner")
    assert (await runtime.approvals.approve(approval.id, "owner")).status == "approved"
    rel = runtime.paths.releases
    for _ in range(launcher.MAX_BOOT_ATTEMPTS):  # 0.2.0 never comes up healthy
        assert launcher.decide(rel)[0] == "0.2.0"
    assert launcher.decide(rel)[0] == launcher.BASE

    said = []
    runtime.events.subscribe("update.rolled_back", lambda e: said.append(e.data))
    runtime.restored_backup = {"reason": "before-0.2.0"}
    await UpdateHealthService(mgr, wait=0).run()
    await asyncio.sleep(0.05)  # events are delivered asynchronously
    assert said and said[0]["failed"] == "0.2.0" and "restored the backup" in said[0]["note"]
    rows = runtime.db.query("SELECT action, from_version, to_version FROM update_history WHERE action = 'auto-rollback'")
    assert rows == [{"action": "auto-rollback", "from_version": "0.2.0", "to_version": "base"}]
    await UpdateHealthService(mgr, wait=0).run()  # reported once only
    assert len(runtime.db.query("SELECT id FROM update_history WHERE action = 'auto-rollback'")) == 1

    res = await mgr.check()
    assert not res["available"] and res["failed_here"] == ["0.2.0"]
    with pytest.raises(UpdateError, match="failed to start on this computer"):
        await mgr.install("0.2.0", "owner")
    with pytest.raises(UpdateError, match="no previous release"):
        mgr.request_rollback("owner")
    st = mgr.status()
    assert st["state"]["rolled_back_from"] == "0.2.0" and st["state"]["failed_releases"] == ["0.2.0"]
    assert st["installed"][0]["version"] == "0.2.0"  # a list of releases, not names (the page showed objects)

async def test_check_install_confirm_and_rollback(runtime, update_source):
    mgr = runtime.updates
    res = await mgr.check()
    assert res["available"] and res["latest"]["version"] == "0.2.0" and res["newer"] == ["0.2.0"]
    runtime.config_manager.update("updates.channel", "beta")
    assert (await mgr.check())["latest"]["version"] == "0.3.0-beta.1"
    runtime.config_manager.update("updates.channel", "stable")

    approval = mgr.request_install("0.2.0", "owner")
    assert approval.action == "updates.install"
    assert not (runtime.paths.releases / "0.2.0").exists()  # nothing happens before approval
    done = await runtime.approvals.approve(approval.id, "owner")
    assert done.status == "approved", done.result
    assert "Restart the JARVIS service" in done.result
    rel = runtime.paths.releases
    assert launcher.current_release(rel) == "0.2.0"
    assert (rel / "0.2.0" / "backend/jarvis/__init__.py").is_file()
    state = launcher.read_state(rel)
    assert state["pending"] and state["previous"] == launcher.BASE and Path(state["backup"]).is_file()
    hist = runtime.db.query("SELECT * FROM update_history")
    assert hist[0]["action"] == "install" and hist[0]["status"] == "ok"
    assert runtime.restart_reason == "update"

    # the new release confirms itself once healthy
    runtime.environ["JARVIS_RELEASE"] = "0.2.0"
    await UpdateHealthService(mgr, wait=0).run()
    assert launcher.read_state(rel)["pending"] is False

    # downgrades and re-installs are refused
    with pytest.raises(UpdateError, match="not newer"):
        await mgr.install("0.0.9", "owner")

    approval = mgr.request_rollback("owner")
    done = await runtime.approvals.approve(approval.id, "owner")
    assert done.status == "approved", done.result
    assert launcher.current_release(rel) == launcher.BASE
    assert (runtime.paths.data / "restore-pending").is_file()
    s = mgr.status()
    assert s["active_release"] == "base" and s["installed"][0]["version"] == "0.2.0"
    assert "never updated automatically" in s["firmware"]


async def test_tampered_or_unsigned_updates_fail(runtime, update_source, tmp_path):
    mgr = runtime.updates
    pkg = update_source / "jarvis-os-0.2.0.tar.gz"
    rewrite(pkg, tmp_path / "t.tar.gz", change=lambda n, d: d + b"#" if n.endswith("plugin.yaml") else d)
    (tmp_path / "t.tar.gz").replace(pkg)
    write_index(update_source)  # even with a matching index checksum, the signature check fails
    with pytest.raises(UpdateError, match="modified after signing"):
        await mgr.install("0.2.0", "owner")
    assert not (runtime.paths.releases / "0.2.0").exists()
    assert runtime.db.query("SELECT status FROM update_history")[0]["status"] == "failed"
    for f in (runtime.paths.data / "update-keys").iterdir():
        f.unlink()
    with pytest.raises(UpdateError, match="no trusted update keys"):
        await mgr.install("0.2.0", "owner")
    runtime.environ["JARVIS_DEPLOYMENT"] = "docker"
    with pytest.raises(UpdateError, match="Docker"):
        mgr.request_install("0.2.0", "owner")


def test_requirement_check(runtime):
    mgr = runtime.updates
    assert mgr.missing_requirements({"fastapi": "0.1"}) == []
    assert mgr.missing_requirements({"fastapi": "999.0"})[0].startswith("fastapi 999.0+")
    assert "not installed" in mgr.missing_requirements({"surely-not-a-package-xyz": "1"})[0]
    problems = mgr.compatibility({"version": "9.0.0", "min_upgrade_from": "5.0.0", "requires": {}})
    assert problems == ["9.0.0 can only be installed over 5.0.0 or later"]


def test_restart_request(runtime):
    assert runtime.request_restart("test") is False
    called = []
    runtime.restart_handler = lambda: called.append(True)
    assert runtime.request_restart("test") is True and called


def test_updates_api(owner_client, runtime, tmp_path):
    s = owner_client.get("/api/v1/updates").json()
    assert s["version"] == __version__ and s["can_install"] is False
    assert owner_client.post("/api/v1/updates/check").status_code == 400  # no source configured
    assert owner_client.post("/api/v1/updates/install", json={"version": "not-a-version"}).status_code == 422
    name = owner_client.post("/api/v1/backups", json={"reason": "api"}).json()["name"]
    assert any(b["name"] == name for b in owner_client.get("/api/v1/backups").json()["backups"])
    r = owner_client.post(f"/api/v1/backups/{name}/restore").json()
    pending = owner_client.get("/api/v1/approvals").json()["pending"]
    assert any(a["id"] == r["approval_id"] for a in pending)
    ok = owner_client.post(f"/api/v1/approvals/{r['approval_id']}/approve", json={"pin": "4321"}).json()
    assert "next time JARVIS starts" in ok["result"]
    assert (runtime.paths.data / "restore-pending").read_text().endswith(name)
    assert owner_client.post("/api/v1/backups/nope.tar.gz/restore").status_code == 404
    out = owner_client.post("/api/v1/terminal/exec", json={"command": "update status"}).json()
    assert __version__ in str(out)


# ---------------------------------------------------------------------- recovery CLI
def test_recovery_cli(runtime, data_dir, monkeypatch, capsys):
    runtime.auth.create_user("owner", "Correct-Horse-42", "owner")
    runtime.db.execute("INSERT INTO plugins(id, version, enabled, trusted, installed_at) "
                       "VALUES ('demo', '1.0.0', 1, 1, 'x')")
    d = ["--data-dir", str(data_dir)]
    assert recovery(d + ["status"]) == 0
    assert "Active release:  base" in capsys.readouterr().out
    assert recovery(d + ["check"]) == 0
    assert "Database:   ok" in capsys.readouterr().out
    assert recovery(d + ["safe-mode", "on"]) == 0 and (data_dir / "safe-mode").exists()
    assert recovery(d + ["backup", "before", "fix"]) == 0
    name = backups.list_backups(data_dir)[0]["name"]
    assert "before-fix" in name
    assert recovery(d + ["disable-plugins"]) == 0
    assert runtime.db.scalar("SELECT enabled FROM plugins WHERE id = 'demo'") == 0
    answers = iter(["New-Password-99", "New-Password-99"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    assert recovery(d + ["reset-password", "owner"]) == 0
    uid = runtime.auth.list_users()[0]["id"]
    assert runtime.auth.verify_password(uid, "New-Password-99")
    runtime.config_manager.update("general.assistant_name", "Jarvis")
    assert recovery(d + ["reset-config", "--yes"]) == 0 and not runtime.paths.config_file.exists()
    runtime.db.close()
    assert recovery(d + ["restore", name, "--yes"]) == 0
    assert recovery(d + ["rollback", "--yes"]) == 1  # nothing to roll back to
    assert recovery(d + ["safe-mode", "off"]) == 0 and not (data_dir / "safe-mode").exists()


async def test_safe_mode_skips_plugins(runtime):
    await runtime.plugins.enable("unit_converter", "owner")
    runtime.plugins.unload("unit_converter")
    runtime.safe_mode = True
    await runtime.plugins.start()
    assert "unit_converter" not in runtime.plugins.loaded


def test_read_manifest_rejects_garbage(tmp_path):
    bad = tmp_path / "x.tar.gz"
    bad.write_bytes(b"not a tarball")
    with pytest.raises(PackageError):
        read_manifest(bad)
