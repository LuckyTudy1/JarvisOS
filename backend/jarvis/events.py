"""In-process publish/subscribe event bus.

Topics are dotted strings (``timer.finished``, ``device.online``). Subscribers may use a
trailing ``*`` wildcard (``timer.*``) or ``*`` for everything. Handlers can be sync or async;
a failing handler is logged and never breaks the publisher.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any
from collections.abc import Awaitable, Callable

log = logging.getLogger("jarvis.events")

Handler = Callable[["Event"], Any | Awaitable[Any]]


@dataclass
class Event:
    topic: str
    data: dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=time.time)
    source: str = "core"

    def to_dict(self) -> dict[str, Any]:
        return {"topic": self.topic, "data": self.data, "ts": self.ts, "source": self.source}


def topic_matches(pattern: str, topic: str) -> bool:
    if pattern == "*" or pattern == topic:
        return True
    if pattern.endswith(".*"):
        return topic.startswith(pattern[:-1])
    return False


class EventBus:
    def __init__(self, history: int = 500):
        self._subs: list[tuple[str, Handler]] = []
        self._history: deque[Event] = deque(maxlen=history)
        self._tasks: set[asyncio.Task] = set()

    def subscribe(self, pattern: str, handler: Handler) -> Callable[[], None]:
        entry = (pattern, handler)
        self._subs.append(entry)

        def unsubscribe() -> None:
            try:
                self._subs.remove(entry)
            except ValueError:
                pass

        return unsubscribe

    async def publish(self, topic: str, data: dict[str, Any] | None = None, source: str = "core") -> Event:
        event = Event(topic=topic, data=data or {}, source=source)
        self._history.append(event)
        for pattern, handler in list(self._subs):
            if not topic_matches(pattern, topic):
                continue
            try:
                result = handler(event)
                if inspect.isawaitable(result):
                    await result
            except Exception:  # noqa: BLE001 - isolate subscribers
                log.exception("event handler failed for %s", topic)
        return event

    def publish_nowait(self, topic: str, data: dict[str, Any] | None = None, source: str = "core") -> None:
        """Fire-and-forget publish from sync code running inside the event loop."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._history.append(Event(topic=topic, data=data or {}, source=source))
            return
        task = loop.create_task(self.publish(topic, data, source))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def history(self, pattern: str = "*", limit: int = 100) -> list[dict[str, Any]]:
        items = [e.to_dict() for e in self._history if topic_matches(pattern, e.topic)]
        return items[-limit:]
