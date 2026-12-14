"""The systemd watchdog: gets a JARVIS that has hung, rather than crashed, restarted.

``jarvisd.service`` sets ``WatchdogSec=``. systemd then expects ``WATCHDOG=1`` on its notify
socket at least that often, and restarts the service when the messages stop. JARVIS sends them
from its event loop, so they stop when the loop is stuck (a deadlock, or a call that never
returns), not only when the process has died. A Raspberry Pi left on for months is exactly
where nobody would notice a hang otherwise.

Outside systemd (Docker, development, tests) none of this runs: systemd sets ``NOTIFY_SOCKET``
and ``WATCHDOG_USEC`` only when the unit asks for a watchdog.
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
from collections.abc import Mapping

log = logging.getLogger("jarvis.watchdog")


def notify(message: str, environ: Mapping[str, str]) -> bool:
    """Send one sd_notify message, e.g. ``WATCHDOG=1``. False when there's nowhere to send it."""
    path = environ.get("NOTIFY_SOCKET", "")
    if not path:
        return False
    if path.startswith("@"):  # an abstract socket
        path = "\0" + path[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_CLOEXEC) as sock:
            sock.connect(path)
            sock.sendall(message.encode())
        return True
    except OSError as exc:
        log.warning("couldn't tell systemd %r: %s", message, exc)
        return False


def interval(environ: Mapping[str, str]) -> float | None:
    """Seconds between heartbeats (half the watchdog time, as systemd advises), or None for no watchdog."""
    if not environ.get("NOTIFY_SOCKET"):
        return None
    pid = environ.get("WATCHDOG_PID")
    if pid and pid != str(os.getpid()):  # meant for another process
        return None
    try:
        usec = int(environ.get("WATCHDOG_USEC", ""))
    except ValueError:
        return None
    return usec / 2_000_000 if usec > 0 else None


async def heartbeat(environ: Mapping[str, str]) -> None:
    """Tell systemd JARVIS is responding, until cancelled."""
    every = interval(environ)
    if every is None:
        return
    log.info("systemd watchdog on: JARVIS is restarted if it stops responding for %.0f s", every * 2)
    notify("READY=1", environ)
    while True:
        notify("WATCHDOG=1", environ)
        await asyncio.sleep(every)
