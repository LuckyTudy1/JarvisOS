"""Internal service supervision.

Each long-running part of jarvisd (scheduler loop, device links, mDNS, update checker…) is a
``Service``. The supervisor starts them, restarts a crashed service with exponential backoff
and gives up (state ``failed``) after too many crashes in a short window, so a broken
integration cannot take the whole assistant down or spin the CPU. The OS-level supervisor
(systemd ``Restart=always`` / Docker ``restart: unless-stopped``) restarts jarvisd itself.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any
from collections.abc import Awaitable, Callable

log = logging.getLogger("jarvis.services")


class Service:
    """Base class. Override ``run`` for a loop, or ``start``/``stop`` for setup/teardown only."""

    name: str = "service"
    description: str = ""
    critical: bool = False

    async def start(self) -> None:  # called before run()
        return None

    async def run(self) -> None:  # long-running body; return to finish normally
        await asyncio.Event().wait()

    async def stop(self) -> None:
        return None

    async def health(self) -> dict[str, Any]:
        return {"ok": True}


class FunctionService(Service):
    def __init__(self, name: str, body: Callable[[], Awaitable[None]], description: str = ""):
        self.name = name
        self.description = description
        self._body = body

    async def run(self) -> None:
        await self._body()


@dataclass
class ServiceState:
    service: Service
    state: str = "stopped"  # stopped | starting | running | restarting | failed | finished
    restarts: int = 0
    crash_times: list[float] = field(default_factory=list)
    last_error: str | None = None
    started_at: float | None = None
    task: asyncio.Task | None = None


class Supervisor:
    def __init__(self, max_crashes: int = 5, window_seconds: float = 300.0, base_backoff: float = 1.0,
                 max_backoff: float = 60.0, on_event: Callable[[str, dict], Any] | None = None):
        self._services: dict[str, ServiceState] = {}
        self.max_crashes = max_crashes
        self.window = window_seconds
        self.base_backoff = base_backoff
        self.max_backoff = max_backoff
        self.on_event = on_event
        self._stopping = False

    def add(self, service: Service) -> None:
        if service.name in self._services:
            raise ValueError(f"duplicate service {service.name}")
        self._services[service.name] = ServiceState(service)

    def get(self, name: str) -> Service:
        return self._services[name].service

    async def start_all(self) -> None:
        self._stopping = False
        for name in list(self._services):
            await self.start(name)

    async def start(self, name: str) -> None:
        st = self._services[name]
        if st.task and not st.task.done():
            return
        st.state = "starting"
        st.task = asyncio.create_task(self._runner(st), name=f"svc:{name}")

    async def _runner(self, st: ServiceState) -> None:
        svc = st.service
        while not self._stopping:
            try:
                await svc.start()
                st.state, st.started_at = "running", time.time()
                self._emit("service.started", {"name": svc.name})
                await svc.run()
                st.state = "finished"
                return
            except asyncio.CancelledError:
                st.state = "stopped"
                raise
            except Exception as exc:  # noqa: BLE001
                now = time.time()
                st.crash_times = [t for t in st.crash_times if now - t < self.window] + [now]
                st.last_error = f"{type(exc).__name__}: {exc}"
                log.exception("service %s crashed", svc.name)
                try:
                    await svc.stop()
                except Exception:  # noqa: BLE001
                    pass
                if len(st.crash_times) >= self.max_crashes:
                    st.state = "failed"
                    self._emit("service.failed", {"name": svc.name, "error": st.last_error})
                    log.error("service %s failed %d times in %.0fs; giving up until restarted manually",
                              svc.name, len(st.crash_times), self.window)
                    return
                st.restarts += 1
                st.state = "restarting"
                delay = min(self.max_backoff, self.base_backoff * 2 ** (len(st.crash_times) - 1))
                self._emit("service.restarting", {"name": svc.name, "delay": delay, "error": st.last_error})
                await asyncio.sleep(delay)

    async def stop(self, name: str) -> None:
        st = self._services[name]
        if st.task and not st.task.done():
            st.task.cancel()
            try:
                await st.task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        try:
            await st.service.stop()
        except Exception:  # noqa: BLE001
            log.exception("error stopping %s", name)
        st.state = "stopped"

    async def restart(self, name: str) -> None:
        await self.stop(name)
        st = self._services[name]
        st.crash_times.clear()
        st.last_error = None
        self._stopping = False
        await self.start(name)

    async def stop_all(self) -> None:
        self._stopping = True
        for name in reversed(list(self._services)):
            await self.stop(name)

    async def status(self) -> list[dict[str, Any]]:
        out = []
        for name, st in self._services.items():
            health: dict[str, Any]
            try:
                health = await asyncio.wait_for(st.service.health(), timeout=2) if st.state == "running" else {}
            except Exception as exc:  # noqa: BLE001
                health = {"ok": False, "error": str(exc)}
            out.append({
                "name": name, "description": st.service.description, "state": st.state,
                "restarts": st.restarts, "last_error": st.last_error,
                "uptime_seconds": round(time.time() - st.started_at) if st.started_at and st.state == "running" else None,
                "health": health,
            })
        return out

    def _emit(self, topic: str, data: dict) -> None:
        if self.on_event:
            try:
                self.on_event(topic, data)
            except Exception:  # noqa: BLE001  # pragma: no cover
                pass
