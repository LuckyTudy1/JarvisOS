"""The JARVIS runtime: constructs every subsystem and owns their lifecycle.

``JarvisRuntime`` is a plain dependency container. Subsystems receive what they need through
their constructors, which keeps each one testable on its own and replaceable.
"""

from __future__ import annotations

import asyncio
import logging
import os
import platform
import time
from datetime import timedelta
from pathlib import Path
from typing import Any
from collections.abc import Callable

from . import __version__, watchdog
from .ai.services import ServiceRegistry
from .config import ConfigManager, JarvisConfig
from .db import Database, iso, utcnow
from .hosthealth import HostHealth
from .db_migrations import MIGRATIONS
from .events import EventBus
from .logging_setup import RING, configure_logging
from .paths import Paths, default_data_dir
from .security.approvals import Approval, ApprovalManager
from .security.audit import AuditLog
from .security.auth import AuthManager
from .security.rbac import PERSONAL_DATA_PERMISSIONS
from .security.ratelimit import RateLimiter
from .security.secrets_store import SecretStore
from .services import FunctionService, Supervisor
from .tasks import TaskManager

log = logging.getLogger("jarvis.runtime")


class JarvisRuntime:
    def __init__(self, data_dir: Path | None = None, environ: dict[str, str] | None = None,
                 configure_logs: bool = True, enable_network_services: bool = True):
        self.started_at = time.time()
        self.environ = dict(os.environ if environ is None else environ)
        self.paths = Paths(data_dir or default_data_dir()).ensure()
        if configure_logs:
            configure_logging(self.paths.logs, self.environ.get("JARVIS_LOG_LEVEL", "INFO"))
        self.logs = RING
        # A restore staged from the Control Centre (or by an automatic rollback) is applied before
        # anything opens the database or reads the config.
        from .updates.backup import apply_pending_restore

        self.restored_backup = apply_pending_restore(self.paths.data)
        self.safe_mode = (self.paths.data / "safe-mode").exists() or self.environ.get("JARVIS_SAFE_MODE") == "1"
        if self.safe_mode:
            log.warning("SAFE MODE: plugins and automatic routines are off (jarvis-recovery safe-mode off)")
        self.restart_reason: str | None = None
        self.restart_handler: Callable[[], None] | None = None
        self.config_manager = ConfigManager(self.paths.config_file, self.environ)
        self.db = Database(self.paths.database)
        applied = self.db.migrate(MIGRATIONS)
        if applied:
            log.info("database migrated to schema %s", applied[-1])
        self.events = EventBus()
        self.secrets = SecretStore(self.paths.secrets, self.paths.secret_key, self.environ)
        self.audit = AuditLog(self.db)
        cfg = self.config
        self.auth = AuthManager(self.db, cfg.security.session_ttl_minutes)
        self.auth.grants_for = self.grants_for
        self.api_limiter = RateLimiter(cfg.security.api_requests_per_second)
        self.approvals = ApprovalManager(cfg.security.approval_ttl_seconds, on_change=self._approval_changed)
        self.supervisor = Supervisor(on_event=lambda t, d: self.events.publish_nowait(t, d, "supervisor"))
        self.tasks = TaskManager(self.db, publish=self.events.publish)
        self.ai_services = ServiceRegistry(self.tasks)  # empty: see jarvis.ai.services
        self.enable_network_services = enable_network_services
        self.extensions: dict[str, Any] = {}
        RING.sink = self._persist_log
        self.supervisor.add(FunctionService("housekeeping", self._housekeeping,
                                            "Expires sessions, trims logs and activity"))
        self.host_health = HostHealth(data_dir=self.paths.data)
        self.supervisor.add(FunctionService("host-health", self.host_health.run,
                                            "Watches this computer's power supply, temperature and disk space"))
        if watchdog.interval(self.environ) is not None:  # only under systemd with WatchdogSec=
            self.supervisor.add(FunctionService("watchdog", lambda: watchdog.heartbeat(self.environ),
                                                "Tells systemd JARVIS is responding, so a hang gets it restarted"))
        self._build_subsystems()

    # ------------------------------------------------------------------ properties
    @property
    def config(self) -> JarvisConfig:
        return self.config_manager.config

    @property
    def version(self) -> str:
        return __version__

    # ------------------------------------------------------------------ construction
    def _build_subsystems(self) -> None:
        """Hook for feature subsystems; populated by ``jarvis.assembly``."""
        from .assembly import assemble

        assemble(self)

    def _persist_log(self, item: dict) -> None:
        try:
            self.db.insert("logs", {"ts": iso(utcnow()), "level": item["level"], "source": item["source"],
                                    "message": item["message"][:2000]})
        except Exception:  # noqa: BLE001  # pragma: no cover - never let logging break the app
            pass

    def _approval_changed(self, approval: Approval) -> None:
        self.events.publish_nowait("approval.updated", approval.public(), "security")

    def request_restart(self, reason: str) -> bool:
        """Ask the process supervisor to restart jarvisd. False when nothing would restart it."""
        self.restart_reason = reason
        if self.restart_handler is None:
            return False
        log.warning("restarting: %s", reason)
        self.restart_handler()
        return True

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        log.info("JARVIS OS %s starting (data: %s)", __version__, self.paths.data)
        await self.supervisor.start_all()
        if self.auth.setup_code:
            log.warning("FIRST RUN: open the Control Centre and enter setup code %s to create the owner account",
                        self.auth.setup_code)
        await self.events.publish("system.started", {"version": __version__})

    async def stop(self) -> None:
        await self.events.publish("system.stopping", {})
        await self.tasks.cancel_all()
        await self.supervisor.stop_all()
        for hook in getattr(self, "shutdown_hooks", []):
            try:
                await hook()
            except Exception:  # noqa: BLE001
                log.exception("shutdown hook failed")

    def close(self) -> None:
        self.db.close()

    async def _housekeeping(self) -> None:
        while True:
            try:
                self.auth.purge_expired_sessions()
                p = self.config.privacy
                now = utcnow()
                self.db.execute("DELETE FROM logs WHERE ts < ?", (iso(now - timedelta(days=p.log_retention_days)),))
                self.db.execute("DELETE FROM activity WHERE ts < ?",
                                (iso(now - timedelta(days=p.activity_retention_days)),))
            except Exception:  # noqa: BLE001
                log.exception("housekeeping failed")
            await asyncio.sleep(3600)

    # ------------------------------------------------------------------ helpers
    def grants_for(self, username: str, role: str) -> frozenset[str]:
        """Permissions a person has on top of their role. Read live, so a change applies at once."""
        if role == "member" and username in self.config.security.personal_data_users:
            return PERSONAL_DATA_PERMISSIONS
        return frozenset()

    def record_activity(self, kind: str, summary: str, device_id: str | None = None) -> None:
        if not self.config.privacy.record_activity:
            return
        self.db.insert("activity", {"ts": iso(utcnow()), "kind": kind, "summary": summary[:300],
                                    "device_id": device_id})
        self.events.publish_nowait("activity", {"kind": kind, "summary": summary, "device_id": device_id})

    def system_info(self) -> dict[str, Any]:
        import psutil

        vm = psutil.virtual_memory()
        du = psutil.disk_usage(str(self.paths.data))
        proc = psutil.Process()
        return {
            "product": "JARVIS OS", "version": __version__,
            "uptime_seconds": round(time.time() - self.started_at),
            "host": platform.node(), "platform": f"{platform.system()} {platform.release()} ({platform.machine()})",
            "python": platform.python_version(),
            "cpu_percent": psutil.cpu_percent(interval=None), "cpu_count": psutil.cpu_count(),
            "memory": {"total": vm.total, "used": vm.used, "percent": vm.percent},
            "process_memory_rss": proc.memory_info().rss,
            "disk": {"total": du.total, "used": du.used, "percent": du.percent},
            "data_dir": str(self.paths.data),
            "timezone": self.config.general.timezone,
            "host_health": self.host_health.last(),
        }
