"""Authentication, first-run setup, users and API tokens."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..runtime import JarvisRuntime
from ..security.auth import AuthError, Principal
from ..security.network import is_loopback
from .deps import SESSION_COOKIE, client_ip, get_principal, get_runtime, require, require_reauth

router = APIRouter(prefix="/api/v1", tags=["auth"])


class SetupBody(BaseModel):
    setup_code: str
    username: str
    password: str
    pin: str | None = None


class LoginBody(BaseModel):
    username: str
    password: str


class Confirm(BaseModel):
    """The acting user's own password or PIN, re-entered for this change."""
    confirm_password: str | None = None
    confirm_pin: str | None = None


class UserCreate(Confirm):
    username: str
    password: str | None = None
    role: str = "member"
    display_name: str | None = None
    pin: str | None = None


class UserUpdate(Confirm):
    role: str | None = None
    disabled: bool | None = None
    display_name: str | None = None
    password: str | None = None
    pin: str | None = None


class TokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    days: int | None = 365


@router.get("/setup/status")
def setup_status(request: Request, rt: JarvisRuntime = Depends(get_runtime)):
    needed = not rt.auth.has_users()
    out = {"setup_required": needed, "version": rt.version, "assistant_name": rt.config.general.assistant_name}
    # The setup code is only ever revealed to the machine JARVIS runs on (and in its log).
    if needed and is_loopback(client_ip(request)):
        out["setup_code"] = rt.auth.setup_code
    return out


@router.post("/setup")
def setup(body: SetupBody, request: Request, response: Response, rt: JarvisRuntime = Depends(get_runtime)):
    try:
        user = rt.auth.setup_owner(body.setup_code, body.username, body.password, body.pin)
        token, _ = rt.auth.login(body.username, body.password, client_ip(request), request.headers.get("user-agent"))
    except AuthError as exc:
        rt.audit.record("anonymous", "setup", body.username, "denied", {"reason": str(exc)}, client_ip(request))
        raise HTTPException(400, str(exc)) from exc
    rt.audit.record(body.username, "setup", body.username, "ok", ip=client_ip(request))
    _set_cookie(response, token, rt, request)
    return {"user": user, "token": token}


@router.post("/auth/login")
def login(body: LoginBody, request: Request, response: Response, rt: JarvisRuntime = Depends(get_runtime)):
    try:
        token, user = rt.auth.login(body.username, body.password, client_ip(request),
                                    request.headers.get("user-agent"),
                                    rt.config.security.login_attempts_per_minute)
    except AuthError as exc:
        rt.audit.record(body.username or "?", "login", None, "denied", {"reason": str(exc)}, client_ip(request))
        raise HTTPException(401, str(exc)) from exc
    rt.audit.record(user["username"], "login", None, "ok", ip=client_ip(request))
    _set_cookie(response, token, rt, request)
    return {"user": user, "token": token}


def _set_cookie(response: Response, token: str, rt: JarvisRuntime, request: Request) -> None:
    # Secure (HTTPS-only) whenever the Control Centre is served over HTTPS (server.tls_certfile).
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https",
                        max_age=rt.config.security.session_ttl_minutes * 60)


@router.post("/auth/logout")
def logout(request: Request, response: Response, rt: JarvisRuntime = Depends(get_runtime),
           principal: Principal = Depends(get_principal)):
    auth = request.headers.get("authorization", "")
    token = auth[7:] if auth.lower().startswith("bearer ") else request.cookies.get(SESSION_COOKIE)
    if token:
        rt.auth.logout(token)
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


@router.get("/auth/me")
def me(principal: Principal = Depends(get_principal), rt: JarvisRuntime = Depends(get_runtime)):
    data = principal.to_dict()
    if principal.user_id:
        data["user"] = rt.auth.get_user(principal.user_id)
    return data


def _confirm_identity(rt: JarvisRuntime, principal: Principal, body: Confirm) -> None:
    """Changing your own password or PIN needs the current password or PIN, so a borrowed session can't."""
    ok = principal.user_id is not None and (
        (body.confirm_password and rt.auth.verify_password(principal.user_id, body.confirm_password))
        or (body.confirm_pin and rt.auth.verify_pin(principal.user_id, body.confirm_pin)))
    if not ok:
        rt.audit.record(principal.username, "reauth", "failed", "denied")
        raise HTTPException(401, "enter your current password or PIN to change it")


def _guard_owner_account(rt: JarvisRuntime, principal: Principal, user_id: int) -> None:
    try:
        target = rt.auth.get_user(user_id)
    except AuthError as exc:
        raise HTTPException(404, "no such user") from exc
    if target and target.get("role") == "owner" and principal.role != "owner":
        raise HTTPException(403, "only an owner can change or remove an owner's account")


@router.get("/users")
def list_users(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("users.manage"))):
    return rt.auth.list_users()


@router.post("/users")
def create_user(body: UserCreate, request: Request, rt: JarvisRuntime = Depends(get_runtime),
                principal: Principal = Depends(require("users.manage"))):
    if body.role == "owner" and principal.role != "owner":
        raise HTTPException(403, "only an owner can create another owner")
    require_reauth(rt, principal, body.confirm_password, body.confirm_pin)
    try:
        user = rt.auth.create_user(body.username, body.password, body.role, body.display_name, body.pin)
    except AuthError as exc:
        raise HTTPException(400, str(exc)) from exc
    rt.audit.record(principal.username, "users.create", body.username, details={"role": body.role},
                    ip=client_ip(request))
    return user


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserUpdate, request: Request, rt: JarvisRuntime = Depends(get_runtime),
                principal: Principal = Depends(get_principal)):
    self_edit = principal.user_id == user_id and body.role is None and body.disabled is None
    if not self_edit and not principal.can("users.manage"):
        raise HTTPException(403, "permission 'users.manage' required")
    if body.role == "owner" and principal.role != "owner":
        raise HTTPException(403, "only an owner can grant the owner role")
    if self_edit:
        if body.password is not None or body.pin is not None:
            _confirm_identity(rt, principal, body)
    else:
        _guard_owner_account(rt, principal, user_id)
        require_reauth(rt, principal, body.confirm_password, body.confirm_pin)
    try:
        user = rt.auth.update_user(user_id, role=body.role, disabled=body.disabled, display_name=body.display_name,
                                   password=body.password, pin=body.pin)
    except AuthError as exc:
        raise HTTPException(400, str(exc)) from exc
    changed = body.model_dump(exclude_none=True, exclude={"confirm_password", "confirm_pin"})
    rt.audit.record(principal.username, "users.update", str(user_id), details=changed, ip=client_ip(request))
    return user


@router.delete("/users/{user_id}")
def delete_user(user_id: int, body: Confirm, request: Request, rt: JarvisRuntime = Depends(get_runtime),
                principal: Principal = Depends(require("users.manage"))):
    if principal.user_id == user_id:
        raise HTTPException(400, "you can't delete your own account")
    _guard_owner_account(rt, principal, user_id)
    require_reauth(rt, principal, body.confirm_password, body.confirm_pin)
    try:
        user = rt.auth.get_user(user_id)
        rt.auth.delete_user(user_id)
    except AuthError as exc:
        raise HTTPException(400, str(exc)) from exc
    granted = rt.config.security.personal_data_users
    if user["username"] in granted:  # a later account with the same name must not inherit it
        rt.config_manager.update("security.personal_data_users", [u for u in granted if u != user["username"]])
    rt.audit.record(principal.username, "users.delete", str(user_id), ip=client_ip(request))
    return {"ok": True}


@router.get("/tokens")
def list_tokens(rt: JarvisRuntime = Depends(get_runtime), principal: Principal = Depends(get_principal)):
    if principal.user_id is None:
        return []
    return rt.auth.list_api_tokens(principal.user_id)


@router.post("/tokens")
def create_token(body: TokenCreate, request: Request, rt: JarvisRuntime = Depends(get_runtime),
                 principal: Principal = Depends(get_principal)):
    if principal.user_id is None or principal.kind != "user":
        raise HTTPException(403, "log in with a password to create API tokens")
    token = rt.auth.create_api_token(principal.user_id, body.name, body.days)
    rt.audit.record(principal.username, "tokens.create", body.name, ip=client_ip(request))
    return {"token": token, "note": "Shown once. Store it somewhere safe."}


@router.delete("/tokens/{token_id}")
def revoke_token(token_id: int, request: Request, rt: JarvisRuntime = Depends(get_runtime),
                 principal: Principal = Depends(get_principal)):
    if principal.user_id is None or not rt.auth.revoke_api_token(principal.user_id, token_id):
        raise HTTPException(404, "no such token")
    rt.audit.record(principal.username, "tokens.revoke", str(token_id), ip=client_ip(request))
    return {"ok": True}
