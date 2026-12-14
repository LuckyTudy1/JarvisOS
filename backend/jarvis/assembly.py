"""Wires feature subsystems into the runtime.

Kept separate from ``runtime.py`` so the core container stays small and each feature can be
added (or replaced) in one place.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import logging
from typing import TYPE_CHECKING, Any

from .services import Service

if TYPE_CHECKING:  # pragma: no cover
    from .runtime import JarvisRuntime

log = logging.getLogger("jarvis.assembly")


class IntegrationRegistry:
    """Named integrations (Home Assistant, calendar, email, companion, Spotify, ...)."""

    def __init__(self) -> None:
        self._items: dict[str, Any] = {}

    def add(self, name: str, integration: Any) -> None:
        self._items[name] = integration

    def get(self, name: str) -> Any | None:
        return self._items.get(name)

    def all(self) -> dict[str, Any]:
        return dict(self._items)


class VoiceService(Service):
    name = "voice"
    description = "Speech engines (wake word, recognition, synthesis)"

    def __init__(self, rt: "JarvisRuntime"):
        self.rt = rt

    async def start(self) -> None:
        await asyncio.to_thread(self.rt.voice.build)

    async def run(self) -> None:
        await self.rt.voice.warm_up()
        await asyncio.Event().wait()

    async def health(self) -> dict[str, Any]:
        return {"ok": True, **self.rt.voice.status_summary()}


class ModelDiscoveryService(Service):
    name = "ai-models"
    description = "Discovers newly released Claude models (when Claude is connected)"

    def __init__(self, rt: "JarvisRuntime"):
        self.rt = rt

    async def run(self) -> None:
        # Importing the Claude SDK takes about a second on a PC, and longer on a Raspberry Pi.
        # On a worker thread, JARVIS keeps answering while it starts.
        with contextlib.suppress(ImportError):
            await asyncio.to_thread(importlib.import_module, "anthropic")
        while True:
            ok, _ = self.rt.ai.provider.available()
            if ok and self.rt.config.ai.discover_models and self.rt.enable_network_services:
                try:
                    await self.rt.ai.discover_models()
                except Exception as exc:  # noqa: BLE001 - discovery is best-effort
                    log.info("Claude model discovery skipped: %s", exc)
            await asyncio.sleep(24 * 3600)


def assemble(rt: "JarvisRuntime") -> None:
    from .ai.providers.claude import ClaudeProvider
    from .ai.service import AIService
    from .assistant import Assistant
    from .conversation import ConversationManager
    from .devices.manager import DeviceManager
    from .integrations.music.player import MusicPlayer
    from .integrations.news import NewsService
    from .integrations.search import SearchService
    from .integrations.weather import WeatherService
    from .scheduler import Scheduler
    from .terminal import Terminal
    from .terminal_features import register_feature_commands
    from .voice.engines import VoiceEngines
    from .quiet import QuietMode
    from .voice.training import TrainingManager

    cfg = lambda: rt.config  # noqa: E731
    rt.shutdown_hooks = []
    rt.scheduler = Scheduler(rt.db, rt.events, cfg)
    rt.conversations = ConversationManager(rt.db, cfg)
    rt.quiet = QuietMode(rt)
    rt.training = TrainingManager(rt.db, cfg)
    rt.voice = VoiceEngines(rt)
    rt.ai = AIService(rt, ClaudeProvider(rt.secrets, rt.environ))
    rt.weather = WeatherService(rt)
    rt.news = NewsService(rt)
    rt.search = SearchService(rt)
    rt.integrations = IntegrationRegistry()
    rt.devices = DeviceManager(rt)
    rt.music = MusicPlayer(rt)
    rt.assistant = Assistant(rt)
    rt.terminal = Terminal(rt)
    register_feature_commands(rt.terminal)
    register_ai_tools(rt)

    rt.supervisor.add(rt.scheduler)
    rt.supervisor.add(VoiceService(rt))
    rt.supervisor.add(ModelDiscoveryService(rt))
    rt.extensions.update({"scheduler": rt.scheduler, "ai": rt.ai, "voice": rt.voice, "devices": rt.devices,
                          "conversations": rt.conversations, "music": rt.music, "training": rt.training})
    rt.shutdown_hooks += [rt.music.close, rt.devices.close, rt.ai.close]

    def on_config_change(path: str | None, _config) -> None:
        if path is None or path.startswith("voice.wake") or path.startswith("voice.asr") or path.startswith("voice.tts"):
            if rt.voice.loaded:
                try:
                    rt.voice.build()
                except Exception:  # noqa: BLE001
                    log.exception("rebuilding voice engines failed")

    rt.config_manager.on_change(on_config_change)

    async def say_missed(pipe) -> None:
        missed = rt.scheduler.take_missed_announcements()
        if not missed:
            return
        from datetime import datetime

        from .nlu.numbers import speak_time

        parts = []
        for m in missed[:3]:
            when = speak_time(datetime.fromisoformat(m["local_due"])) if m.get("local_due") else "earlier"
            what = {"timer": "a timer", "alarm": "an alarm", "reminder": f"a reminder to {m.get('message')}"}[m["kind"]]
            parts.append(f"{what} at {when}")
        text = "While I was offline, I missed " + "; ".join(parts) + "."
        await asyncio.sleep(1.0)
        await pipe.announce(text)

    async def announce_missed(event) -> None:
        pipe = rt.devices.pipeline(event.data.get("id"))
        if pipe:
            await say_missed(pipe)

    async def announce_missed_now(event) -> None:
        # Missed while devices are connected: the clock jumped forward (see TOO_LATE_TO_RING).
        # Say so now, on the device it was set on or any connected one; with none connected it
        # waits for the next device to connect.
        pipe = rt.devices.pipeline(event.data.get("device_id")) or next(iter(rt.devices.pipelines.values()), None)
        if pipe:
            await say_missed(pipe)

    rt.events.subscribe("device.connected", announce_missed)
    rt.events.subscribe("schedule.missed", announce_missed_now)

    # Optional feature modules (Phase 5+) register themselves here when present.
    for module in ("jarvis.integrations.setup", "jarvis.automations.setup", "jarvis.plugins.setup",
                   "jarvis.updates.setup", "jarvis.devices.setup"):
        try:
            mod = __import__(module, fromlist=["setup"])
        except ImportError:
            continue
        mod.setup(rt)


def register_ai_tools(rt: "JarvisRuntime") -> None:
    """Tools Claude may call. Each states the permission it needs; none touch the OS shell."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from .ai.tools import Tool
    from .nlu.numbers import speak_duration

    tools = rt.ai.tools

    def current_time(_inp, _p):
        now = datetime.now(ZoneInfo(rt.config.general.timezone))
        return {"local_time": now.isoformat(timespec="minutes"), "timezone": rt.config.general.timezone}

    async def weather(inp, _p):
        return await rt.weather.answer(inp.get("day", "today"), "general", inp.get("location"))

    async def news(inp, _p):
        res = await rt.news.briefing(inp.get("category", "general"), 5)
        return {"headlines": [{"title": h["title"], "source": h["source"]} for h in res["headlines"]]}

    async def lookup(inp, _p):
        return await rt.search.lookup(inp["query"])

    def list_schedules(_inp, _p):
        return [{"kind": i.kind, "name": i.name, "message": i.message, "due": i.to_dict()["local_due"],
                 "state": i.state} for i in rt.scheduler.list()]

    def set_timer(inp, p):
        item = rt.scheduler.create_timer(int(inp["seconds"]), inp.get("name"), None, p.username)
        return f"Timer set for {speak_duration(item.duration_seconds)}."

    tools.register(Tool("get_current_time", "Get the current local date and time for the household.",
                        {"type": "object", "properties": {}, "additionalProperties": False}, current_time))
    tools.register(Tool("get_weather", "Get the weather forecast. day: today, tomorrow, weekend, week or a weekday.",
                        {"type": "object", "properties": {"location": {"type": "string", "maxLength": 100},
                                                          "day": {"type": "string", "maxLength": 20}},
                         "additionalProperties": False}, weather, untrusted_output=True))
    tools.register(Tool("get_news_headlines", "Get current news headlines for a category "
                        "(general, uk, world, technology, ai, gaming, sport, science).",
                        {"type": "object", "properties": {"category": {"type": "string", "enum": [
                            "general", "uk", "world", "technology", "ai", "gaming", "sport", "science"]}},
                         "additionalProperties": False}, news, untrusted_output=True))
    tools.register(Tool("lookup_facts", "Look up a topic on Wikipedia (with DuckDuckGo instant answers as a fallback).",
                        {"type": "object", "properties": {"query": {"type": "string", "maxLength": 200}},
                         "required": ["query"], "additionalProperties": False}, lookup, untrusted_output=True))
    tools.register(Tool("list_timers_alarms_reminders", "List the household's active timers, alarms and reminders.",
                        {"type": "object", "properties": {}, "additionalProperties": False}, list_schedules,
                        permission="scheduler.use"))
    tools.register(Tool("set_timer", "Start a countdown timer.",
                        {"type": "object", "properties": {"seconds": {"type": "integer", "minimum": 1,
                                                                      "maximum": 86400},
                                                          "name": {"type": "string", "maxLength": 40}},
                         "required": ["seconds"], "additionalProperties": False}, set_timer,
                        permission="scheduler.use"))
