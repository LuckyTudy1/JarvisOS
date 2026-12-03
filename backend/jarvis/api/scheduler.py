"""Timers, alarms and reminders."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..runtime import JarvisRuntime
from ..scheduler import SchedulerError
from ..security.auth import Principal
from .deps import get_runtime, require

router = APIRouter(prefix="/api/v1/schedules", tags=["scheduler"])


def _err(exc: SchedulerError) -> HTTPException:
    return HTTPException(400, str(exc))


@router.get("")
def list_schedules(kind: str | None = None, include_finished: bool = False, rt: JarvisRuntime = Depends(get_runtime),
                   _: Principal = Depends(require("scheduler.use"))):
    return [i.to_dict() for i in rt.scheduler.list(kind, include_finished)]


class TimerBody(BaseModel):
    seconds: int = Field(ge=1, le=86400)
    name: str | None = Field(None, max_length=40)
    device_id: str | None = None


@router.post("/timers")
def create_timer(body: TimerBody, rt: JarvisRuntime = Depends(get_runtime),
                 p: Principal = Depends(require("scheduler.use"))):
    try:
        return rt.scheduler.create_timer(body.seconds, body.name, body.device_id, p.username).to_dict()
    except SchedulerError as exc:
        raise _err(exc) from exc


class Recurrence(BaseModel):
    type: Literal["daily", "weekdays", "weekends", "weekly"]
    days: list[int] | None = None


class AtBody(BaseModel):
    at: datetime  # ISO 8601; a naive time is interpreted in the household timezone
    recurrence: Recurrence | None = None
    device_id: str | None = None
    message: str | None = Field(None, max_length=500)
    label: str | None = Field(None, max_length=60)


def _aware(rt: JarvisRuntime, dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=ZoneInfo(rt.config.general.timezone))


@router.post("/alarms")
def create_alarm(body: AtBody, rt: JarvisRuntime = Depends(get_runtime),
                 p: Principal = Depends(require("scheduler.use"))):
    rec = body.recurrence.model_dump(exclude_none=True) if body.recurrence else None
    try:
        return rt.scheduler.create_alarm(_aware(rt, body.at), rec, body.label, body.device_id, p.username).to_dict()
    except SchedulerError as exc:
        raise _err(exc) from exc


@router.post("/reminders")
def create_reminder(body: AtBody, rt: JarvisRuntime = Depends(get_runtime),
                    p: Principal = Depends(require("scheduler.use"))):
    if not body.message:
        raise HTTPException(400, "a reminder needs a message")
    rec = body.recurrence.model_dump(exclude_none=True) if body.recurrence else None
    try:
        return rt.scheduler.create_reminder(_aware(rt, body.at), body.message, rec, body.device_id,
                                            p.username).to_dict()
    except SchedulerError as exc:
        raise _err(exc) from exc


@router.post("/{item_id}/{action}")
def act(item_id: int, action: Literal["cancel", "pause", "resume", "snooze", "dismiss"],
        rt: JarvisRuntime = Depends(get_runtime), p: Principal = Depends(require("scheduler.use"))):
    sch = rt.scheduler
    try:
        if action == "cancel":
            return sch.cancel(item_id).to_dict()
        if action == "pause":
            return sch.pause(item_id).to_dict()
        if action == "resume":
            return sch.resume(item_id).to_dict()
        if action == "snooze":
            return sch.snooze(item_id).to_dict()
        return [i.to_dict() for i in sch.dismiss(item_id)]
    except SchedulerError as exc:
        raise _err(exc) from exc
