"""Registers the plugin manager, its service and its terminal commands."""

from __future__ import annotations

import asyncio

from ..services import Service
from ..terminal import Command, CommandResult, TerminalError
from .manager import PluginError, PluginManager


class PluginService(Service):
    name = "plugins"
    description = "Loads enabled plugins and unloads them at shutdown"

    def __init__(self, manager: PluginManager):
        self.manager = manager

    async def start(self) -> None:
        await self.manager.start()

    async def run(self) -> None:
        await asyncio.Event().wait()

    async def stop(self) -> None:
        for pid in list(self.manager.loaded):
            self.manager.unload(pid)

    async def health(self) -> dict:
        return {"ok": True, "loaded": sorted(self.manager.loaded), "errors": dict(self.manager.errors)}


def _register_commands(rt) -> None:
    def plugins_list(rt, p, a, o):
        return CommandResult([{"id": i["id"], "version": i.get("version", "?"), "enabled": i["enabled"],
                               "loaded": i["loaded"], "bundled": i["bundled"], "error": i.get("error") or ""}
                              for i in rt.plugins.list()])

    def plugins_info(rt, p, args, o):
        if not args:
            raise TerminalError("usage: plugins info <id>")
        try:
            return CommandResult(rt.plugins.info(args[0]))
        except PluginError as exc:
            raise TerminalError(str(exc)) from exc

    rt.terminal.register(Command("plugins list", "List plugins and whether they are enabled", plugins_list,
                                 permission="plugins.read", category="plugins"))
    rt.terminal.register(Command("plugins info", "Show a plugin's manifest, permissions and commands", plugins_info,
                                 permission="plugins.read", usage="plugins info <id>", category="plugins"))
    # Enabling, installing and removing plugins grant code new permissions, so they need password/PIN
    # re-entry in the Control Centre (or `jarvis plugins ...` with a password): not the terminal.


def setup(rt) -> None:
    rt.plugins = PluginManager(rt)
    rt.extensions["plugins"] = rt.plugins
    rt.supervisor.add(PluginService(rt.plugins))
    if getattr(rt, "terminal", None) is not None:
        _register_commands(rt)
