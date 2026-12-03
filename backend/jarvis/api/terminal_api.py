"""Terminal endpoints shared by the CLI and the dashboard."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..runtime import JarvisRuntime
from ..security.auth import Principal
from .deps import get_runtime, require

router = APIRouter(prefix="/api/v1/terminal", tags=["terminal"])


class ExecBody(BaseModel):
    command: str = Field(min_length=1, max_length=2000)
    format: str = "text"


@router.post("/exec")
async def exec_command(body: ExecBody, rt: JarvisRuntime = Depends(get_runtime),
                       principal: Principal = Depends(require("terminal.use"))):
    fmt = body.format if body.format in ("text", "json", "yaml") else "text"
    return await rt.terminal.execute(body.command, principal, fmt)


@router.get("/complete")
def complete(prefix: str = "", rt: JarvisRuntime = Depends(get_runtime),
             principal: Principal = Depends(require("terminal.use"))):
    return [c for c in rt.terminal.complete(prefix) if principal.can(rt.terminal.commands[c].permission)]


@router.get("/commands")
def commands(rt: JarvisRuntime = Depends(get_runtime), principal: Principal = Depends(require("terminal.use"))):
    return [{"name": c.name, "summary": c.summary, "usage": c.usage, "category": c.category,
             "permission": c.permission, "examples": c.examples, "details": c.details}
            for c in rt.terminal.visible_commands(principal)]
