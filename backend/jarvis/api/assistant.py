"""Assistant, conversation and memory endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..conversation import SecretMemory
from ..runtime import JarvisRuntime
from ..security.auth import Principal
from .deps import get_runtime, require

router = APIRouter(prefix="/api/v1/assistant", tags=["assistant"])


class AskBody(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    device_id: str | None = Field(None, max_length=80)
    speak: bool = False  # also speak the reply on the device


@router.post("/ask")
async def ask(body: AskBody, rt: JarvisRuntime = Depends(get_runtime),
              principal: Principal = Depends(require("voice.use"))):
    key = f"user:{principal.username}" if not body.device_id else body.device_id
    reply = await rt.assistant.handle(body.text, device_id=body.device_id, principal=principal, source="text",
                                      conversation_key=key)
    if body.speak and body.device_id and reply.speech:
        pipe = rt.devices.pipeline(body.device_id)
        if pipe is None:
            raise HTTPException(404, "device not connected")
        await pipe.say(reply.speech)
    return reply.to_dict()


@router.get("/conversations")
def conversations(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("system.read"))):
    return [{"id": c.id, "key": c.key, "turns": len(c.turns), "last_active": c.last_active,
             "model_override": c.model_override} for c in rt.conversations.active()]


@router.post("/conversations/forget")
def forget_all(rt: JarvisRuntime = Depends(get_runtime), principal: Principal = Depends(require("voice.use"))):
    n = rt.conversations.forget_all() if principal.can("config.write") else \
        int(rt.conversations.forget(f"user:{principal.username}"))
    return {"forgotten": n}


class QuietBody(BaseModel):
    on: bool


@router.get("/quiet")
def quiet_status(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("voice.use"))):
    return rt.quiet.status()


@router.put("/quiet")
def quiet_set(body: QuietBody, rt: JarvisRuntime = Depends(get_runtime), p: Principal = Depends(require("voice.use"))):
    if body.on:
        rt.quiet.turn_on(by=p.username)
    else:
        rt.quiet.turn_off(by=p.username)
    return rt.quiet.status()


@router.get("/memories")
def memories(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("memories.manage"))):
    return rt.conversations.memories(500)


class MemoryBody(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


@router.post("/memories")
def add_memory(body: MemoryBody, rt: JarvisRuntime = Depends(get_runtime),
               principal: Principal = Depends(require("memories.manage"))):
    try:
        mid = rt.conversations.remember(body.text, source="dashboard", user_id=principal.user_id)
    except SecretMemory as exc:
        raise HTTPException(400, str(exc)) from exc
    rt.audit.record(principal.username, "memory.add", str(mid), "ok")
    return {"id": mid}


@router.delete("/memories/{memory_id}")
def delete_memory(memory_id: int, rt: JarvisRuntime = Depends(get_runtime),
                  principal: Principal = Depends(require("memories.manage"))):
    if not rt.conversations.forget_memory(memory_id):
        raise HTTPException(404, "no such memory")
    rt.audit.record(principal.username, "memory.delete", str(memory_id), "ok")
    return {"ok": True}
