"""The JARVIS terminal: a restricted command interpreter.

This is *not* a shell. Only registered commands exist; each declares the permission it needs,
arguments are parsed with ``shlex`` and never reach a system shell, and output is redacted.
Both the ``jarvis`` CLI and the dashboard terminal call ``POST /api/v1/terminal/exec``, so
there is exactly one implementation of every command.

Subsystems register their own commands (``runtime.terminal.register(...)``) so new features
appear in the terminal without editing this file.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import shlex
import socket
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from collections.abc import Awaitable, Callable

import yaml

from .security.auth import Principal
from .security.redact import redact

if TYPE_CHECKING:  # pragma: no cover
    from .runtime import JarvisRuntime


@dataclass
class CommandResult:
    data: Any = None
    text: str | None = None
    ok: bool = True


Handler = Callable[["JarvisRuntime", Principal, list[str], dict[str, str]], Awaitable[CommandResult] | CommandResult]


@dataclass
class Command:
    name: str
    summary: str
    handler: Handler
    permission: str = "terminal.use"
    usage: str = ""
    details: str = ""
    category: str = "general"
    examples: list[str] = field(default_factory=list)


class TerminalError(Exception):
    pass


def _parse(tokens: list[str]) -> tuple[list[str], dict[str, str]]:
    args: list[str] = []
    opts: dict[str, str] = {}
    for t in tokens:
        if t.startswith("--") and len(t) > 2:
            k, _, v = t[2:].partition("=")
            opts[k] = v if v else "true"
        else:
            args.append(t)
    return args, opts


def format_output(result: CommandResult, fmt: str = "text") -> str:
    data = redact(result.data)
    if fmt == "json":
        return json.dumps(data, indent=2, default=str)
    if fmt == "yaml":
        return yaml.safe_dump(json.loads(json.dumps(data, default=str)), sort_keys=False, allow_unicode=True)
    if result.text is not None:
        return redact(result.text)
    return _to_text(data)


def _to_text(data: Any) -> str:
    if data is None:
        return "OK"
    if isinstance(data, str):
        return data
    if isinstance(data, list):
        if not data:
            return "(none)"
        if all(isinstance(r, dict) for r in data):
            return _table(data)
        return "\n".join(str(x) for x in data)
    if isinstance(data, dict):
        width = max((len(str(k)) for k in data), default=0)
        lines = []
        for k, v in data.items():
            if isinstance(v, (dict, list)):
                v = json.dumps(v, default=str)
                if len(v) > 100:
                    v = v[:97] + "..."
            lines.append(f"{str(k).ljust(width)}  {v}")
        return "\n".join(lines)
    return str(data)


def _table(rows: list[dict]) -> str:
    cols: list[str] = []
    for r in rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    cols = cols[:8]

    def cell(v: Any) -> str:
        s = json.dumps(v, default=str) if isinstance(v, (dict, list)) else ("" if v is None else str(v))
        return s if len(s) <= 40 else s[:37] + "..."

    widths = {c: max(len(c), *(len(cell(r.get(c))) for r in rows)) for c in cols}
    head = "  ".join(c.upper().ljust(widths[c]) for c in cols)
    sep = "  ".join("-" * widths[c] for c in cols)
    body = ["  ".join(cell(r.get(c)).ljust(widths[c]) for c in cols) for r in rows]
    return "\n".join([head, sep, *body])


class Terminal:
    def __init__(self, rt: "JarvisRuntime"):
        self.rt = rt
        self.commands: dict[str, Command] = {}
        _register_core(self)

    def register(self, command: Command) -> None:
        self.commands[command.name] = command

    def resolve(self, tokens: list[str]) -> tuple[Command, list[str]]:
        if tokens and tokens[0].lower() == "jarvis":
            tokens = tokens[1:]
        if not tokens:
            tokens = ["help"]
        lowered = [t.lower() for t in tokens]
        for n in range(min(3, len(tokens)), 0, -1):
            name = " ".join(lowered[:n])
            if name in self.commands:
                return self.commands[name], tokens[n:]
        suggestions = self.complete(" ".join(lowered[:2]))[:5] or self.complete(lowered[0])[:5]
        hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else " Type 'help' for a list."
        raise TerminalError(f"Unknown command '{' '.join(tokens[:2])}'.{hint}")

    def complete(self, prefix: str) -> list[str]:
        p = prefix.lower().removeprefix("jarvis ").strip()
        return sorted(n for n in self.commands if n.startswith(p))

    def visible_commands(self, principal: Principal) -> list[Command]:
        return [c for c in sorted(self.commands.values(), key=lambda c: (c.category, c.name))
                if principal.can(c.permission)]

    async def execute(self, line: str, principal: Principal, fmt: str = "text") -> dict[str, Any]:
        started = time.perf_counter()
        try:
            tokens = shlex.split(line)
        except ValueError as exc:
            return {"ok": False, "output": f"Could not parse command: {exc}", "command": None}
        try:
            cmd, rest = self.resolve(tokens)
        except TerminalError as exc:
            return {"ok": False, "output": str(exc), "command": None}
        if not principal.can(cmd.permission):
            self.rt.audit.record(principal.username, "terminal.denied", cmd.name, "denied")
            return {"ok": False, "output": f"Permission denied: '{cmd.name}' needs '{cmd.permission}'.",
                    "command": cmd.name}
        args, opts = _parse(rest)
        fmt = opts.pop("format", fmt)
        if cmd.permission == "terminal.admin" or cmd.permission.endswith(".manage") or cmd.permission == "system.admin":
            self.rt.audit.record(principal.username, "terminal.exec", cmd.name, details={"args": args, "opts": opts})
        try:
            res = cmd.handler(self.rt, principal, args, opts)
            if inspect.isawaitable(res):
                res = await asyncio.wait_for(res, timeout=120)
        except TerminalError as exc:
            return {"ok": False, "output": str(exc), "command": cmd.name}
        except TimeoutError:
            return {"ok": False, "output": "Command timed out.", "command": cmd.name}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "output": f"Error: {type(exc).__name__}: {exc}", "command": cmd.name}
        return {"ok": res.ok, "output": format_output(res, fmt), "command": cmd.name,
                "data": redact(res.data) if fmt == "json" else None,
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1)}


# ============================================================================ core commands
def _need(args: list[str], n: int, usage: str) -> None:
    if len(args) < n:
        raise TerminalError(f"Usage: {usage}")


def _register_core(t: Terminal) -> None:
    def help_cmd(rt, p, args, opts):
        if args:
            q = " ".join(args).lower()
            exact = t.commands.get(q)
            if exact and p.can(exact.permission):
                lines = [f"{exact.name} — {exact.summary}"]
                if exact.usage:
                    lines.append(f"Usage: {exact.usage}")
                if exact.details:
                    lines.append(exact.details)
                for ex in exact.examples:
                    lines.append(f"  e.g. {ex}")
                lines.append(f"Permission: {exact.permission}")
                return CommandResult({"name": exact.name, "summary": exact.summary}, "\n".join(lines))
            hits = [c for c in t.visible_commands(p) if q in c.name or q in c.summary.lower() or q in c.details.lower()]
            return CommandResult([{"command": c.name, "summary": c.summary} for c in hits],
                                 _table([{"command": c.name, "summary": c.summary} for c in hits])
                                 if hits else f"No commands match '{q}'.")
        rows, last = [], None
        lines = ["JARVIS terminal — commands you can use (type 'help <command>' for details):", ""]
        for c in t.visible_commands(p):
            if c.category != last:
                lines.append(f"[{c.category}]")
                last = c.category
            lines.append(f"  {c.name.ljust(26)} {c.summary}")
            rows.append({"command": c.name, "summary": c.summary, "category": c.category})
        lines += ["", "Options: --format=text|json|yaml"]
        return CommandResult(rows, "\n".join(lines))

    t.register(Command("help", "Show commands, or search them: help <text>", help_cmd, usage="help [command|search]",
                       category="general"))

    t.register(Command("version", "Show the JARVIS OS version",
                       lambda rt, p, a, o: CommandResult({"product": "JARVIS OS", "version": rt.version},
                                                         f"JARVIS OS v{rt.version}"), category="general"))

    async def status_cmd(rt, p, a, o):
        info = rt.system_info()
        services = await rt.supervisor.status()
        bad = [s["name"] for s in services if s["state"] not in ("running", "finished")]
        mem = info["memory"]
        text = "\n".join([
            f"JARVIS OS v{info['version']} on {info['host']} — up {_dur(info['uptime_seconds'])}",
            f"CPU {info['cpu_percent']}% of {info['cpu_count']} cores · RAM {mem['percent']}% · "
            f"disk {info['disk']['percent']}% · jarvisd RSS {_mb(info['process_memory_rss'])}",
            f"Services: {len(services)} ({'all healthy' if not bad else 'problems: ' + ', '.join(bad)})",
        ])
        for ext in rt.extensions.values():
            fn = getattr(ext, "status_line", None)
            if fn:
                try:
                    text += "\n" + fn()
                except Exception:  # noqa: BLE001
                    pass
        return CommandResult(info | {"services": services}, text)

    t.register(Command("status", "Overall system status", status_cmd, permission="system.read", category="system"))

    async def services_list(rt, p, a, o):
        return CommandResult([{k: s[k] for k in ("name", "state", "restarts", "uptime_seconds", "last_error")}
                              for s in await rt.supervisor.status()])

    t.register(Command("services list", "List internal services and their state", services_list,
                       permission="system.read", category="system"))

    async def services_restart(rt, p, args, o):
        _need(args, 1, "services restart <name>")
        try:
            await rt.supervisor.restart(args[0])
        except KeyError as exc:
            raise TerminalError(f"No service named '{args[0]}'.") from exc
        return CommandResult({"restarted": args[0]}, f"Restarted {args[0]}.")

    t.register(Command("services restart", "Restart an internal service", services_restart,
                       permission="system.admin", usage="services restart <name>", category="system"))

    def logs_cmd(rt, p, args, opts):
        rows = rt.logs.query(opts.get("level"), opts.get("source"), " ".join(args) or None,
                             int(opts.get("limit", 30)))
        text = "\n".join(f"{r['time']} {r['level']:<7} {r['source']}: {r['message']}" for r in rows) or "(no log lines)"
        return CommandResult(rows, text)

    t.register(Command("logs", "Show recent log lines", logs_cmd, permission="logs.read",
                       usage="logs [search] [--level=WARNING] [--source=jarvis.voice] [--limit=30]",
                       category="system"))

    t.register(Command("audit", "Show the security audit trail",
                       lambda rt, p, a, o: CommandResult([
                           {k: r[k] for k in ("ts", "actor", "action", "target", "result")}
                           for r in rt.audit.query(int(o.get("limit", 30)))]),
                       permission="logs.read", category="system"))

    def config_show(rt, p, args, o):
        data = rt.config.model_dump(mode="json")
        if args:
            from .config import get_dotted

            try:
                data = get_dotted(data, args[0])
            except (KeyError, TypeError) as exc:
                raise TerminalError(f"Unknown setting '{args[0]}'.") from exc
        return CommandResult(data, yaml.safe_dump(data, sort_keys=False) if isinstance(data, (dict, list)) else str(data))

    t.register(Command("config show", "Show configuration (optionally one section)", config_show,
                       permission="config.read", usage="config show [section.key]", category="system"))

    def config_set(rt, p, args, o):
        _need(args, 2, "config set <section.key> <value>")
        from .config import ConfigError, is_sensitive_setting

        if is_sensitive_setting(args[0]):
            raise TerminalError(f"'{args[0]}' is a security setting. Change it in the Control Centre (Settings), "
                                "which asks for your password or PIN.")

        raw = " ".join(args[1:])
        # YAML would read "#00ff88" as a comment (an empty value); a value starting with # is text.
        value = raw if raw.lstrip().startswith("#") else yaml.safe_load(raw)
        try:
            rt.config_manager.update(args[0], value)
        except ConfigError as exc:
            raise TerminalError(str(exc).splitlines()[0]) from exc
        rt.audit.record(p.username, "config.update", args[0], details={"value": value})
        return CommandResult({"path": args[0], "value": value}, f"{args[0]} = {value!r}")

    t.register(Command("config set", "Change a setting", config_set, permission="terminal.admin",
                       usage="config set <section.key> <value>", examples=["config set voice.wake.threshold 0.6"],
                       category="system"))

    def tasks_list(rt, p, a, o):
        rows = rt.tasks.list(active_only="all" not in o)
        return CommandResult([{k: r.get(k) for k in ("id", "title", "status", "progress", "message")} for r in rows])

    t.register(Command("tasks list", "List running background tasks (--all for history)", tasks_list,
                       permission="tasks.use", category="tasks"))

    async def tasks_cancel(rt, p, args, o):
        _need(args, 1, "tasks cancel <id>")
        ok = await rt.tasks.cancel(args[0])
        return CommandResult({"cancelled": ok}, "Cancelled." if ok else "That task is not running.", ok=ok)

    t.register(Command("tasks cancel", "Cancel a background task", tasks_cancel, permission="tasks.use",
                       usage="tasks cancel <id>", category="tasks"))

    def users_list(rt, p, a, o):
        return CommandResult(rt.auth.list_users())

    t.register(Command("users list", "List household users", users_list, permission="users.manage", category="security"))

    def approvals_list(rt, p, a, o):
        return CommandResult(rt.approvals.pending())

    t.register(Command("approvals list", "List actions waiting for approval", approvals_list,
                       permission="system.read", category="security"))

    def network_status(rt, p, a, o):
        import psutil

        host = socket.gethostname()
        addrs = []
        for name, items in psutil.net_if_addrs().items():
            for it in items:
                if it.family == socket.AF_INET and not it.address.startswith("127."):
                    addrs.append({"interface": name, "address": it.address})
        cfg = rt.config.server
        port = getattr(rt, "listen_port", None) or cfg.port
        data = {"hostname": host, "addresses": addrs, "port": port,
                "mdns_name": f"{cfg.hostname}.local" if cfg.mdns else None,
                "dashboard": [f"http://{x['address']}:{port}/" for x in addrs] or [f"http://localhost:{port}/"],
                "allow_networks": cfg.allow_networks}
        internet = _internet_ok()
        data["internet"] = internet
        text = "\n".join([f"Host {host}, port {port}" + (f", mDNS {cfg.hostname}.local" if cfg.mdns else ""),
                          *(f"  {x['interface']}: {x['address']}" for x in addrs),
                          f"Internet: {'reachable' if internet else 'NOT reachable'}"])
        return CommandResult(data, text)

    t.register(Command("network status", "Show addresses, dashboard URLs and internet reachability", network_status,
                       permission="system.read", category="system"))

    async def diagnostics(rt, p, a, o):
        checks: list[dict[str, Any]] = []

        def add(name: str, ok: bool, detail: str = "") -> None:
            checks.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})

        add("database", rt.db.scalar("PRAGMA integrity_check") == "ok", f"schema v{rt.db.schema_version()}")
        try:
            rt.secrets.names()
            add("secret store", True, "decrypts")
        except Exception as exc:  # noqa: BLE001
            add("secret store", False, str(exc))
        add("internet", _internet_ok(), "DNS + TCP 443 to a public resolver")
        for s in await rt.supervisor.status():
            add(f"service {s['name']}", s["state"] in ("running", "finished"), s["state"])
        for name, ext in rt.extensions.items():
            fn = getattr(ext, "diagnostics", None)
            if fn:
                try:
                    res = fn()
                    res = await res if inspect.isawaitable(res) else res
                    for c in res:
                        add(c["check"], c["ok"], c.get("detail", ""))
                except Exception as exc:  # noqa: BLE001
                    add(name, False, str(exc))
        failed = sum(1 for c in checks if c["result"] == "FAIL")
        return CommandResult(checks, _table(checks) + f"\n\n{len(checks) - failed}/{len(checks)} checks passed.",
                             ok=failed == 0)

    t.register(Command("diagnostics", "Run health checks across the system", diagnostics,
                       permission="system.read", category="system"))


def _internet_ok() -> bool:
    try:
        with socket.create_connection(("1.1.1.1", 443), timeout=2):
            return True
    except OSError:
        return False


def _dur(seconds: int | float) -> str:
    seconds = int(seconds)
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    if d:
        return f"{d}d {h}h {m}m"
    if h:
        return f"{h}h {m}m"
    return f"{m}m {s}s"


def _mb(n: int) -> str:
    return f"{n / 1_048_576:.0f} MB"
