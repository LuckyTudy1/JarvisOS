"""Request dependencies: runtime access, authentication and permission checks."""

from __future__ import annotations

from typing import Callable

from fastapi import Depends, HTTPException, Request, WebSocket, status

from ..runtime import JarvisRuntime
from ..security.auth import Principal

SESSION_COOKIE = "jarvis_session"


def get_runtime(request: Request) -> JarvisRuntime:
    return request.app.state.runtime


def _token_from(headers, cookies) -> str | None:
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return cookies.get(SESSION_COOKIE)


def get_principal(request: Request) -> Principal:
    rt: JarvisRuntime = request.app.state.runtime
    principal = rt.auth.authenticate(_token_from(request.headers, request.cookies))
    if principal is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required",
                            headers={"WWW-Authenticate": "Bearer"})
    return principal


def principal_for_websocket(ws: WebSocket) -> Principal | None:
    rt: JarvisRuntime = ws.app.state.runtime
    token = ws.query_params.get("token") or _token_from(ws.headers, ws.cookies)
    return rt.auth.authenticate(token)


def require(permission: str) -> Callable[..., Principal]:
    def dep(principal: Principal = Depends(get_principal)) -> Principal:
        if not principal.can(permission):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"permission '{permission}' required")
        return principal

    return dep


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None
