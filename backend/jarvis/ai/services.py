"""Extension points for future Claude services (brief §12).

The brief asks JARVIS to be ready for officially supported Claude services that can do research,
coding, project work and long-running tasks, and to reach existing conversations, projects and
connected apps "if legitimate, authorised integration methods become available". Today none is
available to a third-party home assistant: claude.ai chats, Projects, Cowork sessions and
connectors have no supported API for it ([claude-access.md](../../../docs/research/claude-access.md)).

So this module defines the shape such a service must have and leaves the registry empty. Nothing
here pretends a service exists. When one does, an integration subclasses :class:`ClaudeService`
and registers it with ``rt.ai_services.register(...)``. It then runs as an ordinary JARVIS task,
so "what tasks are running?", "has my research task finished?" and "cancel the current task"
work unchanged, and completion is reported only when the work has really finished.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from typing import Any

from ..tasks import TaskContext, TaskManager

# What a service can say it does. These follow the brief's list in §12.
CAPABILITIES = frozenset({
    "research", "coding", "project_management", "connected_apps", "file_analysis",
    "document_creation", "conversation_retrieval", "project_retrieval", "long_running_tasks",
})


class ServiceUnavailable(Exception):
    """The service can't run now. The message is fit to be spoken."""


class ClaudeService(ABC):
    """One Claude service JARVIS can start on someone's behalf.

    Subclasses set ``name`` (short, lower case), ``capabilities`` (from :data:`CAPABILITIES`) and
    ``permission`` (the JARVIS permission a person needs to start it), and implement
    :meth:`availability` and :meth:`run`.
    """

    name: str = ""
    description: str = ""
    capabilities: frozenset[str] = frozenset()
    permission: str = "ai.use"

    @abstractmethod
    def availability(self) -> tuple[bool, str]:
        """Whether it can run now, and why not in plain words (no account, not linked…)."""

    @abstractmethod
    async def run(self, request: str, task: TaskContext) -> Any:
        """Do the work. Report real progress with ``await task.progress(fraction, message)``.
        Return the result (kept with the task) or raise. Don't return until the work is done."""


class ServiceRegistry:
    def __init__(self, tasks: TaskManager):
        self._tasks = tasks
        self._services: dict[str, ClaudeService] = {}

    def register(self, service: ClaudeService) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9_-]{1,39}", service.name or ""):
            raise ValueError("a service needs a short lower-case name")
        if service.name in self._services:
            raise ValueError(f"a service called {service.name} is already registered")
        unknown = set(service.capabilities) - CAPABILITIES
        if not service.capabilities or unknown:
            raise ValueError(f"unknown capabilities: {sorted(unknown)}" if unknown else "a service needs a capability")
        self._services[service.name] = service

    def unregister(self, name: str) -> None:
        self._services.pop(name, None)

    def get(self, name: str) -> ClaudeService | None:
        return self._services.get(name)

    def for_capability(self, capability: str) -> list[ClaudeService]:
        return [s for s in self._services.values() if capability in s.capabilities]

    def describe(self) -> list[dict[str, Any]]:
        out = []
        for s in self._services.values():
            ok, reason = s.availability()
            out.append({"name": s.name, "description": s.description, "capabilities": sorted(s.capabilities),
                        "available": ok, "reason": reason, "permission": s.permission})
        return out

    def start(self, name: str, request: str, principal) -> str:
        """Start a service as a JARVIS task and return the task's id."""
        service = self._services.get(name)
        if service is None:
            raise ServiceUnavailable(f"There's no {name} service connected to JARVIS.")
        if not principal.can(service.permission):
            raise PermissionError(f"{principal.username} may not use {name}")
        ok, reason = service.availability()
        if not ok:
            raise ServiceUnavailable(reason or f"{name} isn't available right now.")

        async def body(task: TaskContext) -> Any:
            return await service.run(request, task)

        return self._tasks.submit(f"claude-service:{name}", f"{name}: {request}", body,
                                  created_by=principal.username)
