"""Checking for, installing and rolling back JARVIS releases.

Every install and rollback is an owner-approved action (``updates.install``), backed up first and
recorded in ``update_history`` and the audit log. Nothing is installed automatically: ``auto_check``
only looks for new versions and tells the owner. Device firmware (emOS on the Echo Dot) is **not**
updated here: that is a separate, manual, owner-approved procedure (docs/deployment/echo-dot-2.md).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import shutil
import time
from importlib import metadata
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from jarvis_launcher import BASE, MAX_BOOT_ATTEMPTS, current_release, read_state, switch_current, write_state

from .. import __version__
from ..db import utcnow
from ..paths import bundled_config_dir
from ..services import Service
from . import backup as backups
from .package import PackageError, Verified, load_public_keys, unpack, verify_package, version_tuple

log = logging.getLogger("jarvis.updates")

HEALTH_SECONDS = 90.0
CHECK_INTERVAL = 24 * 3600
MAX_DOWNLOAD = 200 * 1024 * 1024


class UpdateError(Exception):
    pass


def _local_host(host: str | None) -> bool:
    return host in ("localhost", "127.0.0.1", "::1")


class UpdateManager:
    def __init__(self, rt):
        self.rt = rt
        self.busy = False

    # ------------------------------------------------------------------ facts
    @property
    def releases(self) -> Path:
        return self.rt.paths.releases

    def deployment(self) -> str:
        explicit = self.rt.environ.get("JARVIS_DEPLOYMENT")
        if explicit:
            return explicit
        return "launcher" if self.rt.environ.get("JARVIS_RELEASE") else "direct"

    def failed_releases(self) -> list[str]:
        """Releases that failed to start here and were rolled back by the launcher."""
        return [str(v) for v in read_state(self.releases).get("failed_releases", [])]

    def report_rollback(self) -> str | None:
        """Record an automatic rollback in the history (the restored backup predates it) and say so once."""
        state = read_state(self.releases)
        failed = state.get("rolled_back_from")
        if not failed or state.get("rollback_reported", True):
            return None
        now = current_release(self.releases)
        restored = getattr(self.rt, "restored_backup", None) or {}
        note = f"{failed} failed to start {MAX_BOOT_ATTEMPTS} times, so the launcher went back to {now}"
        if restored.get("error"):
            note += f"; restoring the backup made before the update failed: {restored['error']}"
        elif restored:
            note += " and restored the backup made just before the update"
        self._history("auto-rollback", failed, now, "ok", note)
        self.rt.audit.record("system", "update.auto_rollback", f"{failed}->{now}", "ok")
        self.rt.events.publish_nowait("update.rolled_back", {"failed": failed, "release": now, "note": note},
                                      "updates")
        log.warning("%s. It won't be offered again.", note)
        state["rollback_reported"] = True
        write_state(self.releases, state)
        return note

    def running_release(self) -> str:
        return self.rt.environ.get("JARVIS_RELEASE") or BASE

    def key_dirs(self) -> list[Path]:
        return [bundled_config_dir() / "update-keys", self.rt.paths.data / "update-keys"]

    def trusted_keys(self):
        return load_public_keys(self.key_dirs())

    def installed_releases(self) -> list[dict[str, Any]]:
        out = []
        if self.releases.is_dir():
            for d in sorted(self.releases.iterdir(), key=lambda p: version_tuple(p.name), reverse=True):
                if d.is_dir() and not d.is_symlink() and (d / "release.json").is_file():
                    try:
                        info = json.loads((d / "release.json").read_text(encoding="utf-8"))
                    except ValueError:
                        continue
                    out.append({"version": info.get("version", d.name), "created": info.get("created"),
                                "channel": info.get("channel"), "key_id": info.get("key_id")})
        return out

    def _kv(self, key: str) -> Any:
        row = self.rt.db.query_one("SELECT value FROM kv WHERE namespace = 'updates' AND key = ?", (key,))
        return json.loads(row["value"]) if row else None

    def _set_kv(self, key: str, value: Any) -> None:
        self.rt.db.execute("INSERT INTO kv(namespace, key, value, updated_at) VALUES ('updates', ?, ?, ?) "
                           "ON CONFLICT(namespace, key) DO UPDATE SET value = excluded.value, "
                           "updated_at = excluded.updated_at", (key, json.dumps(value), utcnow().isoformat()))

    def status(self) -> dict[str, Any]:
        state = read_state(self.releases)
        cfg = self.rt.config.updates
        deployment = self.deployment()
        return {
            "version": __version__, "running_release": self.running_release(),
            "active_release": current_release(self.releases), "deployment": deployment,
            "can_install": deployment not in ("docker",) and bool(cfg.source),
            "channel": cfg.channel, "source": cfg.source, "auto_check": cfg.auto_check,
            "trusted_keys": sorted(self.trusted_keys()), "last_check": self._kv("last_check"),
            "state": {k: v for k, v in state.items() if k != "history"},
            "installed": self.installed_releases(), "busy": self.busy,
            "history": self.rt.db.query("SELECT * FROM update_history ORDER BY id DESC LIMIT 20"),
            "backups": backups.list_backups(self.rt.paths.data),
            "firmware": "Echo Dot firmware (emOS) is never updated automatically. Follow the owner-approved "
                        "procedure in docs/deployment/echo-dot-2.md.",
            "restart_pending": bool(getattr(self.rt, "restart_reason", None)),
        }

    # ------------------------------------------------------------------ source
    def _source(self) -> str:
        src = (self.rt.config.updates.source or "").strip()
        if not src:
            raise UpdateError("No update source is configured (updates.source).")
        return src

    async def _fetch_index(self) -> dict[str, Any]:
        src = self._source()
        p = urlparse(src)
        if p.scheme in ("http", "https"):
            if p.scheme == "http" and not _local_host(p.hostname):
                raise UpdateError("Update sources must use https.")
            from ..integrations.http import HttpError, get_json

            url = src if src.endswith(".json") else src.rstrip("/") + "/index.json"
            try:
                return await get_json(url, timeout=20)
            except HttpError as exc:
                raise UpdateError(f"Couldn't reach the update source: {exc}") from exc
        path = Path(src).expanduser()
        index = path if path.is_file() else path / "index.json"
        try:
            return json.loads(index.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise UpdateError(f"Couldn't read {index}: {exc}") from exc

    def _eligible(self, entry: dict[str, Any]) -> bool:
        channel = entry.get("channel", "stable")
        return channel == "stable" or (self.rt.config.updates.channel == "beta" and channel == "beta")

    async def check(self) -> dict[str, Any]:
        index = await self._fetch_index()
        entries = [e for e in index.get("releases", []) if isinstance(e, dict) and self._eligible(e)]
        newer = [e for e in entries if version_tuple(str(e.get("version"))) > version_tuple(__version__)]
        newer.sort(key=lambda e: version_tuple(e["version"]), reverse=True)
        failed = set(self.failed_releases())
        failed_here = [e["version"] for e in newer if e["version"] in failed]
        newer = [e for e in newer if e["version"] not in failed]
        result = {"checked_at": utcnow().isoformat(), "current": __version__,
                  "available": bool(newer), "latest": newer[0] if newer else None,
                  "newer": [e["version"] for e in newer][:10], "failed_here": failed_here}
        self._set_kv("last_check", result)
        if newer:
            self.rt.events.publish_nowait("update.available", {"version": newer[0]["version"],
                                                               "notes": str(newer[0].get("notes", ""))[:300]}, "updates")
        return result

    async def _download(self, entry: dict[str, Any]) -> Path:
        cache = self.rt.paths.cache / "updates"
        cache.mkdir(parents=True, exist_ok=True)
        name = f"jarvis-os-{entry['version']}.tar.gz"
        target = cache / name
        src = self._source()
        ref = str(entry.get("file") or name)
        p = urlparse(src)
        if p.scheme in ("http", "https"):
            base = src if src.endswith("/") else (src.rsplit("/", 1)[0] + "/" if src.endswith(".json") else src + "/")
            url = urljoin(base, ref)
            u = urlparse(url)
            if u.scheme != "https" and not _local_host(u.hostname):
                raise UpdateError("Packages must be downloaded over https.")
            from ..integrations.http import client

            size = 0
            with open(target, "wb") as out:
                async with client(120) as c, c.stream("GET", url) as r:
                    if r.status_code >= 400:
                        raise UpdateError(f"Download failed: HTTP {r.status_code}")
                    async for chunk in r.aiter_bytes():
                        size += len(chunk)
                        if size > MAX_DOWNLOAD:
                            raise UpdateError("The package is too large.")
                        out.write(chunk)
        else:
            base_dir = Path(src).expanduser()
            base_dir = base_dir.parent if base_dir.is_file() else base_dir
            file = (base_dir / Path(ref).name)  # never follow paths out of the source folder
            if not file.is_file():
                raise UpdateError(f"{file.name} is not in the update source.")
            shutil.copyfile(file, target)
        if entry.get("sha256"):
            h = hashlib.sha256(target.read_bytes()).hexdigest()
            if h != entry["sha256"]:
                target.unlink(missing_ok=True)
                raise UpdateError("The downloaded package doesn't match the index checksum.")
        return target

    # ------------------------------------------------------------------ checks
    @staticmethod
    def missing_requirements(requires: dict[str, str]) -> list[str]:
        problems = []
        for dist, minimum in (requires or {}).items():
            try:
                have = metadata.version(dist)
            except metadata.PackageNotFoundError:
                problems.append(f"{dist} (not installed)")
                continue
            if version_tuple(_three(have))[:3] < version_tuple(_three(minimum))[:3]:
                problems.append(f"{dist} {minimum}+ (have {have})")
        return problems

    def compatibility(self, manifest: dict[str, Any]) -> list[str]:
        problems = []
        v = manifest["version"]
        if version_tuple(v) <= version_tuple(__version__):
            problems.append(f"{v} is not newer than the running version {__version__}")
        if version_tuple(__version__) < version_tuple(manifest.get("min_upgrade_from") or "0.0.0"):
            problems.append(f"{v} can only be installed over {manifest['min_upgrade_from']} or later")
        missing = self.missing_requirements(manifest.get("requires") or {})
        if missing:
            problems.append("it needs newer Python packages, so use the full installer: " + ", ".join(missing))
        return problems

    # ------------------------------------------------------------------ install / rollback
    def request_install(self, version: str, actor: str):
        if self.deployment() == "docker":
            raise UpdateError("This JARVIS runs in Docker: update by pulling the new image (docs/deployment).")
        self._source()

        async def run() -> str:
            return await self.install(version, actor)

        return self.rt.approvals.request("updates.install", f"Install JARVIS OS {version} (now {__version__})",
                                         actor, run, {"version": version})

    async def install(self, version: str, actor: str) -> str:
        if self.busy:
            raise UpdateError("An update is already in progress.")
        self.busy = True
        try:
            return await self._install(version, actor)
        except (UpdateError, PackageError, backups.BackupError) as exc:
            self._history("install", __version__, version, "failed", str(exc))
            self.rt.audit.record(actor, "update.install", version, "failed", {"error": str(exc)[:300]})
            raise UpdateError(str(exc)) from exc
        finally:
            self.busy = False

    async def _install(self, version: str, actor: str) -> str:
        index = await self._fetch_index()
        entry = next((e for e in index.get("releases", []) if e.get("version") == version), None)
        if entry is None or not self._eligible(entry):
            raise UpdateError(f"Version {version} isn't offered on the {self.rt.config.updates.channel} channel.")
        if version in self.failed_releases():
            raise UpdateError(f"{version} failed to start on this computer and was rolled back, so JARVIS won't "
                              "install it again. Install a newer version when one is published.")
        package = await self._download(entry)
        verified: Verified = await asyncio.to_thread(verify_package, package, self.trusted_keys())
        if verified.manifest["version"] != version:
            raise UpdateError("The package is for a different version than the index says.")
        problems = self.compatibility(verified.manifest)
        if problems:
            raise UpdateError("; ".join(problems))
        backup = await asyncio.to_thread(backups.create_backup, self.rt.paths.data, f"before-{version}",
                                         __version__, self.rt.db.schema_version(), self.rt.db)
        target = self.releases / version
        if target.exists():
            if current_release(self.releases) == version:
                raise UpdateError(f"{version} is already the active release.")
            await asyncio.to_thread(shutil.rmtree, target)
        await asyncio.to_thread(unpack, verified, target)
        state = read_state(self.releases)
        previous = current_release(self.releases)
        switch_current(self.releases, version)
        state.update({"current": version, "previous": previous, "pending": True, "boot_attempts": 0,
                      "backup": str(backup), "installed_at": time.time(), "installed_by": actor,
                      "key_id": verified.key_id})
        state.setdefault("history", []).append({"ts": time.time(), "action": "install", "from": previous,
                                                "to": version})
        state["history"] = state["history"][-20:]
        write_state(self.releases, state)
        self.prune_releases()
        package.unlink(missing_ok=True)
        self._history("install", __version__, version, "ok", f"backup {backup.name}; key {verified.key_id}")
        self.rt.audit.record(actor, "update.install", version, "ok", {"backup": backup.name})
        self.rt.events.publish_nowait("update.installed", {"version": version}, "updates")
        return self._restart_message(f"JARVIS OS {version} is installed")

    def request_rollback(self, actor: str):
        state = read_state(self.releases)
        previous = state.get("previous")
        if not previous:
            raise UpdateError("There is no previous release to go back to.")

        async def run() -> str:
            return await self.rollback(actor)

        return self.rt.approvals.request("updates.install", f"Roll back to {previous} and restore the backup "
                                                            "taken before the update", actor, run,
                                         {"to": previous})

    async def rollback(self, actor: str) -> str:
        state = read_state(self.releases)
        previous, current = state.get("previous"), current_release(self.releases)
        if not previous:
            raise UpdateError("There is no previous release to go back to.")
        if previous != BASE and not (self.releases / previous).is_dir():
            raise UpdateError(f"Release {previous} is no longer installed.")
        switch_current(self.releases, previous)
        if state.get("backup") and Path(state["backup"]).is_file():
            backups.stage_restore(self.rt.paths.data, Path(state["backup"]))
        state.update({"current": previous, "previous": current, "pending": False, "boot_attempts": 0,
                      "backup": None})
        state.setdefault("history", []).append({"ts": time.time(), "action": "rollback", "from": current,
                                                "to": previous})
        write_state(self.releases, state)
        self._history("rollback", current, previous, "ok", "")
        self.rt.audit.record(actor, "update.rollback", f"{current}->{previous}", "ok")
        return self._restart_message(f"Rolled back to {previous}")

    def prune_releases(self) -> None:
        state = read_state(self.releases)
        keep = {state.get("current"), state.get("previous"), current_release(self.releases)}
        versions = [r["version"] for r in self.installed_releases()]
        extra = [v for v in versions if v not in keep]
        budget = max(self.rt.config.updates.keep_releases - len(keep & set(versions)), 0)
        for v in extra[budget:]:
            shutil.rmtree(self.releases / v, ignore_errors=True)

    def _history(self, action: str, frm: str, to: str, status: str, notes: str) -> None:
        self.rt.db.insert("update_history", {"ts": utcnow().isoformat(), "from_version": frm, "to_version": to,
                                             "action": action, "status": status, "notes": notes[:500]})

    def _restart_message(self, done: str) -> str:
        if self.deployment() == "launcher" and self.rt.request_restart("update"):
            return f"{done}. JARVIS is restarting to use it."
        self.rt.restart_reason = "update"
        self.rt.events.publish_nowait("system.restart_required", {"reason": "update"}, "updates")
        return (f"{done}. Restart the JARVIS service to use it (it runs through jarvis-launch, which also rolls "
                "back automatically if the new version fails to start).")

    # ------------------------------------------------------------------ backups
    async def create_backup(self, reason: str = "manual") -> Path:
        return await asyncio.to_thread(backups.create_backup, self.rt.paths.data, reason, __version__,
                                       self.rt.db.schema_version(), self.rt.db)

    def request_restore(self, name: str, actor: str):
        archive = backups.resolve(self.rt.paths.data, name)
        meta = backups.read_meta(archive)

        def run() -> str:
            backups.stage_restore(self.rt.paths.data, archive)
            self.rt.audit.record(actor, "backup.restore", archive.name, "staged")
            if self.rt.request_restart("restore"):
                return f"Restoring {archive.name}. JARVIS is restarting."
            self.rt.restart_reason = "restore"
            return f"{archive.name} will be restored the next time JARVIS starts. Restart the service now."

        return self.rt.approvals.request("updates.install", f"Restore backup from {meta.get('created')} "
                                                            f"({meta.get('reason')}); current data is backed up first",
                                         actor, run, {"backup": archive.name})


def _three(v: str) -> str:
    parts = (v.split("+")[0].split("-")[0].split(".") + ["0", "0", "0"])[:3]
    return ".".join(p if p.isdigit() else "".join(ch for ch in p if ch.isdigit()) or "0" for p in parts)


class UpdateHealthService(Service):
    """Confirms a freshly installed release once it has run healthily, so the launcher keeps it."""

    name = "update-health"
    description = "Confirms a new release after a healthy start"

    def __init__(self, manager: UpdateManager, wait: float = HEALTH_SECONDS):
        self.manager = manager
        self.wait = wait

    async def run(self) -> None:
        self.manager.report_rollback()
        rel = self.manager.releases
        state = read_state(rel)
        running = self.manager.running_release()
        if not state.get("pending") or state.get("current") != running:
            return
        await asyncio.sleep(self.wait)
        services = await self.manager.rt.supervisor.status()
        failed = [s["name"] for s in services if s["state"] == "failed"]
        if failed:
            log.warning("release %s not confirmed: failed services %s", running, ", ".join(failed))
            return
        state = read_state(rel)
        state.update({"pending": False, "boot_attempts": 0, "confirmed_at": time.time()})
        write_state(rel, state)
        self.manager._history("confirm", running, running, "ok", "healthy after start")
        self.manager.rt.events.publish_nowait("update.confirmed", {"version": running}, "updates")
        log.info("release %s confirmed healthy", running)


class UpdateCheckService(Service):
    name = "update-check"
    description = "Looks for new JARVIS versions once a day (never installs by itself)"

    def __init__(self, manager: UpdateManager, first_delay: float = 300.0):
        self.manager = manager
        self.first_delay = first_delay

    async def run(self) -> None:
        await asyncio.sleep(self.first_delay)
        while True:
            cfg = self.manager.rt.config.updates
            if cfg.auto_check and cfg.source:
                try:
                    await self.manager.check()
                except UpdateError as exc:
                    log.info("update check: %s", exc)
            await asyncio.sleep(CHECK_INTERVAL)
