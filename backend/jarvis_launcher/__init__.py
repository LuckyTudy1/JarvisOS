"""``jarvis-launch``: starts the active JARVIS release and rolls back a release that keeps failing.

The service manager (systemd ``Restart=always``) runs this instead of ``jarvisd`` directly. It uses only
the standard library, so a broken release cannot break it.

Layout under the data directory::

    releases/
        0.2.0/            unpacked, signature-verified release (backend/, cli/, plugins/, config/ ...)
        0.3.0/
        current -> 0.3.0  symlink to the active release; absent means "the installed base package"
        state.json        {"current", "previous", "pending", "boot_attempts", "backup", ...}

After an update ``pending`` is true. Every start increments ``boot_attempts``; jarvisd clears ``pending``
once it has run healthily for a while (``jarvis.updates.manager.UpdateHealthService``). If a pending
release fails to come up ``MAX_BOOT_ATTEMPTS`` times, the launcher switches back to the previous release
and leaves ``restore-pending`` so the previous code restores the database/config backup taken before
the update (``jarvis.updates.backup.apply_pending_restore``).
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

MAX_BOOT_ATTEMPTS = 3
BASE = "base"  # the release installed by the installer/pip, outside releases/
RELEASE_PATHS = ("backend", "cli", "companion", "plugin-sdk", "device/agent")


def data_dir() -> Path:
    env = os.environ.get("JARVIS_DATA_DIR")
    if env:
        return Path(env).expanduser().resolve()
    xdg = os.environ.get("XDG_DATA_HOME")
    return ((Path(xdg) if xdg else Path.home() / ".local" / "share") / "jarvis").resolve()


def read_state(releases: Path) -> dict[str, Any]:
    try:
        return json.loads((releases / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_state(releases: Path, state: dict[str, Any]) -> None:
    releases.mkdir(parents=True, exist_ok=True)
    tmp = releases / "state.json.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(state, indent=2))
        fh.flush()
        os.fsync(fh.fileno())  # on disk before it replaces the old one, in case the power goes
    os.replace(tmp, releases / "state.json")


def current_release(releases: Path) -> str:
    link = releases / "current"
    if link.is_symlink() and (releases / os.readlink(link)).is_dir():
        return os.readlink(link)
    return BASE


def switch_current(releases: Path, version: str) -> None:
    """Atomically point ``current`` at a release directory (or remove it for the base install)."""
    link = releases / "current"
    if version == BASE:
        if link.is_symlink():
            link.unlink()
        return
    if not (releases / version).is_dir() or "/" in version or version.startswith("."):
        raise ValueError(f"release {version} is not installed")
    tmp = releases / "current.tmp"
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    os.symlink(version, tmp)
    os.replace(tmp, link)


def decide(releases: Path) -> tuple[str, list[str]]:
    """Choose the release to run, rolling back if needed. Returns (release, notes)."""
    state = read_state(releases)
    notes: list[str] = []
    current = current_release(releases)
    if state.get("pending") and state.get("current") == current:
        attempts = int(state.get("boot_attempts", 0))
        if attempts >= MAX_BOOT_ATTEMPTS:
            previous = state.get("previous") or BASE
            if previous != BASE and not (releases / previous).is_dir():
                previous = BASE
            switch_current(releases, previous)
            if state.get("backup"):
                (releases.parent / "restore-pending").write_text(str(state["backup"]), encoding="utf-8")
            notes.append(f"release {current} failed to start {attempts} times; rolled back to {previous}")
            # The failed release must not become the "previous" one: a manual rollback would then switch
            # to it with the trial period off, and it would fail to start for ever. JARVIS also won't
            # offer or install it again (a fixed release needs a new version number).
            failed = [v for v in state.get("failed_releases", []) if v != current] + [current]
            state.update({"current": previous, "previous": None, "pending": False, "boot_attempts": 0,
                          "backup": None, "rolled_back_from": current, "rolled_back_at": time.time(),
                          "rollback_reported": False, "failed_releases": failed[-10:]})
            history = state.setdefault("history", [])
            history.append({"ts": time.time(), "action": "auto-rollback", "from": current, "to": previous})
            state["history"] = history[-20:]
            write_state(releases, state)
            return previous, notes
        state["boot_attempts"] = attempts + 1
        write_state(releases, state)
        notes.append(f"starting release {current} (attempt {attempts + 1} of {MAX_BOOT_ATTEMPTS} before rollback)")
    return current, notes


def command_for(releases: Path, release: str, argv: list[str]) -> tuple[list[str], dict[str, str]]:
    env = dict(os.environ)
    if release != BASE:
        root = releases / release
        paths = [str(root / p) for p in RELEASE_PATHS]
        env["PYTHONPATH"] = os.pathsep.join(paths + [env["PYTHONPATH"]] if env.get("PYTHONPATH") else paths)
    env["JARVIS_RELEASE"] = release
    env["JARVIS_SUPERVISED"] = env.get("JARVIS_SUPERVISED", "1")
    return [sys.executable, "-m", "jarvis.main", *argv], env


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    releases = data_dir() / "releases"
    release, notes = decide(releases)
    for n in notes:
        print(f"jarvis-launch: {n}", file=sys.stderr, flush=True)
    cmd, env = command_for(releases, release, argv)
    os.execve(cmd[0], cmd, env)
    return 0  # pragma: no cover - execve does not return
