"""Registers the update manager, its services and terminal commands."""

from __future__ import annotations

from ..terminal import Command, CommandResult, TerminalError
from .manager import UpdateCheckService, UpdateError, UpdateHealthService, UpdateManager


def _register_commands(rt) -> None:
    def update_status(rt, p, a, o):
        s = rt.updates.status()
        text = (f"JARVIS OS {s['version']} (release: {s['running_release']}, deployment: {s['deployment']})\n"
                f"Channel {s['channel']}, source {s['source'] or 'not set'}, "
                f"{len(s['trusted_keys'])} trusted signing key(s)")
        if s["state"].get("pending"):
            text += f"\nRelease {s['state'].get('current')} is waiting to be confirmed healthy."
        return CommandResult(s, text)

    async def update_check(rt, p, a, o):
        try:
            res = await rt.updates.check()
        except UpdateError as exc:
            raise TerminalError(str(exc)) from exc
        text = (f"JARVIS OS {res['latest']['version']} is available." if res["available"]
                else f"You're up to date ({res['current']}).")
        return CommandResult(res, text)

    def update_install(rt, p, args, o):
        if not args:
            raise TerminalError("usage: update install <version>")
        try:
            a = rt.updates.request_install(args[0], p.username)
        except UpdateError as exc:
            raise TerminalError(str(exc)) from exc
        return CommandResult(a.public(), f"Approval {a.id} requested. Approve it in the Control Centre "
                                         "(Approvals) with your password or PIN.")

    def update_rollback(rt, p, a, o):
        try:
            ap = rt.updates.request_rollback(p.username)
        except UpdateError as exc:
            raise TerminalError(str(exc)) from exc
        return CommandResult(ap.public(), f"Approval {ap.id} requested. Approve it in the Control Centre.")

    async def backup_create(rt, p, args, o):
        path = await rt.updates.create_backup(" ".join(args) or "manual")
        rt.audit.record(p.username, "backup.create", path.name, "ok")
        return CommandResult({"name": path.name}, f"Backup saved: {path.name}")

    def backup_list(rt, p, a, o):
        from .backup import list_backups

        return CommandResult(list_backups(rt.paths.data))

    t = rt.terminal
    t.register(Command("update status", "Show the version, release and update settings", update_status,
                       permission="updates.read", category="updates"))
    t.register(Command("update check", "Look for a newer JARVIS version", update_check,
                       permission="updates.read", category="updates"))
    t.register(Command("update install", "Request an update install (needs approval)", update_install,
                       permission="updates.manage", usage="update install <version>", category="updates"))
    t.register(Command("update rollback", "Request a rollback to the previous release (needs approval)",
                       update_rollback, permission="updates.manage", category="updates"))
    t.register(Command("backup create", "Back up the database, settings and credentials", backup_create,
                       permission="updates.manage", usage="backup create [reason]", category="updates"))
    t.register(Command("backup list", "List backups", backup_list, permission="updates.read", category="updates"))


def setup(rt) -> None:
    rt.updates = UpdateManager(rt)
    rt.extensions["updates"] = rt.updates
    rt.supervisor.add(UpdateHealthService(rt.updates))
    if rt.enable_network_services:
        rt.supervisor.add(UpdateCheckService(rt.updates))
    if getattr(rt, "terminal", None) is not None:
        _register_commands(rt)
