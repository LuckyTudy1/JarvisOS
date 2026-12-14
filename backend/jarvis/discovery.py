"""mDNS (zeroconf) advertisement on the local network.

* ``_emcontroller._tcp`` - lets Echo Dots running EchoMuse (and ``jarvis-device`` agents) find
  JARVIS without typing an address.
* ``_jarvis._tcp`` - lets the companion app and the CLI find the Control Centre.

Nothing is advertised when JARVIS is bound to loopback only, when ``server.mdns`` is false, or
in tests. mDNS is link-local: it is never visible outside the home network.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from typing import Any

from . import __version__
from .services import Service

log = logging.getLogger("jarvis.discovery")

CONTROLLER_TYPE = "_emcontroller._tcp.local."
RECHECK_SECONDS = 30.0  # how often to look for a new or changed local network address
JARVIS_TYPE = "_jarvis._tcp.local."


def lan_addresses() -> list[str]:
    """Best-effort list of this host's private IPv4 addresses (no packets are sent)."""
    found: list[str] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.168.255.255", 1))  # UDP connect only selects a route
            found.append(s.getsockname()[0])
        except OSError:
            pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    out = []
    for a in found:
        ip = ipaddress.ip_address(a)
        if ip.is_private and not ip.is_loopback and a not in out:
            out.append(a)
    return out


def controller_properties(rt, base: dict[str, str]) -> dict[str, str]:
    """TXT properties for ``_emcontroller._tcp``. Echo Dots without EchoMuse credentials dial
    plain ws:// on the advertised port; Dots holding them dial wss:// on ``tls_port``, which is
    only advertised while the encrypted Echo link is listening (devices/echolink_tls.py)."""
    props = dict(base)
    tls_port = getattr(rt, "echolink_tls_port", None)
    if tls_port:
        props["tls_port"] = str(tls_port)
    return props


class MdnsService(Service):
    name = "mdns"
    description = "Advertises JARVIS on the local network (mDNS)"

    def __init__(self, rt):
        self.rt = rt
        self._zc = None
        self._infos: list[Any] = []
        self.addresses: list[str] = []
        self.detail = "not started"
        self._enabled = False

    def _port(self) -> int:
        return int(getattr(self.rt, "listen_port", None) or self.rt.config.server.port)

    async def start(self) -> None:
        cfg = self.rt.config.server
        if not cfg.mdns or not self.rt.enable_network_services:
            self.detail = "disabled"
            return
        if cfg.host in ("127.0.0.1", "::1", "localhost"):
            self.detail = "not advertised: JARVIS is bound to this computer only"
            return
        self._enabled = True
        await self._advertise()

    async def run(self) -> None:
        if not self._enabled:
            await asyncio.Event().wait()
        # After a power cut a Raspberry Pi usually starts before the router has given it an
        # address, and a router can hand out a different address later. Without this check the
        # Dot could not find JARVIS until someone restarted it.
        while True:
            await asyncio.sleep(RECHECK_SECONDS)
            now = lan_addresses()
            if now != self.addresses or (now and self._zc is None):
                if now != self.addresses:
                    log.info("mDNS: local network address now %s", ", ".join(now) or "none")
                await self._withdraw()
                await self._advertise()

    async def stop(self) -> None:
        await self._withdraw()

    async def _advertise(self) -> None:
        cfg = self.rt.config.server
        self.addresses = lan_addresses()
        if not self.addresses:
            self.detail = "waiting for a local network address"
            return
        from zeroconf import ServiceInfo
        from zeroconf.asyncio import AsyncZeroconf

        port = self._port()
        packed = [socket.inet_aton(a) for a in self.addresses]
        server = f"{cfg.hostname}.local."
        props = {"version": __version__}
        if cfg.tls_certfile:
            props["tls"] = "1"  # JARVIS's own clients then use https:// and wss:// (unknown keys are ignored)
        self._infos = [ServiceInfo(JARVIS_TYPE, f"JARVIS.{JARVIS_TYPE}", addresses=packed, port=port,
                                   properties={**props, "path": "/"}, server=server)]
        if self.rt.config.devices.echolink_enabled:
            self._infos.append(ServiceInfo(CONTROLLER_TYPE, f"JARVIS.{CONTROLLER_TYPE}", addresses=packed, port=port,
                                           properties=controller_properties(self.rt, props), server=server))
        try:
            self._zc = AsyncZeroconf()
            for info in self._infos:
                await self._zc.async_register_service(info, allow_name_change=True)
        except OSError as exc:
            # The network is not ready, or an interface went away while zeroconf was opening
            # its sockets. That is not a fault in JARVIS, so try again rather than crash.
            await self._withdraw()
            self.detail = f"could not advertise yet ({exc}); trying again every {RECHECK_SECONDS:.0f} s"
            log.warning("mDNS: %s", self.detail)
            return
        self.detail = f"advertising {server} on {', '.join(self.addresses)} port {port}"
        log.info("mDNS: %s", self.detail)

    async def _withdraw(self) -> None:
        zc, self._zc = self._zc, None
        if zc is None:
            return
        for info in self._infos:
            try:
                await zc.async_unregister_service(info)
            except Exception:  # noqa: BLE001
                log.debug("mDNS unregister error", exc_info=True)
        try:
            await zc.async_close()
        except Exception:  # noqa: BLE001
            log.debug("mDNS shutdown error", exc_info=True)

    async def health(self) -> dict[str, Any]:
        return {"ok": True, "detail": self.detail, "addresses": self.addresses}
