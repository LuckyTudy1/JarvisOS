"""FastAPI application factory."""

from __future__ import annotations

import importlib
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .paths import static_dir
from .runtime import JarvisRuntime
from .security.network import client_allowed

log = logging.getLogger("jarvis.app")

# Feature routers are optional modules: a missing module (e.g. during staged development or
# a minimal install) must not prevent the core from starting.
ROUTER_MODULES = [
    "jarvis.api.auth", "jarvis.api.system", "jarvis.api.terminal_api",
    "jarvis.api.assistant", "jarvis.api.voice", "jarvis.api.ai", "jarvis.api.scheduler",
    "jarvis.api.devices", "jarvis.api.integrations", "jarvis.api.automations",
    "jarvis.api.plugins", "jarvis.api.updates", "jarvis.devices.echolink", "jarvis.devices.native",
]

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; "
                               "connect-src 'self' ws: wss:; media-src 'self' blob: data:; frame-ancestors 'none'",
}


def create_app(runtime: JarvisRuntime | None = None, manage_lifecycle: bool = True) -> FastAPI:
    rt = runtime or JarvisRuntime()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if manage_lifecycle:
            await rt.start()
        try:
            yield
        finally:
            if manage_lifecycle:
                await rt.stop()

    app = FastAPI(title="JARVIS OS", version=__version__, lifespan=lifespan,
                  docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
    app.state.runtime = rt

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = request.client.host if request.client else None
        if not client_allowed(host, rt.config.server.allow_networks):
            return PlainTextResponse("JARVIS is only available on the local network.", status_code=403)
        if request.url.path.startswith("/api/") and not rt.api_limiter.allow(host or "?"):
            return JSONResponse({"detail": "rate limit exceeded"}, status_code=429,
                                headers={"Retry-After": f"{rt.api_limiter.retry_after(host or '?'):.0f}"})
        response = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        return response

    for mod_name in ROUTER_MODULES:
        try:
            mod = importlib.import_module(mod_name)
        except ModuleNotFoundError as exc:
            if exc.name == mod_name:
                continue
            raise
        router = getattr(mod, "router", None)
        if router is not None:
            app.include_router(router)

    _mount_dashboard(app, static_dir())
    return app


def _mount_dashboard(app: FastAPI, root: Path) -> None:
    index = root / "index.html"
    if (root / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    async def dashboard_root():
        if index.exists():
            return FileResponse(index)
        return PlainTextResponse("JARVIS OS is running. The Control Centre has not been built "
                                 "(run scripts/build_frontend.sh). API docs: /api/docs")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa_fallback(path: str):
        if path.startswith("api/"):
            return JSONResponse({"detail": "not found"}, status_code=404)
        candidate = (root / path).resolve()
        if candidate.is_file() and root.resolve() in candidate.parents:
            return FileResponse(candidate)
        if index.exists():
            return FileResponse(index)
        return JSONResponse({"detail": "not found"}, status_code=404)
