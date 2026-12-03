"""``jarvis-recovery``: repair JARVIS from the machine it runs on, with jarvisd stopped.

It needs local access to the JARVIS machine, as the service user or root. That access is what
proves ownership here, so it can reset a forgotten owner password. It never touches the Echo Dot.

    jarvis-recovery status            versions, releases, update state, backups, safe mode
    jarvis-recovery check             database integrity, config validity, credential store
    jarvis-recovery backups           list backups
    jarvis-recovery backup [reason]   make a backup now
    jarvis-recovery restore <name>    restore a backup (a backup of the current state is made first)
    jarvis-recovery rollback          go back to the previous release and its pre-update backup
    jarvis-recovery safe-mode on|off  start without plugins and automatic routines
    jarvis-recovery reset-config      set the config aside and start from defaults
    jarvis-recovery reset-password <username>
    jarvis-recovery disable-plugins
"""

from __future__ import annotations

import argparse
import getpass
import socket
import sqlite3
import sys
import time
from pathlib import Path

from jarvis_launcher import BASE, current_release, read_state, switch_current, write_state

from . import __version__
from .paths import Paths, default_data_dir
from .updates import backup as backups


def _say(msg: str) -> None:
    print(msg, flush=True)


def _confirm(question: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _port(paths: Paths) -> int:
    try:
        import yaml

        cfg = yaml.safe_load(paths.config_file.read_text(encoding="utf-8")) or {}
        return int(cfg.get("server", {}).get("port", 8780))
    except Exception:  # noqa: BLE001 - recovery must work with a broken config
        return 8780


def jarvisd_running(paths: Paths) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", _port(paths))) == 0


def _need_stopped(paths: Paths, force: bool) -> bool:
    if jarvisd_running(paths) and not force:
        _say("JARVIS appears to be running. Stop it first (sudo systemctl stop jarvis), or pass --force.")
        return False
    return True


def cmd_status(paths: Paths, args) -> int:
    rel = paths.releases
    state = read_state(rel)
    _say(f"JARVIS OS recovery {__version__}")
    _say(f"Data directory:  {paths.data}")
    _say(f"Running now:     {'yes' if jarvisd_running(paths) else 'no'}")
    _say(f"Active release:  {current_release(rel)}")
    if state:
        _say(f"Previous:        {state.get('previous') or '-'}")
        if state.get("pending"):
            _say(f"Waiting to confirm {state.get('current')} (boot attempts: {state.get('boot_attempts', 0)})")
        if state.get("rolled_back_from"):
            _say(f"Last automatic rollback from {state['rolled_back_from']}")
        if state.get("failed_releases"):
            _say(f"Failed here, not offered again: {', '.join(state['failed_releases'])}")
    _say(f"Safe mode:       {'ON' if (paths.data / 'safe-mode').exists() else 'off'}")
    pending = paths.data / "restore-pending"
    if pending.exists():
        _say(f"Restore pending: {pending.read_text().strip()}")
    items = backups.list_backups(paths.data)
    _say(f"Backups:         {len(items)}" + (f" (newest {items[0]['name']})" if items else ""))
    return 0


def cmd_check(paths: Paths, args) -> int:
    ok = True
    if paths.database.exists():
        with sqlite3.connect(f"file:{paths.database}?mode=ro", uri=True) as conn:
            res = conn.execute("PRAGMA integrity_check").fetchone()[0]
            schema = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
        _say(f"Database:   {res} (schema {schema})")
        ok &= res == "ok"
    else:
        _say("Database:   not created yet")
    try:
        from .config import ConfigManager

        ConfigManager(paths.config_file, {})
        _say("Config:     valid")
    except Exception as exc:  # noqa: BLE001
        _say(f"Config:     INVALID ({exc}). Fix it, or run: jarvis-recovery reset-config")
        ok = False
    try:
        from .security.secrets_store import SecretStore

        names = SecretStore(paths.secrets, paths.secret_key).names()
        _say(f"Credentials: readable ({len(names)} stored)")
    except Exception as exc:  # noqa: BLE001
        _say(f"Credentials: UNREADABLE ({type(exc).__name__}). Restore a backup or re-enter sign-ins.")
        ok = False
    return 0 if ok else 1


def cmd_backups(paths: Paths, args) -> int:
    for b in backups.list_backups(paths.data):
        _say(f"{b['name']}  {b['size'] // 1024} KB  v{b.get('version') or '?'}  {b.get('reason') or ''}")
    return 0


def cmd_backup(paths: Paths, args) -> int:
    path = backups.create_backup(paths.data, " ".join(args.reason) or "recovery", __version__)
    _say(f"Backup saved: {path}")
    return 0


def cmd_restore(paths: Paths, args) -> int:
    if not _need_stopped(paths, args.force):
        return 2
    try:
        archive = backups.resolve(paths.data, args.name)
        meta = backups.read_meta(archive)
    except backups.BackupError as exc:
        _say(str(exc))
        return 1
    if not _confirm(f"Restore {archive.name} ({meta.get('created')}, version {meta.get('version')})? "
                    "The current data is backed up first.", args.yes):
        return 1
    backups.restore_backup(paths.data, archive)
    _say("Restored. Start JARVIS again (sudo systemctl start jarvisd).")
    return 0


def cmd_rollback(paths: Paths, args) -> int:
    if not _need_stopped(paths, args.force):
        return 2
    rel = paths.releases
    state = read_state(rel)
    previous, current = state.get("previous"), current_release(rel)
    if not previous:
        _say("There is no previous release recorded.")
        return 1
    if previous != BASE and not (rel / previous).is_dir():
        _say(f"Release {previous} is no longer installed.")
        return 1
    if not _confirm(f"Switch from {current} back to {previous} and restore the pre-update backup?", args.yes):
        return 1
    switch_current(rel, previous)
    if state.get("backup") and Path(state["backup"]).is_file():
        backups.restore_backup(paths.data, Path(state["backup"]))
    state.update({"current": previous, "previous": current, "pending": False, "boot_attempts": 0, "backup": None})
    state.setdefault("history", []).append({"ts": time.time(), "action": "recovery-rollback", "from": current,
                                            "to": previous})
    write_state(rel, state)
    _say(f"Now on {previous}. Start JARVIS again.")
    return 0


def cmd_safe_mode(paths: Paths, args) -> int:
    flag = paths.data / "safe-mode"
    if args.state == "on":
        flag.write_text("Plugins and automatic routines are off. Remove with: jarvis-recovery safe-mode off\n")
        _say("Safe mode is ON from the next start: no plugins, no time or event routines.")
    else:
        flag.unlink(missing_ok=True)
        _say("Safe mode is off from the next start.")
    return 0


def cmd_reset_config(paths: Paths, args) -> int:
    if not paths.config_file.exists():
        _say("There is no config file; JARVIS already uses the defaults.")
        return 0
    if not _confirm("Set the current config aside and use the defaults?", args.yes):
        return 1
    aside = paths.config_file.with_name(f"config.yaml.{time.strftime('%Y%m%d-%H%M%S')}.bak")
    paths.config_file.rename(aside)
    _say(f"Config moved to {aside.name}. JARVIS will start with defaults.")
    return 0


def cmd_reset_password(paths: Paths, args) -> int:
    from .db import Database
    from .security.audit import AuditLog
    from .security.auth import AuthError, AuthManager

    db = Database(paths.database)
    try:
        auth = AuthManager(db)
        user = next((u for u in auth.list_users() if u["username"] == args.username), None)
        if user is None:
            _say(f"No user called {args.username}.")
            return 1
        pw = getpass.getpass(f"New password for {args.username}: ")
        if pw != getpass.getpass("Repeat it: "):
            _say("The passwords don't match.")
            return 1
        try:
            auth.update_user(user["id"], password=pw)
        except AuthError as exc:
            _say(str(exc))
            return 1
        AuditLog(db).record("recovery", "user.password_reset", args.username, "ok", {"via": "jarvis-recovery"})
        _say("Password changed; that user's sessions were signed out.")
        return 0
    finally:
        db.close()


def cmd_disable_plugins(paths: Paths, args) -> int:
    with sqlite3.connect(paths.database) as conn:
        n = conn.execute("UPDATE plugins SET enabled = 0 WHERE enabled = 1").rowcount
    _say(f"Disabled {n} plugin(s).")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="jarvis-recovery", description="Repair JARVIS OS (run on the JARVIS machine)")
    p.add_argument("--data-dir", type=Path, help="data directory (default: $JARVIS_DATA_DIR or ~/.local/share/jarvis)")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    sub.add_parser("backups").set_defaults(fn=cmd_backups)
    b = sub.add_parser("backup")
    b.add_argument("reason", nargs="*")
    b.set_defaults(fn=cmd_backup)
    r = sub.add_parser("restore")
    r.add_argument("name")
    r.add_argument("--yes", action="store_true")
    r.add_argument("--force", action="store_true", help="even if JARVIS seems to be running")
    r.set_defaults(fn=cmd_restore)
    rb = sub.add_parser("rollback")
    rb.add_argument("--yes", action="store_true")
    rb.add_argument("--force", action="store_true")
    rb.set_defaults(fn=cmd_rollback)
    sm = sub.add_parser("safe-mode")
    sm.add_argument("state", choices=["on", "off"])
    sm.set_defaults(fn=cmd_safe_mode)
    rc = sub.add_parser("reset-config")
    rc.add_argument("--yes", action="store_true")
    rc.set_defaults(fn=cmd_reset_config)
    rp = sub.add_parser("reset-password")
    rp.add_argument("username")
    rp.set_defaults(fn=cmd_reset_password)
    sub.add_parser("disable-plugins").set_defaults(fn=cmd_disable_plugins)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    paths = Paths(args.data_dir.expanduser().resolve() if args.data_dir else default_data_dir())
    if not paths.data.is_dir():
        print(f"No JARVIS data at {paths.data}", file=sys.stderr)
        return 1
    return int(args.fn(paths, args) or 0)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

