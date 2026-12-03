"""Integration setup: Home Assistant, calendars, email, paired computers, Spotify and OAuth."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from ..integrations.oauth import OAuthError
from ..runtime import JarvisRuntime
from ..security.auth import Principal
from .deps import client_ip, get_runtime, require, require_reauth

router = APIRouter(prefix="/api/v1", tags=["integrations"])


def _get(rt: JarvisRuntime, name: str):
    item = rt.integrations.get(name)
    if item is None:
        raise HTTPException(404, "no such integration")
    return item


@router.get("/integrations")
def list_integrations(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("integrations.read"))):
    items = [svc.status() for svc in rt.integrations.all().values() if hasattr(svc, "status")]
    oauth = getattr(rt, "oauth", None)
    return {"integrations": items, "oauth": oauth.status() if oauth else []}


# ---------------------------------------------------------------------------- Home Assistant
class HomeAssistantSetup(BaseModel):
    url: str = Field(min_length=8, max_length=200, pattern=r"^https?://")
    token: str | None = Field(None, max_length=1000)
    verify_tls: bool = True


@router.put("/integrations/homeassistant")
async def setup_homeassistant(body: HomeAssistantSetup, request: Request, rt: JarvisRuntime = Depends(get_runtime),
                              p: Principal = Depends(require("integrations.manage"))):
    rt.config_manager.update("integrations.homeassistant.url", body.url.rstrip("/"))
    rt.config_manager.update("integrations.homeassistant.verify_tls", body.verify_tls)
    if body.token:
        rt.secrets.set("homeassistant.token", body.token.strip())
    ha = _get(rt, "homeassistant")
    try:
        result = await ha.test()
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "message": str(exc)}
    rt.audit.record(p.username, "integration.homeassistant.setup", body.url, "ok" if result["ok"] else "error",
                    ip=client_ip(request))
    return result


@router.get("/integrations/homeassistant/entities")
async def ha_entities(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("integrations.read"))):
    ha = _get(rt, "homeassistant")
    if not ha.configured():
        raise HTTPException(409, "Home Assistant is not linked")
    try:
        return {"entities": await ha.entities(), "blocked_domains": rt.config.integrations.homeassistant.blocked_domains}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, str(exc)) from exc


class AllowList(BaseModel):
    allowed_entities: list[str] = Field(max_length=500)
    aliases: dict[str, str] | None = None
    password: str | None = None
    pin: str | None = None


@router.put("/integrations/homeassistant/allowed")
def ha_allow(body: AllowList, request: Request, rt: JarvisRuntime = Depends(get_runtime),
             p: Principal = Depends(require("integrations.manage"))):
    """Changing what voice and AI may control is a permission change: it needs re-authentication."""
    require_reauth(rt, p, body.password, body.pin)
    clean = sorted({e.strip() for e in body.allowed_entities if e.strip()})
    rt.config_manager.update("integrations.homeassistant.allowed_entities", clean)
    if body.aliases is not None:
        rt.config_manager.update("integrations.homeassistant.aliases", body.aliases)
    rt.audit.record(p.username, "permissions.change", "homeassistant.allowed_entities", "ok",
                    {"count": len(clean)}, client_ip(request))
    return {"allowed_entities": clean}


# ---------------------------------------------------------------------------- calendars
class IcsFeed(BaseModel):
    name: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9 _-]+$")
    url: str = Field(min_length=4, max_length=2000)


@router.post("/integrations/calendar/ics")
def add_ics(body: IcsFeed, rt: JarvisRuntime = Depends(get_runtime), p: Principal = Depends(require("integrations.manage"))):
    # iCal addresses usually contain a secret token, so they are stored encrypted.
    rt.secrets.set(f"calendar.ics.{body.name}", body.url.strip())
    rt.audit.record(p.username, "integration.calendar.add", body.name, "ok")
    return {"ok": True}


@router.delete("/integrations/calendar/ics/{name}")
def remove_ics(name: str, rt: JarvisRuntime = Depends(get_runtime), p: Principal = Depends(require("integrations.manage"))):
    removed = rt.secrets.delete(f"calendar.ics.{name}")
    rt.audit.record(p.username, "integration.calendar.remove", name, "ok" if removed else "missing")
    return {"ok": removed}


@router.get("/integrations/calendar/agenda")
async def agenda(day: str = "today", rt: JarvisRuntime = Depends(get_runtime),
                 _: Principal = Depends(require("calendar.read"))):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    cal = _get(rt, "calendar")
    today = datetime.now(ZoneInfo(rt.config.general.timezone)).date()
    return await cal.agenda(today + timedelta(days=1) if day == "tomorrow" else today)


# ---------------------------------------------------------------------------- email
class EmailSetup(BaseModel):
    auth: str = Field("password", pattern=r"^(password|google|microsoft)$")
    address: str = Field(min_length=3, max_length=200)
    password: str | None = Field(None, max_length=500, description="app password (auth=password only)")
    imap_host: str | None = None
    smtp_host: str | None = None
    display_name: str | None = None
    contacts: dict[str, str] | None = None


@router.put("/integrations/email")
def setup_email(body: EmailSetup, rt: JarvisRuntime = Depends(get_runtime),
                p: Principal = Depends(require("integrations.manage"))):
    cm = rt.config_manager
    cm.update("integrations.email.auth", body.auth)
    cm.update("integrations.email.imap_username", body.address.strip())
    for key in ("imap_host", "smtp_host", "display_name"):
        if getattr(body, key) is not None:
            cm.update(f"integrations.email.{key}", getattr(body, key) or None)
    if body.contacts is not None:
        cm.update("integrations.email.contacts", body.contacts)
    if body.password:
        rt.secrets.set("email.password", body.password)
    rt.audit.record(p.username, "integration.email.setup", body.address, "ok")
    return _get(rt, "email").status()


class EmailContacts(BaseModel):
    contacts: dict[str, str] = Field(max_length=100)


@router.get("/integrations/email/contacts")
def email_contacts(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("integrations.manage"))):
    """The names JARVIS can email by voice ("email mum saying…"). Addresses are personal data,
    so only the people who manage integrations see them."""
    return {"contacts": dict(rt.config.integrations.email.contacts)}


@router.put("/integrations/email/contacts")
def set_email_contacts(body: EmailContacts, rt: JarvisRuntime = Depends(get_runtime),
                       p: Principal = Depends(require("integrations.manage"))):
    from ..integrations.email import ADDRESS_RE

    contacts: dict[str, str] = {}
    for name, address in body.contacts.items():
        name, address = " ".join(name.split()).lower(), address.strip()
        if not 1 <= len(name) <= 40:
            raise HTTPException(400, "a contact's name must be 1 to 40 characters")
        if len(address) > 200 or not ADDRESS_RE.match(address):
            raise HTTPException(400, f"'{address}' is not an email address")
        contacts[name] = address
    rt.config_manager.update("integrations.email.contacts", contacts)
    rt.audit.record(p.username, "integration.email.contacts", None, "ok", {"count": len(contacts)})
    return {"contacts": contacts}


# ---------------------------------------------------------------------------- paired computers
class CompanionPair(BaseModel):
    name: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9 _-]+$")
    url: str = Field(min_length=8, max_length=200, pattern=r"^https?://")
    secret: str = Field(min_length=16, max_length=200)


@router.post("/integrations/companions")
async def pair_companion(body: CompanionPair, rt: JarvisRuntime = Depends(get_runtime),
                         p: Principal = Depends(require("integrations.manage"))):
    entries = [c.model_dump() for c in rt.config.integrations.companions if c.name != body.name]
    entries.append({"name": body.name, "url": body.url.rstrip("/")})
    rt.config_manager.update("integrations.companions", entries)
    rt.secrets.set(f"companion.{body.name}", body.secret.strip())
    comp = _get(rt, "companion")
    try:
        info = await comp.request(comp.pick(body.name), "GET", "/v1/info")
        result = {"ok": info.get("_status") == 200, "info": {k: v for k, v in info.items() if k != "_status"}}
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "message": str(exc)}
    rt.audit.record(p.username, "integration.companion.pair", body.name, "ok" if result["ok"] else "error")
    return result


@router.delete("/integrations/companions/{name}")
def unpair_companion(name: str, rt: JarvisRuntime = Depends(get_runtime),
                     p: Principal = Depends(require("integrations.manage"))):
    rt.config_manager.update("integrations.companions",
                             [c.model_dump() for c in rt.config.integrations.companions if c.name != name])
    rt.secrets.delete(f"companion.{name}")
    rt.audit.record(p.username, "integration.companion.unpair", name, "ok")
    return {"ok": True}


# ---------------------------------------------------------------------------- OAuth
class OAuthClient(BaseModel):
    client_id: str = Field(min_length=4, max_length=300)
    client_secret: str | None = Field(None, max_length=300)


@router.put("/oauth/{provider}/client")
def oauth_client(provider: str, body: OAuthClient, rt: JarvisRuntime = Depends(get_runtime),
                 p: Principal = Depends(require("integrations.manage"))):
    try:
        rt.oauth.set_client(provider, body.client_id, body.client_secret)
    except OAuthError as exc:
        raise HTTPException(404, str(exc)) from exc
    rt.audit.record(p.username, "oauth.client", provider, "ok")
    return {"ok": True, "redirect_uri": rt.oauth.redirect_uri()}


@router.post("/oauth/{provider}/start")
def oauth_start(provider: str, rt: JarvisRuntime = Depends(get_runtime),
                _: Principal = Depends(require("integrations.manage"))):
    try:
        return {"authorize_url": rt.oauth.start(provider), "redirect_uri": rt.oauth.redirect_uri()}
    except OAuthError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/oauth/callback", include_in_schema=False)
async def oauth_callback(request: Request, rt: JarvisRuntime = Depends(get_runtime)) -> HTMLResponse:
    """The provider redirects the owner's browser here. The one-time state ties it to a start."""
    q = request.query_params
    try:
        if "error" in q:
            raise OAuthError(f"The provider reported: {q['error']}")
        provider = await rt.oauth.complete(q.get("state", ""), q.get("code", ""))
        rt.audit.record("oauth", "oauth.connected", provider, "ok", ip=client_ip(request))
        msg = f"{provider.capitalize()} is connected. You can close this tab and return to the Control Centre."
    except OAuthError as exc:
        msg = str(exc)
    return HTMLResponse(f"<!doctype html><meta charset=utf-8><title>JARVIS</title>"
                        f"<body style='font-family:sans-serif;background:#0b0f14;color:#e6f7ff;padding:3em'>"
                        f"<h2 style='color:#00e5ff'>JARVIS</h2><p>{_escape(msg)}</p></body>")


class PastedUrl(BaseModel):
    url: str = Field(min_length=10, max_length=4000)


@router.post("/oauth/complete")
async def oauth_complete(body: PastedUrl, rt: JarvisRuntime = Depends(get_runtime),
                         p: Principal = Depends(require("integrations.manage"))) -> dict[str, Any]:
    try:
        provider = await rt.oauth.complete_from_url(body.url)
    except OAuthError as exc:
        raise HTTPException(400, str(exc)) from exc
    rt.audit.record(p.username, "oauth.connected", provider, "ok")
    return {"ok": True, "provider": provider}


@router.delete("/oauth/{provider}")
def oauth_disconnect(provider: str, rt: JarvisRuntime = Depends(get_runtime),
                     p: Principal = Depends(require("integrations.manage"))):
    try:
        res = rt.oauth.disconnect(provider)
    except OAuthError as exc:
        raise HTTPException(404, str(exc)) from exc
    rt.audit.record(p.username, "oauth.disconnected", provider, "ok")
    return res


def _escape(text: str) -> str:
    import html

    return html.escape(text)
