"""The encrypted Echo link: ``wss://`` for Echo Dots that hold EchoMuse link credentials.

EchoMuse's setup wizard, and approving a Dot in the EchoMuse controller, give the Dot a CA
certificate and a token. From then on the Dot dials **only** ``wss://``, at the ``tls_port``
the controller advertises by mDNS, and accepts only a server certificate signed by that CA
with the DNS name ``echomuse-controller`` (EchoMuse ``device/internal/client/tlscreds.go``).
A Dot like that never dials JARVIS's plain ``ws://`` port.

So JARVIS can present the EchoMuse controller's own server certificate. The owner copies
``server.pem`` and ``server.key`` from the EchoMuse controller's ``tls`` folder into
``<data dir>/echomuse-tls/`` (``devices.echolink_tls_dir``). JARVIS then listens on
``devices.echolink_tls_port`` (8770, EchoMuse's default) and advertises it. Nothing on the
Dot changes, and its link stays encrypted. The listener serves only the Echo Link (``/control``
and ``/data``), never the Control Centre. JARVIS doesn't need, and never asks for, the CA's
private key.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import ssl
from pathlib import Path
from typing import Any

log = logging.getLogger("jarvis.devices.echolink")

EM_SERVER_NAME = "echomuse-controller"  # the DNS name an EchoMuse Dot checks for


def tls_files(rt) -> tuple[Path, Path] | None:
    """``(server.pem, server.key)`` if the encrypted Echo link is set up and usable, else None."""
    cfg = rt.config.devices
    if not cfg.echolink_enabled or not cfg.echolink_tls_port:
        return None
    folder = Path(cfg.echolink_tls_dir).expanduser()
    if not folder.is_absolute():
        folder = rt.paths.data / folder
    cert, key = folder / "server.pem", folder / "server.key"
    if not (cert.is_file() and key.is_file()):
        return None
    problem = check_certificate(cert, key)
    if problem:
        log.error("Encrypted Echo link not started: %s (%s)", problem, folder)
        return None
    return cert, key


def check_certificate(cert: Path, key: Path) -> str | None:
    """Why this certificate and key can't serve EchoMuse Dots, or None if they can."""
    try:
        ssl.create_default_context(ssl.Purpose.CLIENT_AUTH).load_cert_chain(str(cert), str(key))
    except (OSError, ssl.SSLError) as exc:
        return f"server.pem and server.key can't be used together: {exc}"
    try:
        from cryptography import x509

        c = x509.load_pem_x509_certificate(cert.read_bytes())
        names = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(
            x509.DNSName)
    except Exception as exc:  # noqa: BLE001 - any parse failure means the same thing to the owner
        return f"server.pem isn't a certificate JARVIS can read: {exc}"
    if EM_SERVER_NAME not in names:
        return (f"server.pem is for {', '.join(names) or 'no name'}, not {EM_SERVER_NAME}: "
                "copy the EchoMuse controller's own server.pem and server.key")
    return None


def bind(host: str, port: int) -> socket.socket | None:
    """Listen on the encrypted Echo link's port now, so a busy port is known before mDNS starts."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    try:
        return socket.create_server((host, port), family=family)
    except OSError as exc:
        log.error("Encrypted Echo link not started: port %d is in use or not allowed (%s). If the EchoMuse "
                  "controller is still running on this computer, stop it: Echo Dots that hold EchoMuse "
                  "credentials can't reach JARVIS until this port is free.", port, exc)
        return None


def make_server(rt, host: str, log_level: str) -> tuple[Any, socket.socket] | None:
    """A second uvicorn server for the encrypted Echo link, and its listening socket, or None."""
    files = tls_files(rt)
    if files is None:
        return None
    port = rt.config.devices.echolink_tls_port
    sock = bind(host, port)
    if sock is None:
        return None

    import uvicorn
    from fastapi import FastAPI

    from .echolink import router

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(router)  # /control and /data only
    app.state.runtime = rt

    class EchoLinkTlsServer(uvicorn.Server):
        @contextlib.contextmanager
        def capture_signals(self):  # the main server handles signals and stops this one
            yield

    config = uvicorn.Config(app, host=host, port=port, log_level=log_level, lifespan="off", proxy_headers=False,
                            access_log=False, ws_ping_interval=20, ws_ping_timeout=30,
                            ssl_certfile=str(files[0]), ssl_keyfile=str(files[1]))
    rt.echolink_tls_port = port
    log.info("Encrypted Echo link (wss) on port %d, with the EchoMuse controller's certificate", port)
    return EchoLinkTlsServer(config), sock


async def serve_with(main_server, tls_server, sock: socket.socket) -> None:
    """Run the main server and the encrypted Echo link until the main server stops."""

    async def tls() -> None:
        try:
            await tls_server.serve(sockets=[sock])
        except SystemExit:  # uvicorn's way of saying it couldn't start; JARVIS carries on without it
            log.error("Encrypted Echo link stopped: it couldn't start")

    task = asyncio.create_task(tls())
    try:
        await main_server.serve()
    finally:
        tls_server.should_exit = True
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(task, 10)
