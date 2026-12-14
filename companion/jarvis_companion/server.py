"""The companion service that runs on your computer.

It does only three things, each fixed in code: report CPU/memory/disk use, open an app from
*your* allow-list (edited in the companion's own config file, not from JARVIS), and lock the
screen. There is no endpoint that runs arbitrary commands, and commands never go through a
shell. Every request must carry a valid HMAC signature made with the pairing secret.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import secrets
import shutil
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import __version__
from .protocol import Verifier

log = logging.getLogger("jarvis_companion")
MAX_BODY = 4096


def default_config_path() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home() / ".config")
    return base / "jarvis-companion" / "config.json"


def default_apps() -> dict[str, list[str]]:
    system = platform.system()
    if system == "Windows":
        return {"notepad": ["notepad.exe"], "calculator": ["calc.exe"], "file explorer": ["explorer.exe"]}
    if system == "Darwin":
        return {"safari": ["open", "-a", "Safari"], "calculator": ["open", "-a", "Calculator"],
                "finder": ["open", "-a", "Finder"]}
    apps = {}
    for name, cmd in (("firefox", "firefox"), ("calculator", "gnome-calculator"), ("files", "nautilus"),
                      ("terminal", None), ("text editor", "gedit")):
        if cmd and shutil.which(cmd):
            apps[name] = [cmd]
    return apps


def lock_command() -> list[str] | None:
    system = platform.system()
    if system == "Windows":
        return ["rundll32.exe", "user32.dll,LockWorkStation"]
    if system == "Darwin":
        return ["pmset", "displaysleepnow"]
    for cmd in (["loginctl", "lock-session"], ["xdg-screensaver", "lock"]):
        if shutil.which(cmd[0]):
            return cmd
    return None


def load_config(path: Path) -> dict[str, Any]:
    if path.exists():
        cfg = json.loads(path.read_text())
    else:
        cfg = {"name": platform.node().split(".")[0] or "computer", "host": "0.0.0.0", "port": 8790,
               "secret": secrets.token_urlsafe(32), "allowed_clients": [], "apps": default_apps(),
               "allow_lock": True}
        path.parent.mkdir(parents=True, exist_ok=True)
        # The file holds the pairing secret: create it readable by this user only, from the start.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(cfg, indent=2))
    return cfg


def stats() -> dict[str, Any]:
    import psutil

    vm = psutil.virtual_memory()
    disk = psutil.disk_usage(Path.home().anchor or "/")
    out = {"cpu_percent": psutil.cpu_percent(interval=0.3), "memory_used_gb": round(vm.used / 1e9, 1),
           "memory_total_gb": round(vm.total / 1e9, 1), "memory_percent": vm.percent,
           "disk_free_gb": round(disk.free / 1e9, 1), "disk_total_gb": round(disk.total / 1e9, 1),
           "disk_percent": disk.percent}
    try:
        bat = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    except (OSError, RuntimeError):  # e.g. Linux without /sys/class/power_supply: no battery to report
        bat = None
    if bat is not None:
        out["battery_percent"] = round(bat.percent)
    return out


class CompanionHandler(BaseHTTPRequestHandler):
    server_version = f"jarvis-companion/{__version__}"
    cfg: dict[str, Any] = {}
    verifier: Verifier | None = None
    launcher = staticmethod(lambda argv: subprocess.Popen(argv, stdin=subprocess.DEVNULL,  # noqa: S603 - argv only
                                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                                          start_new_session=True))

    def log_message(self, fmt, *args):  # quieter default logging
        log.info("%s %s", self.address_string(), fmt % args)

    def _reply(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorised(self, body: bytes) -> bool:
        allowed = self.cfg.get("allowed_clients") or []
        if allowed and self.client_address[0] not in allowed:
            return False
        return bool(self.verifier and self.verifier.verify(self.headers, self.command, self.path, body))

    def _body(self) -> bytes | None:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return None
        return self.rfile.read(n) if n else b""

    def do_GET(self):  # noqa: N802
        if not self._authorised(b""):
            return self._reply(401, {"error": "unauthorised"})
        if self.path == "/v1/info":
            return self._reply(200, {"name": self.cfg.get("name"), "version": __version__,
                                     "os": platform.system(), "apps": sorted(self.cfg.get("apps", {})),
                                     "can_lock": bool(self.cfg.get("allow_lock") and lock_command())})
        if self.path == "/v1/stats":
            try:
                return self._reply(200, stats())
            except ImportError:  # psutil is the companion's only optional dependency
                return self._reply(501, {"error": f"The companion on {self.cfg.get('name') or 'that computer'} needs "
                                                  "the psutil package to report its stats."})
        return self._reply(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        body = self._body()
        if body is None:
            return self._reply(413, {"error": "too large"})
        if not self._authorised(body):
            return self._reply(401, {"error": "unauthorised"})
        try:
            data = json.loads(body or b"{}")
        except ValueError:
            return self._reply(400, {"error": "bad json"})
        if self.path == "/v1/open":
            name = str(data.get("app", "")).strip().lower()
            apps = {k.lower(): v for k, v in (self.cfg.get("apps") or {}).items()}
            argv = apps.get(name)
            if not argv or not isinstance(argv, list):
                return self._reply(403, {"error": "not allowed", "app": name, "allowed": sorted(apps)})
            try:
                self.launcher([str(a) for a in argv])
            except OSError as exc:
                return self._reply(500, {"error": f"could not start: {exc.strerror}"})
            return self._reply(200, {"ok": True, "app": name})
        if self.path == "/v1/lock":
            cmd = lock_command() if self.cfg.get("allow_lock") else None
            if not cmd:
                return self._reply(403, {"error": "locking is not available"})
            try:
                self.launcher(cmd)
            except OSError as exc:
                return self._reply(500, {"error": f"could not lock: {exc.strerror}"})
            return self._reply(200, {"ok": True})
        return self._reply(404, {"error": "not found"})


def make_server(cfg: dict[str, Any], host: str | None = None, port: int | None = None) -> ThreadingHTTPServer:
    handler = type("Handler", (CompanionHandler,), {"cfg": cfg, "verifier": Verifier(cfg["secret"])})
    return ThreadingHTTPServer((host or cfg.get("host", "0.0.0.0"), port if port is not None else cfg.get("port", 8790)),
                               handler)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - interactive
    import argparse

    p = argparse.ArgumentParser(prog="jarvis-companion", description="Let JARVIS open apps and report stats")
    p.add_argument("--config", type=Path, default=default_config_path())
    p.add_argument("--show-pairing", action="store_true", help="print the pairing details and exit")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cfg = load_config(args.config)
    if args.show_pairing or sys.stdout.isatty():
        print(f"JARVIS companion '{cfg['name']}' — config: {args.config}")
        print(f"Pair it in the Control Centre (Integrations → Paired computers) with:\n"
              f"  name:   {cfg['name']}\n  url:    http://<this-computer's-ip>:{cfg['port']}\n"
              f"  secret: {cfg['secret']}")
        print("Allowed apps:", ", ".join(sorted(cfg.get("apps", {}))) or "none (edit the config file)")
        if args.show_pairing:
            return 0
    srv = make_server(cfg)
    log.info("listening on %s:%s", cfg.get("host"), cfg.get("port"))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
