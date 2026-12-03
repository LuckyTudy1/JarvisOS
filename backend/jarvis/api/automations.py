"""Routines (automations): CRUD, manual runs and run history."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..automations.engine import ACTION_TYPES, CONDITION_TYPES, TRIGGER_TYPES, AutomationError, RunContext, \
    builtin_examples
from ..runtime import JarvisRuntime
from ..security.auth import Principal
from .deps import get_runtime, require

router = APIRouter(prefix="/api/v1/automations", tags=["automations"])


def _engine(rt: JarvisRuntime):
    eng = getattr(rt, "automations", None)
    if eng is None:
        raise HTTPException(503, "automations are not available")
    return eng


class RoutineBody(BaseModel):
    definition: dict[str, Any]
    enabled: bool = True


@router.get("")
def list_routines(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("automations.read"))):
    return {"routines": _engine(rt).list()}


@router.get("/schema")
def schema(_: Principal = Depends(require("automations.read"))):
    return {"triggers": sorted(TRIGGER_TYPES), "conditions": sorted(CONDITION_TYPES), "actions": sorted(ACTION_TYPES),
            "examples": builtin_examples()}


@router.get("/runs")
def runs(routine_id: int | None = None, rt: JarvisRuntime = Depends(get_runtime),
         _: Principal = Depends(require("automations.read"))):
    return {"runs": _engine(rt).runs(routine_id)}


@router.post("")
def create(body: RoutineBody, rt: JarvisRuntime = Depends(get_runtime),
           p: Principal = Depends(require("automations.manage"))):
    try:
        r = _engine(rt).save(body.definition, None, body.enabled)
    except AutomationError as exc:
        raise HTTPException(400, str(exc)) from exc
    rt.audit.record(p.username, "automation.create", r["name"], "ok")
    return r


@router.put("/{routine_id}")
def update(routine_id: int, body: RoutineBody, rt: JarvisRuntime = Depends(get_runtime),
           p: Principal = Depends(require("automations.manage"))):
    try:
        r = _engine(rt).save(body.definition, routine_id, body.enabled)
    except AutomationError as exc:
        raise HTTPException(400, str(exc)) from exc
    rt.audit.record(p.username, "automation.update", r["name"], "ok")
    return r


@router.delete("/{routine_id}")
def delete(routine_id: int, rt: JarvisRuntime = Depends(get_runtime),
           p: Principal = Depends(require("automations.manage"))):
    if not _engine(rt).delete(routine_id):
        raise HTTPException(404, "no such routine")
    rt.audit.record(p.username, "automation.delete", str(routine_id), "ok")
    return {"ok": True}


@router.post("/{routine_id}/run")
async def run_now(routine_id: int, rt: JarvisRuntime = Depends(get_runtime),
                  p: Principal = Depends(require("automations.manage"))):
    eng = _engine(rt)
    if eng.get(routine_id) is None:
        raise HTTPException(404, "no such routine")
    return await eng.run_routine(routine_id, RunContext(trigger=f"manual:{p.username}"))
