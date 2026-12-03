"""JARVIS plugin SDK.

A plugin is a folder with a ``plugin.yaml`` manifest and a Python module::

    plugins/unit_converter/
        plugin.yaml
        plugin.py

``plugin.py`` defines a subclass of :class:`Plugin`::

    from jarvis_sdk import Plugin, Request, intent

    class UnitConverter(Plugin):
        def setup(self, ctx):
            ctx.register_command(r"^convert (?P<value>[\\d.]+) (?P<src>\\w+) (?:in|to|into) (?P<dst>\\w+)$",
                                 "unit_converter.convert")

        @intent("unit_converter.convert")
        def convert(self, req: Request) -> str:
            ...

Everything a plugin can do goes through its :class:`PluginContext`, and every capability is
checked against the permissions the owner granted from the manifest. Plugins cannot reach the
operating system shell, the secret store, other plugins' storage or JARVIS internals through
the SDK. Python cannot sandbox code, though: only install plugins you trust (see
docs/guides/plugins.md).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from collections.abc import Callable

__version__ = "1.0.0"
SDK_API_VERSION = 1

# Capabilities a manifest may request. Anything else is refused at install time.
PERMISSIONS: dict[str, str] = {
    "voice.commands": "Add voice commands",
    "ai.tools": "Offer tools that Claude may call",
    "storage": "Keep its own small key-value data",
    "network": "Fetch data from the internet hosts listed in its manifest",
    "events.read": "Listen to JARVIS events (timers, devices, music...)",
    "events.publish": "Publish its own plugin events",
    "scheduler": "Create timers and reminders",
    "devices.announce": "Make announcements on JARVIS speakers",
}


class PluginPermissionError(PermissionError):
    pass


@dataclass
class Request:
    """A voice/text command routed to a plugin."""

    intent: str
    text: str
    slots: dict[str, Any]
    device_id: str | None = None
    user: str = "voice"


@dataclass
class Response:
    speech: str
    data: dict[str, Any] = field(default_factory=dict)
    expect_follow_up: bool = False
    error: bool = False


def intent(name: str) -> Callable[[Callable], Callable]:
    """Marks a method as the handler for an intent registered with ``register_command``."""

    def deco(fn: Callable) -> Callable:
        fn.__jarvis_intent__ = name
        return fn

    return deco


def tool(name: str, description: str, input_schema: dict[str, Any]) -> Callable[[Callable], Callable]:
    """Marks a method as a tool Claude may call (needs the ``ai.tools`` permission)."""

    def deco(fn: Callable) -> Callable:
        fn.__jarvis_tool__ = {"name": name, "description": description, "input_schema": input_schema}
        return fn

    return deco


class PluginContext:
    """The only interface a plugin gets. Implemented by JARVIS; documented here."""

    plugin_id: str
    settings: dict[str, Any]

    def register_command(self, pattern: str, intent_name: str) -> None:
        raise NotImplementedError

    def storage_get(self, key: str, default: Any = None) -> Any:
        raise NotImplementedError

    def storage_set(self, key: str, value: Any) -> None:
        raise NotImplementedError

    async def http_get_json(self, url: str, params: dict | None = None) -> Any:
        raise NotImplementedError

    def subscribe(self, topic: str, handler: Callable) -> None:
        raise NotImplementedError

    def publish(self, topic: str, data: dict[str, Any]) -> None:
        raise NotImplementedError

    def create_timer(self, seconds: int, name: str | None = None) -> None:
        raise NotImplementedError

    async def announce(self, text: str) -> None:
        raise NotImplementedError

    def log(self, message: str) -> None:
        raise NotImplementedError


class Plugin:
    """Base class. Override :meth:`setup`; decorate handlers with :func:`intent` / :func:`tool`."""

    def setup(self, ctx: PluginContext) -> None:  # noqa: B027 - optional hook
        pass

    def teardown(self) -> None:  # noqa: B027 - optional hook
        pass
