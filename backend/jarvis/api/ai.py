"""AI endpoints: Claude and local-model status, Claude models, default model, credential and usage."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..ai.providers.base import ProviderError
from ..ai.providers.claude import SECRET_NAME
from ..ai.registry import RegistryError
from ..runtime import JarvisRuntime
from ..security.auth import Principal
from .deps import client_ip, get_runtime, require

router = APIRouter(prefix="/api/v1/ai", tags=["ai"])


@router.get("/status")
def status(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("system.read"))):
    return rt.ai.status_summary() | {"retention_notice": rt.config.ai.data_retention_notice_url,
                                     "local": rt.local_ai.status()}


@router.get("/models")
def models(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("system.read"))):
    default = rt.ai.default_model().id
    return {"default": default, "alias": rt.config.ai.default_model,
            "roles": rt.ai.registry.roles, "levels": rt.ai.registry.levels,
            "models": [m.to_dict() | {"is_default": m.id == default} for m in rt.ai.registry.models()]}


@router.post("/models/discover")
async def discover(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("ai.configure"))):
    try:
        added = await rt.ai.discover_models()
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"added": added}


class DefaultBody(BaseModel):
    model: str = Field(min_length=3, max_length=80)  # an id or "latest:<family>"


@router.put("/default")
def set_default(body: DefaultBody, request_ip: str = Depends(client_ip), rt: JarvisRuntime = Depends(get_runtime),
                principal: Principal = Depends(require("ai.configure"))):
    try:
        spec = rt.ai.registry.resolve(body.model)
    except RegistryError as exc:
        raise HTTPException(400, str(exc)) from exc
    rt.config_manager.update("ai.default_model", body.model)
    rt.audit.record(principal.username, "ai.default_model", body.model, "ok", ip=request_ip)
    return {"default": spec.id, "alias": body.model}


class CredentialBody(BaseModel):
    api_key: str = Field(min_length=20, max_length=300)


@router.put("/credential")
async def set_credential(body: CredentialBody, request_ip: str = Depends(client_ip),
                         rt: JarvisRuntime = Depends(get_runtime),
                         principal: Principal = Depends(require("secrets.manage"))):
    """Store an Anthropic API key (encrypted) and verify it with a free Models API call."""
    key = body.api_key.strip()
    if not key.startswith("sk-ant-"):
        raise HTTPException(400, "That doesn't look like an Anthropic API key (they start with 'sk-ant-').")
    previous = rt.secrets.get(SECRET_NAME)
    rt.secrets.set(SECRET_NAME, key)
    rt.ai.provider.reset_client()
    try:
        added = await rt.ai.discover_models()
    except ProviderError as exc:
        if previous:
            rt.secrets.set(SECRET_NAME, previous)
        else:
            rt.secrets.delete(SECRET_NAME)
        rt.ai.provider.reset_client()
        rt.audit.record(principal.username, "ai.credential.set", "anthropic", "rejected", ip=request_ip)
        raise HTTPException(400, f"The key was not saved: {exc}") from exc
    rt.audit.record(principal.username, "ai.credential.set", "anthropic", "ok", ip=request_ip)
    return {"ok": True, "models_added": added, "status": rt.ai.status_summary()}


@router.delete("/credential")
def delete_credential(request_ip: str = Depends(client_ip), rt: JarvisRuntime = Depends(get_runtime),
                      principal: Principal = Depends(require("secrets.manage"))):
    rt.secrets.delete(SECRET_NAME)
    rt.ai.provider.reset_client()
    rt.audit.record(principal.username, "ai.credential.delete", "anthropic", "ok", ip=request_ip)
    return {"ok": True}


@router.get("/usage")
def usage(days: int = 31, rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("system.read"))):
    return rt.ai.usage_summary(max(1, min(days, 366)))


@router.get("/tools")
def tools(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("system.read"))):
    return [{"name": t.name, "description": t.description, "permission": t.permission, "sensitive": t.sensitive,
             "source": t.source} for t in rt.ai.tools.all()]
