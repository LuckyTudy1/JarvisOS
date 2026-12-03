"""Plugins: list, inspect, enable/disable (re-auth), install (approval), settings and removal."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from ..db import utcnow
from ..plugins.manager import PluginError
from ..runtime import JarvisRuntime
from ..security.auth import Principal
from .deps import get_runtime, require, require_reauth

router = APIRouter(prefix="/api/v1/plugins", tags=["plugins"])


def _mgr(rt: JarvisRuntime):
    mgr = getattr(rt, "plugins", None)
    if mgr is None:
        raise HTTPException(503, "plugins are not available")
    return mgr


class Reauth(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str | None = None
    pin: str | None = None


class InstallBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    settings: dict[str, Any]


@router.get("")
def list_plugins(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("plugins.read"))):
    from jarvis_sdk import PERMISSIONS

    return {"plugins": _mgr(rt).list(), "permissions": PERMISSIONS,
            "allow_untrusted": rt.config.plugins.allow_untrusted}


@router.get("/{pid}")
def info(pid: str, rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("plugins.read"))):
    try:
        return _mgr(rt).info(pid)
    except PluginError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/{pid}/enable")
async def enable(pid: str, body: Reauth, rt: JarvisRuntime = Depends(get_runtime),
                 p: Principal = Depends(require("plugins.manage"))):
    require_reauth(rt, p, body.password, body.pin)  # enabling grants the manifest's permissions
    try:
        return await _mgr(rt).enable(pid, p.username)
    except PluginError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/{pid}/disable")
async def disable(pid: str, rt: JarvisRuntime = Depends(get_runtime),
                  p: Principal = Depends(require("plugins.manage"))):
    await _mgr(rt).disable(pid, p.username)
    return {"ok": True}


@router.post("/install")
def install(body: InstallBody, rt: JarvisRuntime = Depends(get_runtime),
            p: Principal = Depends(require("plugins.manage"))):
    """Validates the folder and creates a ``plugins.install`` approval; nothing is copied until approved."""
    try:
        return _mgr(rt).stage_install(Path(body.path), p.username)
    except PluginError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.put("/{pid}/settings")
async def settings(pid: str, body: SettingsBody, rt: JarvisRuntime = Depends(get_runtime),
                   p: Principal = Depends(require("plugins.manage"))):
    mgr = _mgr(rt)
    found = mgr.discover().get(pid)
    if not found or found[0] is None:
        raise HTTPException(404, f"no plugin called {pid}")
    declared = found[0].settings
    unknown = sorted(set(body.settings) - set(declared))
    if unknown:
        raise HTTPException(400, f"unknown settings: {', '.join(unknown)}")
    raw = json.dumps(body.settings)
    if len(raw) > 16_384:
        raise HTTPException(400, "settings are too large")
    rt.db.execute("INSERT INTO kv(namespace, key, value, updated_at) VALUES ('plugin-settings', ?, ?, ?) "
                  "ON CONFLICT(namespace, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                  (pid, raw, utcnow().isoformat()))
    rt.audit.record(p.username, "plugin.settings", pid, "ok", {"keys": sorted(body.settings)})
    if pid in mgr.loaded:
        await mgr.load(found[0])
    return {"ok": True}


@router.delete("/{pid}")
async def uninstall(pid: str, body: Reauth, rt: JarvisRuntime = Depends(get_runtime),
                    p: Principal = Depends(require("plugins.manage"))):
    require_reauth(rt, p, body.password, body.pin)
    mgr = _mgr(rt)
    found = mgr.discover().get(pid)
    if found and found[1]:
        await mgr.disable(pid, p.username)
        return {"ok": True, "note": "Bundled plugins can only be disabled, not removed."}
    await mgr.uninstall(pid, p.username)
    return {"ok": True}
