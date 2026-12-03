"""Updates, rollback and backups. Installing, rolling back and restoring always need an approval."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..runtime import JarvisRuntime
from ..security.auth import Principal
from ..updates.backup import BackupError
from ..updates.manager import UpdateError
from .deps import get_runtime, require

router = APIRouter(prefix="/api/v1", tags=["updates"])


def _mgr(rt: JarvisRuntime):
    mgr = getattr(rt, "updates", None)
    if mgr is None:
        raise HTTPException(503, "updates are not available")
    return mgr


class InstallBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(pattern=r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?$")


class BackupBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field("manual", max_length=40)


@router.get("/updates")
def status(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("updates.read"))):
    return _mgr(rt).status()


@router.post("/updates/check")
async def check(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("updates.read"))):
    try:
        return await _mgr(rt).check()
    except UpdateError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/updates/install")
def install(body: InstallBody, rt: JarvisRuntime = Depends(get_runtime),
            p: Principal = Depends(require("updates.manage"))):
    try:
        a = _mgr(rt).request_install(body.version, p.username)
    except UpdateError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"approval_id": a.id, "summary": a.summary}


@router.post("/updates/rollback")
def rollback(rt: JarvisRuntime = Depends(get_runtime), p: Principal = Depends(require("updates.manage"))):
    try:
        a = _mgr(rt).request_rollback(p.username)
    except UpdateError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"approval_id": a.id, "summary": a.summary}


@router.get("/backups")
def backups(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("updates.read"))):
    from ..updates.backup import list_backups

    return {"backups": list_backups(rt.paths.data)}


@router.post("/backups")
async def create_backup(body: BackupBody, rt: JarvisRuntime = Depends(get_runtime),
                        p: Principal = Depends(require("updates.manage"))):
    path = await _mgr(rt).create_backup(body.reason)
    rt.audit.record(p.username, "backup.create", path.name, "ok")
    return {"name": path.name}


@router.post("/backups/{name}/restore")
def restore(name: str, rt: JarvisRuntime = Depends(get_runtime), p: Principal = Depends(require("updates.manage"))):
    try:
        a = _mgr(rt).request_restore(name, p.username)
    except BackupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"approval_id": a.id, "summary": a.summary}
