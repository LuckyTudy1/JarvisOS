"""jarvisd must stop promptly on SIGTERM (systemd stop/restart), even with dashboards connected."""

from __future__ import annotations

import asyncio
import os
import signal
import socket
import subprocess
import sys
import time

import httpx2 as httpx
import pytest
from websockets.asyncio.client import connect

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_sigterm_with_live_dashboard(tmp_path):
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "JARVIS__VOICE__ASR__ENGINE": "disabled", "JARVIS__VOICE__WAKE__ENGINE": "disabled",
           "JARVIS__VOICE__TTS__ENGINE": "tone", "JARVIS__SERVER__MDNS": "false",
           "JARVIS__UPDATES__AUTO_CHECK": "false"}
    env.pop("ANTHROPIC_API_KEY", None)
    proc = subprocess.Popen([sys.executable, "-m", "jarvis.main", "--data-dir", str(tmp_path), "--host", "127.0.0.1",
                             "--port", str(port), "--log-level", "WARNING"], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(120):
            try:
                if httpx.get(base + "/api/v1/health").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.25)
        code = httpx.get(base + "/api/v1/setup/status").json()["setup_code"]
        token = httpx.post(base + "/api/v1/setup", json={"setup_code": code, "username": "owner",
                                                         "password": "Shutdown-Test-42"}).json()["token"]

        async def scenario() -> float:
            async with connect(f"ws://127.0.0.1:{port}/api/v1/events?token={token}"):
                await asyncio.sleep(0.5)  # idle: no events flowing
                start = time.monotonic()
                proc.send_signal(signal.SIGTERM)
                while proc.poll() is None and time.monotonic() - start < 15:
                    await asyncio.sleep(0.1)
                return time.monotonic() - start

        elapsed = asyncio.run(scenario())
        assert proc.poll() is not None, "jarvisd ignored SIGTERM while a dashboard was connected"
        assert elapsed < 10
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
