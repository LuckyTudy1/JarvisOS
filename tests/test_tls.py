"""Optional HTTPS: the Control Centre, its session cookie and a jarvis-device link over wss://."""

from __future__ import annotations

import asyncio
import datetime as dt
import ipaddress
import os
import socket
import ssl
import subprocess
import sys
import time

import httpx2 as httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process handling")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _self_signed(tmp_path):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "jarvis.local")])
    now = dt.datetime.now(dt.UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("jarvis.local"),
                                                        x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                           critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    cert_path, key_path = tmp_path / "cert.pem", tmp_path / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    return cert_path, key_path


def test_https_control_centre_and_wss_device(tmp_path):
    from jarvis_device.agent import AgentConfig, DeviceAgent
    from jarvis_device.audio import NullAudio

    cert, key = _self_signed(tmp_path)
    port = _free_port()
    base = f"https://127.0.0.1:{port}"
    env = {**os.environ, "JARVIS__VOICE__ASR__ENGINE": "disabled", "JARVIS__VOICE__WAKE__ENGINE": "disabled",
           "JARVIS__VOICE__TTS__ENGINE": "tone", "JARVIS__SERVER__MDNS": "false",
           "JARVIS__UPDATES__AUTO_CHECK": "false",
           "JARVIS__SERVER__TLS_CERTFILE": str(cert), "JARVIS__SERVER__TLS_KEYFILE": str(key)}
    env.pop("ANTHROPIC_API_KEY", None)
    data = tmp_path / "data"
    proc = subprocess.Popen([sys.executable, "-m", "jarvis.main", "--data-dir", str(data), "--host", "127.0.0.1",
                             "--port", str(port), "--log-level", "WARNING"], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    trust = ssl.create_default_context(cafile=str(cert))
    try:
        with httpx.Client(verify=trust) as http:
            for _ in range(240):  # up to a minute: JARVIS took 35 s to start on emulated ARM
                try:
                    if http.get(base + "/api/v1/health").status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.25)
            # plain HTTP to the same port is not served
            with pytest.raises(httpx.HTTPError):
                httpx.get(f"http://127.0.0.1:{port}/api/v1/health", timeout=3)
            code = http.get(base + "/api/v1/setup/status").json()["setup_code"]
            r = http.post(base + "/api/v1/setup", json={"setup_code": code, "username": "owner",
                                                         "password": "Tls-Test-Pass-42", "pin": "2468"})
            assert r.status_code == 200
            cookie = r.headers["set-cookie"].lower()
            assert "secure" in cookie and "httponly" in cookie and "samesite=strict" in cookie

            agent = DeviceAgent(AgentConfig(controller=f"wss://127.0.0.1:{port}", device_id="tls-agent",
                                            name="TLS test", cafile=str(cert), mic=False, speaker=False),
                                audio=NullAudio())

            async def connect_once() -> None:
                task = asyncio.create_task(agent.run_once())
                for _ in range(50):
                    await asyncio.sleep(0.1)
                    if agent.state in ("pending", "linked"):
                        break
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

            asyncio.run(connect_once())
            assert agent.state == "pending"  # reached JARVIS over wss:// and waits for approval
            devices = http.get(base + "/api/v1/devices").json()
            assert any(d["id"] == "tls-agent" for d in devices)
    finally:
        proc.terminate()
        try:
            proc.wait(15)
        except subprocess.TimeoutExpired:
            proc.kill()
