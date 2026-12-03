"""Backups of the things that matter and can't be re-downloaded.

A backup is ``backups/jarvis-backup-<UTC time>-<reason>.tar.gz`` with:

* ``jarvis.db``: a consistent copy of the database (settings, users, routines, schedules, history);
* ``config.yaml``;
* ``secrets.enc`` and ``secret.key``, the encrypted credential store and its key, so a restore
  brings sign-ins back. **Treat backups as sensitive.** They stay in the private data directory
  (mode 0700, files 0600). Copy them elsewhere only to encrypted storage;
* ``plugins/``: plugins installed through approvals;
* ``backup.json``: version, database schema, reason and time.

Never included: voice recordings, downloaded models, music, logs and caches.

Restores replace those files while jarvisd is **not** running. The recovery CLI does it directly.
From the Control Centre it is staged as ``restore-pending`` and applied at the next start, before
the database is opened. A safety backup of the current state is always taken first.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import shutil
import sqlite3
import tarfile
import tempfile
import time
from pathlib import Path, PurePosixPath
from typing import Any

from .. import __version__

log = logging.getLogger("jarvis.updates.backup")

FILES = ("jarvis.db", "config.yaml", "secrets.enc", "secret.key")
PREFIX = "jarvis-backup-"
KEEP = 10


class BackupError(Exception):
    pass


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", text.lower()).strip("-")[:40] or "manual"


def create_backup(data: Path, reason: str = "manual", version: str = "", schema: int | None = None,
                  db=None, keep: int = KEEP) -> Path:
    """``db``: the open :class:`jarvis.db.Database`, for an online-consistent copy; else the file is copied
    with SQLite's backup API (jarvisd stopped)."""
    backups = data / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    target = backups / f"{PREFIX}{stamp}-{_slug(reason)}.tar.gz"
    n = 1
    while target.exists():
        n += 1
        target = backups / f"{PREFIX}{stamp}-{_slug(reason)}-{n}.tar.gz"
    with tempfile.TemporaryDirectory(dir=backups) as tmp:
        tmpdb = Path(tmp) / "jarvis.db"
        if db is not None:
            db.backup_to(tmpdb)
        elif (data / "jarvis.db").exists():
            src = sqlite3.connect(f"file:{data / 'jarvis.db'}?mode=ro", uri=True)
            dest = sqlite3.connect(tmpdb)
            try:
                src.backup(dest)
            finally:
                dest.close()
                src.close()
        meta = {"format": 1, "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "reason": reason[:200],
                "version": version, "schema": schema, "files": []}
        partial = target.with_name(target.name + ".partial")
        fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh, tarfile.open(fileobj=fh, mode="w:gz") as tar:
            for name in FILES:
                src_path = tmpdb if name == "jarvis.db" else data / name
                if src_path.is_file():
                    tar.add(str(src_path), name)
                    meta["files"].append(name)
            plugins = data / "plugins"
            if plugins.is_dir():
                for f in sorted(plugins.rglob("*")):
                    if f.is_file() and not f.is_symlink() and "__pycache__" not in f.parts:
                        tar.add(str(f), f"plugins/{f.relative_to(plugins).as_posix()}")
                meta["files"].append("plugins/")
            raw = json.dumps(meta, indent=2).encode()
            info = tarfile.TarInfo("backup.json")
            info.size, info.mtime, info.mode = len(raw), int(time.time()), 0o600
            tar.addfile(info, io.BytesIO(raw))
        os.replace(partial, target)
    prune(data, keep)
    log.info("backup created: %s", target.name)
    return target


def read_meta(archive: Path) -> dict[str, Any]:
    try:
        with tarfile.open(archive, "r:gz") as tar:
            f = tar.extractfile("backup.json")
            meta = json.loads(f.read(1 << 20)) if f else {}
    except (tarfile.TarError, KeyError, OSError, ValueError) as exc:
        raise BackupError(f"{archive.name} is not a JARVIS backup: {exc}") from exc
    return meta


def list_backups(data: Path) -> list[dict[str, Any]]:
    out = []
    for f in sorted((data / "backups").glob(f"{PREFIX}*.tar.gz"), reverse=True):
        try:
            meta = read_meta(f)
        except BackupError:
            meta = {"error": "unreadable"}
        out.append({"name": f.name, "size": f.stat().st_size, **{k: meta.get(k) for k in
                                                                  ("created", "reason", "version", "schema", "error")}})
    return out


def prune(data: Path, keep: int = KEEP) -> None:
    files = sorted((data / "backups").glob(f"{PREFIX}*.tar.gz"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[keep:]:
        old.unlink(missing_ok=True)


def resolve(data: Path, name: str) -> Path:
    """A backup by file name, only from the backups directory."""
    p = (data / "backups" / Path(name).name)
    if not p.is_file() or not p.name.startswith(PREFIX):
        raise BackupError(f"no backup called {name}")
    return p


def restore_backup(data: Path, archive: Path, safety_backup: bool = True) -> dict[str, Any]:
    """Replace the database, config, secrets and installed plugins with the backup's. jarvisd must be stopped."""
    meta = read_meta(archive)
    if safety_backup and (data / "jarvis.db").exists():
        create_backup(data, "before-restore", __version__, keep=KEEP + 1)
    with tarfile.open(archive, "r:gz") as tar, tempfile.TemporaryDirectory(dir=data) as tmp:
        stage = Path(tmp)
        for m in tar.getmembers():
            p = PurePosixPath(m.name)
            if p.is_absolute() or ".." in p.parts or not (m.isfile() or m.isdir()):
                raise BackupError(f"unsafe entry in backup: {m.name}")
            if m.isdir() or m.name == "backup.json":
                continue
            if m.name not in FILES and p.parts[0] != "plugins":
                raise BackupError(f"unexpected file in backup: {m.name}")
            dest = stage.joinpath(*p.parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with open(dest, "wb") as out:
                out.write(tar.extractfile(m).read())  # type: ignore[union-attr]
        if not (stage / "jarvis.db").is_file():
            raise BackupError("the backup has no database")
        with sqlite3.connect(stage / "jarvis.db") as conn:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupError("the database in the backup is damaged")
        for suffix in ("-wal", "-shm"):
            (data / f"jarvis.db{suffix}").unlink(missing_ok=True)
        for name in FILES:
            if (stage / name).is_file():
                os.replace(stage / name, data / name)
                os.chmod(data / name, 0o600)
        if (stage / "plugins").is_dir():
            shutil.rmtree(data / "plugins", ignore_errors=True)
            shutil.move(str(stage / "plugins"), str(data / "plugins"))
    log.warning("restored backup %s (from %s, version %s)", archive.name, meta.get("created"), meta.get("version"))
    return meta


def stage_restore(data: Path, archive: Path) -> None:
    read_meta(archive)
    (data / "restore-pending").write_text(str(archive), encoding="utf-8")


def apply_pending_restore(data: Path) -> dict[str, Any] | None:
    """Called at startup before the database is opened."""
    marker = data / "restore-pending"
    if not marker.is_file():
        return None
    target = Path(marker.read_text(encoding="utf-8").strip())
    marker.unlink()
    if not target.is_absolute():
        target = data / "backups" / target.name
    if target.parent.resolve() != (data / "backups").resolve():
        log.error("ignoring restore-pending outside the backups directory: %s", target)
        return None
    try:
        return restore_backup(data, target)
    except (BackupError, OSError, sqlite3.Error) as exc:
        log.error("pending restore of %s failed: %s", target.name, exc)
        return {"error": str(exc)}
