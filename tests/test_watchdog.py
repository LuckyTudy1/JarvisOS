"""The systemd watchdog heartbeat (jarvis/watchdog.py), against a stand-in for systemd's notify socket."""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from jarvis import watchdog

ROOT = Path(__file__).resolve().parents[1]


class FakeSystemd:
    """A datagram socket where systemd would listen, recording what arrives and when."""

    def __init__(self, path: str):
        self.address = path
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.sock.bind(("\0" + path[1:]) if path.startswith("@") else path)
        self.sock.setblocking(False)
        self.received: list[tuple[float, str]] = []

    def drain(self) -> list[str]:
        while True:
            try:
                self.received.append((time.monotonic(), self.sock.recv(4096).decode()))
            except BlockingIOError:
                return [m for _, m in self.received]

    def close(self) -> None:
        self.sock.close()


@pytest.fixture
def systemd(tmp_path):
    fake = FakeSystemd(str(tmp_path / "notify"))
    yield fake
    fake.close()


def test_no_watchdog_outside_systemd():
    assert watchdog.interval({}) is None
    assert watchdog.interval({"WATCHDOG_USEC": "120000000"}) is None  # no socket to send to
    assert watchdog.notify("WATCHDOG=1", {}) is False


def test_interval_is_half_the_watchdog_time():
    env = {"NOTIFY_SOCKET": "/run/systemd/notify", "WATCHDOG_USEC": "120000000"}
    assert watchdog.interval(env) == 60
    assert watchdog.interval({**env, "WATCHDOG_PID": str(os.getpid())}) == 60
    assert watchdog.interval({**env, "WATCHDOG_PID": "1"}) is None  # meant for another process
    assert watchdog.interval({**env, "WATCHDOG_USEC": "nonsense"}) is None
    assert watchdog.interval({**env, "WATCHDOG_USEC": "0"}) is None


def test_notify_reaches_an_abstract_socket(tmp_path):
    fake = FakeSystemd(f"@jarvis-test-{os.getpid()}")
    try:
        assert watchdog.notify("WATCHDOG=1", {"NOTIFY_SOCKET": fake.address})
        assert fake.drain() == ["WATCHDOG=1"]
    finally:
        fake.close()


def test_notify_failure_is_not_fatal(tmp_path):
    assert watchdog.notify("WATCHDOG=1", {"NOTIFY_SOCKET": str(tmp_path / "missing")}) is False


async def test_heartbeat_stops_while_the_event_loop_is_stuck(systemd):
    env = {"NOTIFY_SOCKET": systemd.address, "WATCHDOG_USEC": "100000"}  # heartbeat every 0.05 s
    task = asyncio.create_task(watchdog.heartbeat(env))
    try:
        await asyncio.sleep(0.3)
        messages = systemd.drain()
        assert messages[0] == "READY=1" and messages.count("WATCHDOG=1") >= 4
        before = len(messages)
        time.sleep(0.5)  # the event loop is stuck: nothing may be sent
        assert len(systemd.drain()) == before
        await asyncio.sleep(0.2)
        assert len(systemd.drain()) > before  # and it resumes once the loop does
    finally:
        task.cancel()


def test_runtime_runs_the_heartbeat_only_under_a_systemd_watchdog(data_dir, systemd):
    from jarvis.runtime import JarvisRuntime

    base = {"JARVIS__VOICE__ASR__ENGINE": "disabled", "JARVIS__VOICE__TTS__ENGINE": "tone",
            "JARVIS__VOICE__WAKE__ENGINE": "disabled", "JARVIS__SERVER__MDNS": "false"}
    for env, expected in ((base, False), ({**base, "NOTIFY_SOCKET": systemd.address, "WATCHDOG_USEC": "120000000"}, True)):
        rt = JarvisRuntime(data_dir, environ=env, configure_logs=False, enable_network_services=False)
        try:
            assert ("watchdog" in rt.supervisor._services) is expected
        finally:
            rt.db.close()


def test_jarvisd_feeds_the_watchdog_as_a_real_process(tmp_path, systemd):
    """What systemd sees: jarvisd started with a watchdog says it's ready and keeps saying it's alive."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("JARVIS", "ANTHROPIC", "NOTIFY", "WATCHDOG"))}
    env.update({"JARVIS_DATA_DIR": str(tmp_path / "data"), "PYTHONPATH": str(ROOT / "backend"),
                "JARVIS__VOICE__ASR__ENGINE": "disabled", "JARVIS__VOICE__TTS__ENGINE": "tone",
                "JARVIS__VOICE__WAKE__ENGINE": "disabled", "JARVIS__SERVER__MDNS": "false",
                "JARVIS__DEVICES__ECHOLINK_TLS_PORT": "0",
                "NOTIFY_SOCKET": systemd.address, "WATCHDOG_USEC": "2000000"})  # heartbeat every second
    proc = subprocess.Popen([sys.executable, "-m", "jarvis.main", "--host", "127.0.0.1", "--port", str(port),
                             "--log-level", "WARNING"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and systemd.drain().count("WATCHDOG=1") < 6:
            assert proc.poll() is None, proc.stderr.read().decode()[-2000:]
            time.sleep(0.2)
        messages = systemd.drain()
        assert "READY=1" in messages and messages.count("WATCHDOG=1") >= 6
        # About one a second: half of WATCHDOG_USEC. Averaged over the run, because the times are
        # when this test read them, and on a busy or emulated machine one late read bunches two
        # heartbeats together (seen on 64-bit ARM under QEMU).
        beats = [t for t, m in systemd.received if m == "WATCHDOG=1"]
        mean = (beats[-1] - beats[0]) / (len(beats) - 1)
        assert 0.5 < mean < 1.6, [round(b - beats[0], 2) for b in beats]
    finally:
        proc.terminate()
        proc.wait(timeout=30)
