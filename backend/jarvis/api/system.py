"""System status, configuration, logs, audit, tasks, approvals, secrets and local data controls."""

from __future__ import annotations

import asyncio
import json
import anyio
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from ..config import ConfigError, is_sensitive_setting
from ..runtime import JarvisRuntime
from ..security.approvals import ApprovalError
from ..security.auth import Principal
from ..security.network import client_allowed
from ..security.redact import redact
from ..security.speech_privacy import hide_event_speech, sees_speech
from .deps import client_ip, get_principal, get_runtime, principal_for_websocket, require, require_reauth

router = APIRouter(prefix="/api/v1", tags=["system"])


@router.get("/health")
def health(rt: JarvisRuntime = Depends(get_runtime)):
    """Unauthenticated liveness probe used by systemd/Docker and the update health check."""
    return {"ok": True, "version": rt.version}


@router.get("/status")
async def status(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("system.read"))):
    info = rt.system_info()
    info["services"] = await rt.supervisor.status()
    for name, ext in rt.extensions.items():
        fn = getattr(ext, "status_summary", None)
        if fn:
            try:
                res = fn()
                info[name] = await res if asyncio.iscoroutine(res) else res
            except Exception as exc:  # noqa: BLE001
                info[name] = {"error": str(exc)}
    info["pending_approvals"] = len(rt.approvals.pending())
    info["setup_required"] = not rt.auth.has_users()
    return info


@router.get("/services")
async def services(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("system.read"))):
    return await rt.supervisor.status()


@router.post("/services/{name}/restart")
async def restart_service(name: str, request: Request, rt: JarvisRuntime = Depends(get_runtime),
                          principal: Principal = Depends(require("system.admin"))):
    try:
        await rt.supervisor.restart(name)
    except KeyError as exc:
        raise HTTPException(404, "no such service") from exc
    rt.audit.record(principal.username, "services.restart", name, ip=client_ip(request))
    return {"ok": True}


# ---------------------------------------------------------------------- config
class ConfigPatch(BaseModel):
    path: str
    value: Any
    password: str | None = None  # needed for sensitive settings (jarvis.config.SENSITIVE_SETTINGS)
    pin: str | None = None


@router.get("/config")
def get_config(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("config.read"))):
    return rt.config.model_dump(mode="json")


@router.get("/config/schema")
def config_schema(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("config.read"))):
    return rt.config_manager.schema()


@router.patch("/config")
def patch_config(body: ConfigPatch, request: Request, rt: JarvisRuntime = Depends(get_runtime),
                 principal: Principal = Depends(require("config.write"))):
    sensitive = is_sensitive_setting(body.path)
    if (sensitive or body.path.split(".")[0] == "updates") and principal.role not in ("owner", "admin"):
        raise HTTPException(403, "only owners and admins can change security, server, plugin, device or update settings")
    if sensitive:
        require_reauth(rt, principal, body.password, body.pin)
    try:
        rt.config_manager.update(body.path, body.value)
    except ConfigError as exc:
        raise HTTPException(400, str(exc)) from exc
    rt.audit.record(principal.username, "config.update", body.path, details={"value": body.value},
                    ip=client_ip(request))
    rt.events.publish_nowait("config.updated", {"path": body.path})
    return {"ok": True, "path": body.path}


# ---------------------------------------------------------------------- logs & audit
@router.get("/logs")
def logs(level: str | None = None, source: str | None = None, search: str | None = None,
         limit: int = Query(200, le=2000), rt: JarvisRuntime = Depends(get_runtime),
         _: Principal = Depends(require("logs.read"))):
    return rt.logs.query(level, source, search, limit)


@router.get("/logs/history")
def logs_history(limit: int = Query(200, le=5000), rt: JarvisRuntime = Depends(get_runtime),
                 _: Principal = Depends(require("logs.read"))):
    return rt.db.query("SELECT * FROM logs ORDER BY id DESC LIMIT ?", (limit,))


@router.get("/audit")
def audit(limit: int = Query(200, le=2000), action: str | None = None, rt: JarvisRuntime = Depends(get_runtime),
          _: Principal = Depends(require("logs.read"))):
    return rt.audit.query(limit, action)


@router.get("/activity")
def activity(limit: int = Query(50, le=500), rt: JarvisRuntime = Depends(get_runtime),
             _: Principal = Depends(require("system.read"))):
    return rt.db.query("SELECT * FROM activity ORDER BY id DESC LIMIT ?", (limit,))


@router.get("/events/history")
def events_history(pattern: str = "*", limit: int = Query(100, le=500), rt: JarvisRuntime = Depends(get_runtime),
                   principal: Principal = Depends(require("system.read"))):
    items = rt.events.history(pattern, limit)
    return items if sees_speech(principal) else [hide_event_speech(e) for e in items]


# ---------------------------------------------------------------------- tasks
@router.get("/tasks")
def list_tasks(active: bool = False, rt: JarvisRuntime = Depends(get_runtime),
               _: Principal = Depends(require("tasks.use"))):
    return rt.tasks.list(active_only=active)


@router.get("/tasks/{task_id}")
def get_task(task_id: str, rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("tasks.use"))):
    t = rt.tasks.get(task_id)
    if not t:
        raise HTTPException(404, "no such task")
    return t


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str, rt: JarvisRuntime = Depends(get_runtime),
                      _: Principal = Depends(require("tasks.use"))):
    if not await rt.tasks.cancel(task_id):
        raise HTTPException(404, "task is not running")
    return {"ok": True}


# ---------------------------------------------------------------------- approvals
class ApprovalDecision(BaseModel):
    password: str | None = None
    pin: str | None = None


@router.get("/approvals")
def approvals(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("system.read"))):
    return {"pending": rt.approvals.pending(), "recent": rt.approvals.all()}


@router.post("/approvals/{approval_id}/approve")
async def approve(approval_id: str, body: ApprovalDecision, request: Request, rt: JarvisRuntime = Depends(get_runtime),
                  principal: Principal = Depends(get_principal)):
    if principal.role not in ("owner", "admin") or principal.user_id is None:
        raise HTTPException(403, "only an owner or admin can approve sensitive actions")
    ok = (body.password and rt.auth.verify_password(principal.user_id, body.password)) or \
         (body.pin and rt.auth.verify_pin(principal.user_id, body.pin))
    if not ok:
        rt.audit.record(principal.username, "approval.approve", approval_id, "denied", {"reason": "bad credential"},
                        client_ip(request))
        raise HTTPException(401, "re-enter your password or PIN to approve")
    try:
        a = await rt.approvals.approve(approval_id, principal.username)
    except ApprovalError as exc:
        raise HTTPException(400, str(exc)) from exc
    rt.audit.record(principal.username, "approval.approve", f"{a.action}:{approval_id}", a.status,
                    {"summary": a.summary}, client_ip(request))
    return a.public() | {"result": a.result if isinstance(a.result, (str, int, float, dict, list, type(None))) else str(a.result)}


@router.post("/approvals/{approval_id}/deny")
def deny(approval_id: str, request: Request, rt: JarvisRuntime = Depends(get_runtime),
         principal: Principal = Depends(get_principal)):
    try:
        a = rt.approvals.deny(approval_id, principal.username)
    except ApprovalError as exc:
        raise HTTPException(400, str(exc)) from exc
    rt.audit.record(principal.username, "approval.deny", f"{a.action}:{approval_id}", ip=client_ip(request))
    return a.public()


# ---------------------------------------------------------------------- secrets (names only)
class SecretBody(BaseModel):
    name: str
    value: str


@router.get("/secrets")
def secret_names(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("secrets.manage"))):
    return {"names": rt.secrets.names()}


@router.put("/secrets")
def set_secret(body: SecretBody, request: Request, rt: JarvisRuntime = Depends(get_runtime),
               principal: Principal = Depends(require("secrets.manage"))):
    rt.secrets.set(body.name, body.value)
    rt.audit.record(principal.username, "secrets.set", body.name, ip=client_ip(request))
    rt.events.publish_nowait("secrets.changed", {"name": body.name})
    return {"ok": True}


@router.delete("/secrets/{name}")
def delete_secret(name: str, request: Request, rt: JarvisRuntime = Depends(get_runtime),
                  principal: Principal = Depends(require("secrets.manage"))):
    existed = rt.secrets.delete(name)
    rt.audit.record(principal.username, "secrets.delete", name, "ok" if existed else "missing", ip=client_ip(request))
    rt.events.publish_nowait("secrets.changed", {"name": name})
    return {"ok": existed}


@router.post("/secrets/rotate-key")
def rotate_key(request: Request, rt: JarvisRuntime = Depends(get_runtime),
               principal: Principal = Depends(require("secrets.manage"))):
    rt.secrets.rotate_key()
    rt.audit.record(principal.username, "secrets.rotate_key", None, ip=client_ip(request))
    return {"ok": True}


# ---------------------------------------------------------------------- privacy: export / delete
EXPORT_TABLES = {
    "schedules": "SELECT * FROM schedules",
    "routines": "SELECT * FROM routines",
    "memories": "SELECT * FROM memories",
    "training_examples": "SELECT id, ts, recognised, confirmed, outcome, source, is_test FROM training_examples",
    "vocabulary": "SELECT * FROM vocabulary",
    "corrections": "SELECT * FROM corrections",
    "devices": "SELECT id, name, room, link, approved, software_version, first_seen, last_seen FROM devices",
    "activity": "SELECT * FROM activity",
    "users": "SELECT id, username, display_name, role, created_at FROM users",
}
DELETE_CATEGORIES = {
    "memories": ["DELETE FROM memories"],
    "training": ["DELETE FROM training_examples", "DELETE FROM corrections", "DELETE FROM vocabulary"],
    "activity": ["DELETE FROM activity"],
    "logs": ["DELETE FROM logs"],
    "schedules": ["DELETE FROM schedules"],
    "ai_usage": ["DELETE FROM ai_usage"],
}


class ExportBody(BaseModel):
    password: str | None = None
    pin: str | None = None


@router.post("/data/export")
def export_data(body: ExportBody, request: Request, rt: JarvisRuntime = Depends(get_runtime),
                principal: Principal = Depends(require("data.export"))):
    # The export holds the whole household's data (memories, recognised speech from training,
    # schedules), so it is private information: re-enter the password or PIN.
    require_reauth(rt, principal, body.password, body.pin)
    data = {name: rt.db.query(sql) for name, sql in EXPORT_TABLES.items()}
    data["config"] = rt.config.model_dump(mode="json")
    data["secret_names"] = rt.secrets.names()
    rt.audit.record(principal.username, "data.export", None, ip=client_ip(request))
    return redact(data)


class DeleteBody(BaseModel):
    categories: list[str]
    password: str


@router.post("/data/delete")
def delete_data(body: DeleteBody, request: Request, rt: JarvisRuntime = Depends(get_runtime),
                principal: Principal = Depends(require("data.delete"))):
    if principal.user_id is None or not rt.auth.verify_password(principal.user_id, body.password):
        raise HTTPException(401, "password required to delete data")
    unknown = [c for c in body.categories if c not in DELETE_CATEGORIES]
    if unknown:
        raise HTTPException(400, f"unknown categories: {unknown}")
    for cat in body.categories:
        for sql in DELETE_CATEGORIES[cat]:
            rt.db.execute(sql)
    if "training" in body.categories and rt.paths.training_audio.exists():
        for f in rt.paths.training_audio.glob("*"):
            f.unlink(missing_ok=True)
    rt.audit.record(principal.username, "data.delete", ",".join(body.categories), ip=client_ip(request))
    rt.events.publish_nowait("data.deleted", {"categories": body.categories})
    return {"ok": True, "deleted": body.categories,
            "note": "Local data deleted. Data already sent to external providers is governed by their policies."}


# ---------------------------------------------------------------------- live events
def same_origin(origin: str, host: str | None, extra: list[str]) -> bool:
    """True if a browser Origin is this server (or a configured extra origin)."""
    o = origin.rstrip("/")
    if o in {e.rstrip("/") for e in extra}:
        return True
    parsed = urlparse(o)
    return bool(host) and parsed.scheme in ("http", "https") and parsed.netloc.lower() == host.lower()


@router.websocket("/events")
async def events_ws(ws: WebSocket):
    rt: JarvisRuntime = ws.app.state.runtime
    host = ws.client.host if ws.client else None
    if not client_allowed(host, rt.config.server.allow_networks):
        await ws.close(code=1008)
        return
    # A browser always sends Origin on a WebSocket handshake. Refuse other sites' pages, even
    # though the SameSite=Strict session cookie already keeps them out (defence in depth).
    origin = ws.headers.get("origin")
    if origin and not same_origin(origin, ws.headers.get("host"), rt.config.server.cors_origins):
        await ws.close(code=1008)
        return
    principal = principal_for_websocket(ws)
    if principal is None or not principal.can("system.read"):
        await ws.close(code=4401)
        return
    await ws.accept()
    queue: asyncio.Queue = asyncio.Queue(maxsize=500)

    full_speech = sees_speech(principal)

    def on_event(event) -> None:
        if event.topic.startswith(("audio.", "secrets.")):
            return
        try:
            item = event.to_dict()
            queue.put_nowait(item if full_speech else hide_event_speech(item))
        except asyncio.QueueFull:
            pass

    unsubscribe = rt.events.subscribe("*", on_event)
    try:
        # A task group (not bare asyncio tasks) so that cancellation from the server, or from the
        # test client, is handled cleanly whichever half is running when it arrives.
        async with anyio.create_task_group() as tg:

            async def send_events() -> None:
                try:
                    while True:
                        item = await queue.get()
                        await ws.send_text(json.dumps(redact(item), default=str))
                except (WebSocketDisconnect, RuntimeError, OSError):
                    pass  # the socket closed while sending
                tg.cancel_scope.cancel()

            async def wait_for_close() -> None:
                # The dashboard never sends anything. Listening still matters: it is how a closed tab or
                # a server shutdown is noticed while no events are flowing. Without it the handler waits
                # on the queue forever and uvicorn can't finish shutting down.
                try:
                    while (await ws.receive())["type"] != "websocket.disconnect":
                        pass
                except (WebSocketDisconnect, RuntimeError):
                    pass
                tg.cancel_scope.cancel()

            tg.start_soon(send_events)
            tg.start_soon(wait_for_close)
    finally:
        unsubscribe()
