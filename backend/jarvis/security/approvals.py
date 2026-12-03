"""Independent approvals for sensitive actions.

A voice command (or an AI tool call, or a plugin) can *request* a sensitive action such as
sending an email. The action only runs after an owner/admin approves it from the dashboard
or CLI, re-entering their password or PIN. Voice recognition is never treated as proof of
identity.
"""

from __future__ import annotations

import asyncio
import inspect
import secrets
import time
from dataclasses import dataclass, field
from typing import Any
from collections.abc import Awaitable, Callable

from .rbac import SENSITIVE_ACTIONS


@dataclass
class Approval:
    id: str
    action: str
    summary: str
    requested_by: str
    created: float
    expires: float
    details: dict[str, Any] = field(default_factory=dict)
    status: str = "pending"  # pending | approved | denied | expired | failed
    decided_by: str | None = None
    result: Any = None

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id, "action": self.action, "action_label": SENSITIVE_ACTIONS.get(self.action, self.action),
            "summary": self.summary, "requested_by": self.requested_by, "created": self.created,
            "expires": self.expires, "details": self.details, "status": self.status,
            "decided_by": self.decided_by,
        }


class ApprovalError(Exception):
    pass


class ApprovalManager:
    def __init__(self, ttl_seconds: int = 300, on_change: Callable[[Approval], Any] | None = None):
        self.ttl = ttl_seconds
        self._items: dict[str, Approval] = {}
        self._callbacks: dict[str, Callable[[], Any | Awaitable[Any]]] = {}
        self.on_change = on_change

    def request(self, action: str, summary: str, requested_by: str, execute: Callable[[], Any | Awaitable[Any]],
                details: dict[str, Any] | None = None) -> Approval:
        self._expire()
        now = time.time()
        a = Approval(id=secrets.token_hex(6), action=action, summary=summary[:500], requested_by=requested_by,
                     created=now, expires=now + self.ttl, details=details or {})
        self._items[a.id] = a
        self._callbacks[a.id] = execute
        self._changed(a)
        return a

    def pending(self) -> list[dict[str, Any]]:
        self._expire()
        return [a.public() for a in self._items.values() if a.status == "pending"]

    def all(self) -> list[dict[str, Any]]:
        self._expire()
        return [a.public() for a in sorted(self._items.values(), key=lambda x: -x.created)][:100]

    def get(self, approval_id: str) -> Approval:
        self._expire()
        a = self._items.get(approval_id)
        if not a:
            raise ApprovalError("no such approval")
        return a

    async def approve(self, approval_id: str, decided_by: str) -> Approval:
        a = self.get(approval_id)
        if a.status != "pending":
            raise ApprovalError(f"approval is {a.status}")
        cb = self._callbacks.pop(approval_id, None)
        a.decided_by = decided_by
        try:
            result = cb() if cb else None
            if inspect.isawaitable(result):
                result = await result
            a.status, a.result = "approved", result
        except Exception as exc:  # noqa: BLE001
            a.status, a.result = "failed", str(exc)
        self._changed(a)
        return a

    def deny(self, approval_id: str, decided_by: str) -> Approval:
        a = self.get(approval_id)
        if a.status != "pending":
            raise ApprovalError(f"approval is {a.status}")
        a.status, a.decided_by = "denied", decided_by
        self._callbacks.pop(approval_id, None)
        self._changed(a)
        return a

    def _expire(self) -> None:
        now = time.time()
        for a in list(self._items.values()):
            if a.status == "pending" and a.expires < now:
                a.status = "expired"
                self._callbacks.pop(a.id, None)
                self._changed(a)
            if now - a.created > 86400:
                self._items.pop(a.id, None)

    def _changed(self, a: Approval) -> None:
        if self.on_change:
            try:
                r = self.on_change(a)
                if inspect.isawaitable(r):
                    asyncio.ensure_future(r)
            except Exception:  # noqa: BLE001  # pragma: no cover
                pass
