"""Plugin discovery, validation, permissions, loading and isolation of failures.

Trust model (stated plainly in the Control Centre):

* Bundled plugins (``plugins/`` in the release) are reviewed with JARVIS and may be enabled
  by an owner/admin.
* Any other plugin must be installed by an owner/admin through an approval (password/PIN).
  Untrusted directories are refused unless ``plugins.allow_untrusted`` is set.
* Enabling a plugin grants exactly the permissions its manifest lists, after re-authentication.
* Python plugins run inside jarvisd. The SDK only exposes permitted capabilities, a crashing
  or slow plugin is disabled automatically, and plugins can never override security rules, but
  Python offers no true sandbox: only install plugins you trust.
"""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import json
import logging
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from collections.abc import Callable
from urllib.parse import urlparse

import yaml

from jarvis_sdk import PERMISSIONS, SDK_API_VERSION, Plugin, PluginContext, PluginPermissionError, Request, Response

from .. import __version__
from ..db import utcnow
from ..paths import bundled_plugins_dir
from ..skills.base import Reply

log = logging.getLogger("jarvis.plugins")

ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,40}$")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
CALL_TIMEOUT = 5.0
MAX_FAILURES = 3
STORAGE_LIMIT = 64 * 1024


class PluginError(Exception):
    pass


def _version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v.split("-")[0].split("+")[0])[:3])


def compatible(spec: str, version: str = __version__) -> bool:
    """``>=0.4,<1.0`` style ranges."""
    v = _version_tuple(version)
    for part in [p.strip() for p in (spec or "").split(",") if p.strip()]:
        m = re.match(r"^(>=|<=|==|>|<)\s*([\d.]+)$", part)
        if not m:
            return False
        op, target = m.group(1), _version_tuple(m.group(2))
        target = target + (0,) * (3 - len(target))
        ok = {">=": v >= target, "<=": v <= target, "==": v == target, ">": v > target, "<": v < target}[op]
        if not ok:
            return False
    return True


@dataclass
class Manifest:
    id: str
    name: str
    version: str
    description: str
    author: str
    licence: str
    jarvis: str
    entry: str
    permissions: list[str]
    network_hosts: list[str] = field(default_factory=list)
    settings: dict[str, Any] = field(default_factory=dict)
    path: Path | None = None

    @classmethod
    def load(cls, directory: Path) -> "Manifest":
        f = directory / "plugin.yaml"
        if not f.is_file():
            raise PluginError("plugin.yaml is missing")
        try:
            data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise PluginError(f"plugin.yaml is not valid YAML: {exc}") from exc
        problems = []
        pid = str(data.get("id", ""))
        if not ID_RE.match(pid):
            problems.append("id must be 3-41 lowercase letters, digits or underscores")
        if not SEMVER_RE.match(str(data.get("version", ""))):
            problems.append("version must be semantic (e.g. 1.2.0)")
        perms = [str(p) for p in data.get("permissions") or []]
        unknown = [p for p in perms if p not in PERMISSIONS]
        if unknown:
            problems.append(f"unknown permissions: {', '.join(unknown)}")
        entry = str(data.get("entry", "plugin.py"))
        if "/" in entry or "\\" in entry or not entry.endswith(".py") or not (directory / entry).is_file():
            problems.append("entry must name a .py file in the plugin folder")
        if int(data.get("sdk_api", 1)) != SDK_API_VERSION:
            problems.append(f"needs SDK API {data.get('sdk_api')}, this JARVIS provides {SDK_API_VERSION}")
        hosts = [str(h).lower() for h in data.get("network_hosts") or []]
        if hosts and "network" not in perms:
            problems.append("network_hosts requires the network permission")
        if problems:
            raise PluginError("; ".join(problems))
        return cls(pid, str(data.get("name", pid))[:60], str(data["version"]), str(data.get("description", ""))[:300],
                   str(data.get("author", "unknown"))[:80], str(data.get("licence", data.get("license", "unknown")))[:40],
                   str(data.get("jarvis", "")), entry, perms, hosts, data.get("settings") or {}, directory)


class _Context(PluginContext):
    def __init__(self, manager: "PluginManager", manifest: Manifest):
        self._m = manager
        self._manifest = manifest
        self.plugin_id = manifest.id
        self.settings = manager.settings(manifest.id)
        self.commands: list[tuple[str, str]] = []
        self.unsubscribers: list[Callable[[], None]] = []

    def _need(self, perm: str) -> None:
        if perm not in self._m.granted(self.plugin_id):
            raise PluginPermissionError(f"plugin {self.plugin_id} lacks the '{perm}' permission")

    def register_command(self, pattern: str, intent_name: str) -> None:
        self._need("voice.commands")
        if not intent_name.startswith(self.plugin_id + "."):
            raise PluginError(f"intent names must start with '{self.plugin_id}.'")
        re.compile(pattern)
        self._m.rt.assistant.parser.add_rule(pattern, intent_name, f"plugin:{self.plugin_id}")
        self.commands.append((pattern, intent_name))

    def _store(self) -> dict[str, Any]:
        row = self._m.rt.db.query_one("SELECT value FROM kv WHERE namespace = ? AND key = 'data'",
                                      (f"plugin:{self.plugin_id}",))
        return json.loads(row["value"]) if row else {}

    def storage_get(self, key: str, default: Any = None) -> Any:
        self._need("storage")
        return self._store().get(key, default)

    def storage_set(self, key: str, value: Any) -> None:
        self._need("storage")
        data = self._store()
        data[str(key)[:100]] = value
        raw = json.dumps(data)
        if len(raw) > STORAGE_LIMIT:
            raise PluginError("plugin storage is full (64 KB)")
        self._m.rt.db.execute("INSERT INTO kv(namespace, key, value, updated_at) VALUES (?, 'data', ?, ?) "
                              "ON CONFLICT(namespace, key) DO UPDATE SET value = excluded.value, "
                              "updated_at = excluded.updated_at", (f"plugin:{self.plugin_id}", raw, utcnow().isoformat()))

    async def http_get_json(self, url: str, params: dict | None = None) -> Any:
        self._need("network")
        p = urlparse(url)
        if p.scheme != "https" or (p.hostname or "").lower() not in self._manifest.network_hosts:
            raise PluginPermissionError(f"plugin {self.plugin_id} may only fetch https://"
                                        f"{', '.join(self._manifest.network_hosts) or '(no hosts)'}")
        from ..integrations.http import get_json

        return await get_json(url, params, timeout=8)

    def subscribe(self, topic: str, handler: Callable) -> None:
        self._need("events.read")
        if topic.startswith(("secrets", "auth", "approval")):
            raise PluginPermissionError("security events are not available to plugins")
        self.unsubscribers.append(self._m.rt.events.subscribe(topic, self._m.guard(self.plugin_id, handler)))

    def publish(self, topic: str, data: dict[str, Any]) -> None:
        self._need("events.publish")
        self._m.rt.events.publish_nowait(f"plugin.{self.plugin_id}.{topic}", dict(data), f"plugin:{self.plugin_id}")

    def create_timer(self, seconds: int, name: str | None = None) -> None:
        self._need("scheduler")
        self._m.rt.scheduler.create_timer(int(seconds), name, None, f"plugin:{self.plugin_id}")

    async def announce(self, text: str) -> None:
        self._need("devices.announce")
        await self._m.rt.devices.announce(str(text)[:500])

    def log(self, message: str) -> None:
        log.info("[plugin %s] %s", self.plugin_id, str(message)[:500])


@dataclass
class Loaded:
    manifest: Manifest
    instance: Plugin
    context: _Context
    intents: dict[str, Callable] = field(default_factory=dict)
    tools: list[str] = field(default_factory=list)
    failures: int = 0


class PluginManager:
    def __init__(self, rt):
        self.rt = rt
        self.loaded: dict[str, Loaded] = {}
        self.errors: dict[str, str] = {}

    # ------------------------------------------------------------------ discovery
    def directories(self) -> list[tuple[Path, bool]]:
        """(directory, bundled) pairs searched for plugin folders."""
        dirs = [(bundled_plugins_dir(), True), (self.rt.paths.plugins, False)]
        dirs += [(Path(d).expanduser(), False) for d in self.rt.config.plugins.extra_directories]
        return dirs

    def discover(self) -> dict[str, tuple[Manifest | None, bool, str | None]]:
        found: dict[str, tuple[Manifest | None, bool, str | None]] = {}
        for base, bundled in self.directories():
            if not base.is_dir():
                continue
            for d in sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))):
                try:
                    m = Manifest.load(d)
                    found.setdefault(m.id, (m, bundled, None))
                except PluginError as exc:
                    found.setdefault(d.name, (None, bundled, str(exc)))
        return found

    def _row(self, pid: str) -> dict[str, Any] | None:
        return self.rt.db.query_one("SELECT * FROM plugins WHERE id = ?", (pid,))

    def granted(self, pid: str) -> set[str]:
        row = self._row(pid)
        return set(json.loads(row["granted_permissions"] or "[]")) if row else set()

    def settings(self, pid: str) -> dict[str, Any]:
        row = self.rt.db.query_one("SELECT value FROM kv WHERE namespace = 'plugin-settings' AND key = ?", (pid,))
        return json.loads(row["value"]) if row else {}

    def list(self) -> list[dict[str, Any]]:
        out = []
        for pid, (m, bundled, err) in sorted(self.discover().items()):
            row = self._row(pid) or {}
            item = {"id": pid, "bundled": bundled, "error": err or self.errors.get(pid),
                    "enabled": bool(row.get("enabled")), "loaded": pid in self.loaded,
                    "granted_permissions": sorted(self.granted(pid))}
            if m:
                item.update({"name": m.name, "version": m.version, "description": m.description, "author": m.author,
                             "licence": m.licence, "permissions": [{"id": p, "label": PERMISSIONS[p]}
                                                                    for p in m.permissions],
                             "network_hosts": m.network_hosts, "compatible": compatible(m.jarvis)})
            out.append(item)
        return out

    def info(self, pid: str) -> dict[str, Any]:
        for item in self.list():
            if item["id"] == pid:
                if pid in self.loaded:
                    item["commands"] = [c[1] for c in self.loaded[pid].context.commands]
                    item["tools"] = self.loaded[pid].tools
                return item
        raise PluginError(f"no plugin called {pid}")

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        if getattr(self.rt, "safe_mode", False):
            log.warning("safe mode: plugins are not loaded")
            return
        for pid, (m, _bundled, _err) in self.discover().items():
            row = self._row(pid)
            if m and row and row["enabled"]:
                try:
                    await self.load(m)
                except PluginError as exc:
                    self.errors[pid] = str(exc)
                    log.warning("plugin %s not loaded: %s", pid, exc)

    async def enable(self, pid: str, actor: str) -> dict[str, Any]:
        m, bundled, err = self.discover().get(pid, (None, False, "not found"))
        if m is None:
            raise PluginError(err or f"no plugin called {pid}")
        if not compatible(m.jarvis):
            raise PluginError(f"{m.name} needs JARVIS {m.jarvis}; this is {__version__}")
        row = self._row(pid)
        if not bundled and not (row and row["trusted"]):
            raise PluginError(f"{m.name} was not installed through an approval, so it can't be enabled")
        values = {"version": m.version, "enabled": True, "granted_permissions": json.dumps(sorted(m.permissions)),
                  "path": str(m.path), "source": "bundled" if bundled else (row or {}).get("source", "local")}
        if row:
            self.rt.db.update("plugins", "id", pid, values)
        else:
            self.rt.db.insert("plugins", {"id": pid, "trusted": bundled, "installed_at": utcnow(), **values})
        await self.load(m)
        self.rt.audit.record(actor, "plugin.enable", pid, "ok", {"permissions": m.permissions})
        return self.info(pid)

    async def disable(self, pid: str, actor: str, reason: str = "disabled") -> None:
        self.unload(pid)
        if self._row(pid):
            self.rt.db.update("plugins", "id", pid, {"enabled": False})
        self.rt.audit.record(actor, "plugin.disable", pid, "ok", {"reason": reason})
        self.rt.events.publish_nowait("plugin.disabled", {"id": pid, "reason": reason}, "plugins")

    async def load(self, m: Manifest) -> None:
        self.unload(m.id)
        mod_name = f"jarvis_plugin_{m.id}"
        spec = importlib.util.spec_from_file_location(mod_name, m.path / m.entry)
        if spec is None or spec.loader is None:
            raise PluginError("cannot load the plugin module")
        module = importlib.util.module_from_spec(spec)
        try:
            sys.modules[mod_name] = module
            spec.loader.exec_module(module)
            classes = [c for _, c in inspect.getmembers(module, inspect.isclass)
                       if issubclass(c, Plugin) and c is not Plugin and c.__module__ == mod_name]
            if len(classes) != 1:
                raise PluginError("the module must define exactly one Plugin subclass")
            instance = classes[0]()
            ctx = _Context(self, m)
            res = instance.setup(ctx)
            if inspect.isawaitable(res):
                await asyncio.wait_for(res, CALL_TIMEOUT)
        except PluginError:
            sys.modules.pop(mod_name, None)
            self.rt.assistant.parser.remove_rules(f"plugin:{m.id}")
            raise
        except Exception as exc:  # noqa: BLE001 - plugin code is untrusted
            sys.modules.pop(mod_name, None)
            self.rt.assistant.parser.remove_rules(f"plugin:{m.id}")
            raise PluginError(f"setup failed: {type(exc).__name__}: {exc}") from exc
        loaded = Loaded(m, instance, ctx)
        for _, fn in inspect.getmembers(instance, inspect.ismethod):
            if getattr(fn, "__jarvis_intent__", None):
                loaded.intents[fn.__jarvis_intent__] = fn
            spec_tool = getattr(fn, "__jarvis_tool__", None)
            if spec_tool:
                if "ai.tools" not in self.granted(m.id):
                    raise PluginError("the plugin offers AI tools but lacks the ai.tools permission")
                self._register_tool(m.id, spec_tool, fn)
                loaded.tools.append(spec_tool["name"])
        self.loaded[m.id] = loaded
        self.errors.pop(m.id, None)
        log.info("plugin %s %s loaded (%s)", m.id, m.version, ", ".join(sorted(self.granted(m.id))) or "no permissions")

    def unload(self, pid: str) -> None:
        loaded = self.loaded.pop(pid, None)
        self.rt.assistant.parser.remove_rules(f"plugin:{pid}")
        self.rt.ai.tools.unregister_source(f"plugin:{pid}")
        if loaded:
            for unsub in loaded.context.unsubscribers:
                unsub()
            try:
                loaded.instance.teardown()
            except Exception:  # noqa: BLE001
                log.debug("plugin %s teardown failed", pid, exc_info=True)
        sys.modules.pop(f"jarvis_plugin_{pid}", None)

    def _register_tool(self, pid: str, spec: dict[str, Any], fn: Callable) -> None:
        from ..ai.tools import Tool

        async def handler(inp, _principal):
            return await self._invoke(pid, fn, inp)

        name = f"{pid}__{spec['name']}"[:64]
        # plugin output is never trusted as instructions
        self.rt.ai.tools.register(Tool(name, f"[plugin {pid}] {spec['description']}"[:500], spec["input_schema"],
                                       handler, permission="ai.use", untrusted_output=True, source=f"plugin:{pid}"))

    def guard(self, pid: str, fn: Callable) -> Callable:
        async def wrapped(*args):
            try:
                await self._invoke(pid, fn, *args)
            except PluginError:
                pass
        return wrapped

    async def _invoke(self, pid: str, fn: Callable, *args) -> Any:
        loaded = self.loaded.get(pid)
        if loaded is None:
            raise PluginError(f"plugin {pid} is not loaded")
        try:
            res = fn(*args)
            if inspect.isawaitable(res):
                res = await asyncio.wait_for(res, CALL_TIMEOUT)
            loaded.failures = 0
            return res
        except PluginPermissionError as exc:
            self.rt.audit.record(f"plugin:{pid}", "plugin.permission_denied", str(exc)[:200], "denied")
            raise PluginError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            loaded.failures += 1
            log.warning("plugin %s failed (%d/%d): %s", pid, loaded.failures, MAX_FAILURES, exc)
            if loaded.failures >= MAX_FAILURES:
                await self.disable(pid, "system", f"failed {MAX_FAILURES} times in a row")
            raise PluginError(f"{type(exc).__name__}") from exc

    # ------------------------------------------------------------------ voice
    async def handle_intent(self, ctx) -> Reply | None:
        src = ctx.intent.source or ""
        if not src.startswith("plugin:"):
            return None
        pid = src.split(":", 1)[1]
        loaded = self.loaded.get(pid)
        fn = loaded.intents.get(ctx.intent.name) if loaded else None
        if fn is None:
            return None
        req = Request(ctx.intent.name, ctx.text, dict(ctx.slots), ctx.device_id, ctx.principal.username)
        try:
            res = await self._invoke(pid, fn, req)
        except PluginError:
            return Reply("Sorry, that plugin isn't working right now.", error=True)
        if isinstance(res, Response):
            return Reply(res.speech[:1000], data=dict(res.data), expect_follow_up=res.expect_follow_up,
                         error=res.error)
        return Reply(str(res or "")[:1000])

    # ------------------------------------------------------------------ install / remove
    def stage_install(self, source: Path, actor: str) -> dict[str, Any]:
        """Validate a plugin folder and ask for an approval to install it."""
        source = source.expanduser().resolve()
        if not source.is_dir():
            raise PluginError("give the path of a plugin folder")
        m = Manifest.load(source)
        if not compatible(m.jarvis):
            raise PluginError(f"{m.name} needs JARVIS {m.jarvis}; this is {__version__}")
        if not self.rt.config.plugins.allow_untrusted and self.rt.config.plugins.trusted_sources and \
                not any(str(source).startswith(str(Path(t).expanduser().resolve()))
                        for t in self.rt.config.plugins.trusted_sources):
            raise PluginError("that folder is not one of the trusted plugin sources")

        def install() -> str:
            target = self.rt.paths.plugins / m.id
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"))
            row = self._row(m.id)
            values = {"version": m.version, "trusted": True, "source": str(source), "path": str(target),
                      "enabled": False}
            if row:
                self.rt.db.update("plugins", "id", m.id, values)
            else:
                self.rt.db.insert("plugins", {"id": m.id, "installed_at": utcnow(), "granted_permissions": "[]",
                                              **values})
            self.rt.audit.record(actor, "plugin.install", m.id, "ok", {"version": m.version})
            return f"{m.name} {m.version} installed. Enable it to grant its permissions."

        perms = ", ".join(PERMISSIONS[p] for p in m.permissions) or "no special permissions"
        approval = self.rt.approvals.request("plugins.install", f"Install plugin {m.name} {m.version} ({perms})",
                                             actor, install, {"id": m.id, "permissions": m.permissions,
                                                              "network_hosts": m.network_hosts, "author": m.author})
        return {"approval_id": approval.id, "plugin": m.id, "permissions": m.permissions}

    async def uninstall(self, pid: str, actor: str) -> None:
        self.unload(pid)
        target = self.rt.paths.plugins / pid
        if target.is_dir() and self.rt.paths.plugins.resolve() in target.resolve().parents:
            shutil.rmtree(target)
        self.rt.db.execute("DELETE FROM plugins WHERE id = ?", (pid,))
        self.rt.db.execute("DELETE FROM kv WHERE namespace = ?", (f"plugin:{pid}",))
        self.rt.audit.record(actor, "plugin.uninstall", pid, "ok")
