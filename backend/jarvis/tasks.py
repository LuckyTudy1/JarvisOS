"""Background tasks with honest progress reporting.

A task only reports ``completed`` when its coroutine actually returned. Tasks that were
running when jarvisd stopped are marked ``interrupted`` on the next start, never ``completed``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
from typing import Any
from collections.abc import Awaitable, Callable

from .db import Database, iso, utcnow

log = logging.getLogger("jarvis.tasks")

FINAL_STATES = {"completed", "failed", "cancelled", "interrupted"}


class TaskContext:
    def __init__(self, manager: "TaskManager", task_id: str):
        self._m = manager
        self.id = task_id

    async def progress(self, fraction: float, message: str | None = None) -> None:
        await self._m._update(self.id, progress=max(0.0, min(1.0, float(fraction))), message=message)


TaskBody = Callable[[TaskContext], Awaitable[Any]]


class TaskManager:
    def __init__(self, db: Database, publish: Callable[[str, dict], Awaitable[Any]] | None = None):
        self.db = db
        self._publish = publish
        self._running: dict[str, asyncio.Task] = {}
        n = db.execute("UPDATE tasks SET status = 'interrupted', finished_at = ?, "
                       "message = 'jarvisd stopped before this task finished' "
                       "WHERE status IN ('queued', 'running')", (iso(utcnow()),)).rowcount
        if n:
            log.warning("%d task(s) were interrupted by a restart", n)

    def submit(self, kind: str, title: str, body: TaskBody, created_by: str = "system") -> str:
        task_id = secrets.token_hex(4)
        self.db.insert("tasks", {"id": task_id, "kind": kind, "title": title[:200], "status": "queued",
                                 "progress": 0.0, "created_by": created_by, "created_at": iso(utcnow())})
        self._running[task_id] = asyncio.create_task(self._run(task_id, body), name=f"task:{task_id}")
        return task_id

    async def _run(self, task_id: str, body: TaskBody) -> None:
        await self._update(task_id, status="running", started_at=iso(utcnow()))
        try:
            result = await body(TaskContext(self, task_id))
        except asyncio.CancelledError:
            await self._update(task_id, status="cancelled", finished_at=iso(utcnow()), message="cancelled")
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("task %s failed", task_id)
            await self._update(task_id, status="failed", finished_at=iso(utcnow()), error=f"{type(exc).__name__}: {exc}")
        else:
            await self._update(task_id, status="completed", progress=1.0, finished_at=iso(utcnow()),
                               result=json.dumps(result, default=str)[:20000] if result is not None else None)
        finally:
            self._running.pop(task_id, None)

    async def _update(self, task_id: str, **values: Any) -> None:
        values = {k: v for k, v in values.items() if v is not None}
        if values:
            self.db.update("tasks", "id", task_id, values)
        if self._publish:
            row = self.get(task_id)
            await self._publish("task.updated", row or {"id": task_id})

    def get(self, task_id: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        if row and row.get("result"):
            try:
                row["result"] = json.loads(row["result"])
            except ValueError:
                pass
        return row

    def list(self, active_only: bool = False, limit: int = 50) -> list[dict[str, Any]]:
        if active_only:
            return self.db.query("SELECT * FROM tasks WHERE status IN ('queued','running') ORDER BY created_at DESC")
        return self.db.query("SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,))

    async def cancel(self, task_id: str) -> bool:
        t = self._running.get(task_id)
        if not t:
            return False
        t.cancel()
        try:
            await t
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
        return True

    async def cancel_all(self) -> None:
        for tid in list(self._running):
            await self.cancel(tid)
