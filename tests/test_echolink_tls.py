"""The encrypted Echo link: an Echo Dot holding EchoMuse credentials reaches JARVIS over wss://.

The "Dot" here dials the way EchoMuse firmware does (``device/internal/client/tlscreds.go``):
it trusts only the CA it was given, checks for the server name ``echomuse-controller``, and
sends its token in ``X-EM-Token``. The certificates are made the way EchoMuse's controller
makes them (``controller/em_pki.py``): a CA, and a server certificate it signed for that name.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import socket
import ssl
import subprocess
import sys
import time
from types import SimpleNamespace

import httpx2 as httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from websockets.asyncio.client import connect

from jarvis.devices.echolink_tls import EM_SERVER_NAME, check_certificate, tls_files
from jarvis.discovery import controller_properties

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process handling")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _pem(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def echomuse_pki(folder, server_name=EM_SERVER_NAME):
    """ca.pem, server.pem, server.key as an EchoMuse controller makes them (the CA key stays out)."""
    folder.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.UTC)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EchoMuse Controller CA")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=3650))
          .not_valid_after(now + dt.timedelta(days=365 * 25))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                       content_commitment=False, key_encipherment=False, data_encipherment=False,
                                       key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
          .sign(ca_key, hashes.SHA256()))
    key = ec.generate_private_key(ec.SECP256R1())
    leaf = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, server_name)]))
            .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=3650)).not_valid_after(now + dt.timedelta(days=365 * 25))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(server_name)]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    (folder / "ca.pem").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (folder / "server.pem").write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    (folder / "server.key").write_bytes(_pem(key))
    return folder


def dot_tls(ca_pem) -> ssl.SSLContext:
    """What an EchoMuse Dot trusts: only its pinned CA, for the name echomuse-controller."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cafile=str(ca_pem))
    return ctx


REGISTER = {"type": "register", "device_id": "biscuit-a1b2", "version": "2.28.0", "base_os": "emos",
            "board": "biscuit", "capabilities": ["mic", "speaker", "leds", "led_anim", "buttons", "audio_mix",
                                                 "identify_ring", "playback_start", "pairing"]}


async def dot_dial(port, ca_pem, token=None, after_register=None):
    """Dial /control like a paired Dot; return JARVIS's first reply type."""
    headers = {"X-EM-Token": token} if token else {}
    async with connect(f"wss://127.0.0.1:{port}/control", ssl=dot_tls(ca_pem), server_hostname=EM_SERVER_NAME,
                       additional_headers=headers, open_timeout=10) as ws:
        await ws.send(json.dumps(REGISTER))
        reply = json.loads(await asyncio.wait_for(ws.recv(), 10))
        if after_register:
            await after_register(ws)
        return reply["type"]


def start_jarvisd(tmp_path, port, tls_port, **extra_env):
    env = {**os.environ, "JARVIS__VOICE__ASR__ENGINE": "disabled", "JARVIS__VOICE__WAKE__ENGINE": "disabled",
           "JARVIS__VOICE__TTS__ENGINE": "tone", "JARVIS__SERVER__MDNS": "false",
           "JARVIS__UPDATES__AUTO_CHECK": "false", "JARVIS__DEVICES__ECHOLINK_TLS_PORT": str(tls_port),
           **extra_env}
    env.pop("ANTHROPIC_API_KEY", None)
    proc = subprocess.Popen([sys.executable, "-m", "jarvis.main", "--data-dir", str(tmp_path / "data"),
                             "--host", "127.0.0.1", "--port", str(port), "--log-level", "INFO"], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    for _ in range(160):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/api/v1/health", timeout=1).status_code == 200:
                return proc
        except httpx.HTTPError:
            pass
        if proc.poll() is not None:
            raise AssertionError(f"jarvisd exited: {proc.stderr.read()[-2000:]}")
        time.sleep(0.25)
    proc.kill()
    raise AssertionError("jarvisd didn't start")


def stop_jarvisd(proc) -> str:
    proc.terminate()
    try:
        _, err = proc.communicate(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        _, err = proc.communicate()
    return err


def test_a_dot_holding_echomuse_credentials_links_over_wss(tmp_path):
    pki = echomuse_pki(tmp_path / "data" / "echomuse-tls")
    (pki / "ca.pem").rename(tmp_path / "ca.pem")  # the CA stays on the "Dot", not with JARVIS
    ca = tmp_path / "ca.pem"
    port, tls_port = _free_port(), _free_port()
    proc = start_jarvisd(tmp_path, port, tls_port, JARVIS__DEVICES__REQUIRE_APPROVAL="false")
    try:
        async def scenario():
            async def talk(ws):
                # newer EchoMuse firmware reports playback starts; JARVIS ignores the message
                await ws.send(json.dumps({"type": "playback_started"}))
                await ws.send(json.dumps({"type": "volume_state", "level": 40}))
                await asyncio.sleep(0.3)

            assert await dot_dial(tls_port, ca, token="em-token-1", after_register=talk) == "ack"
            # its token is now remembered: another token, or none, is an impostor
            assert await dot_dial(tls_port, ca, token="someone-else") == "refused"
            assert await dot_dial(tls_port, ca, token=None) == "refused"
            assert await dot_dial(tls_port, ca, token="em-token-1") == "ack"

            # a Dot pinned to a different CA (another controller's) won't accept JARVIS's certificate
            other = echomuse_pki(tmp_path / "other")
            with pytest.raises(ssl.SSLCertVerificationError):
                await dot_dial(tls_port, other / "ca.pem", token="em-token-1")

        asyncio.run(scenario())

        # the encrypted port serves only the Echo link, never the Control Centre
        insecure = ssl.create_default_context()
        insecure.check_hostname, insecure.verify_mode = False, ssl.CERT_NONE
        r = httpx.get(f"https://127.0.0.1:{tls_port}/api/v1/health", verify=insecure, timeout=5)
        assert r.status_code == 404
        # and the plain port still serves everything as before
        assert httpx.get(f"http://127.0.0.1:{port}/api/v1/health", timeout=5).status_code == 200
        devices = httpx.get(f"http://127.0.0.1:{port}/api/v1/setup/status", timeout=5)
        assert devices.status_code == 200
    finally:
        err = stop_jarvisd(proc)
    assert "Encrypted Echo link (wss) on port" in err
    assert proc.returncode in (0, -15), err[-2000:]  # it stopped cleanly with the main server


def test_jarvis_starts_without_the_encrypted_link_when_its_port_is_taken(tmp_path):
    echomuse_pki(tmp_path / "data" / "echomuse-tls")
    port = _free_port()
    with socket.create_server(("127.0.0.1", 0)) as busy:  # say, the EchoMuse controller still running
        tls_port = busy.getsockname()[1]
        proc = start_jarvisd(tmp_path, port, tls_port)
        err = stop_jarvisd(proc)
    assert f"port {tls_port} is in use" in err and "EchoMuse controller" in err


def test_no_certificate_means_no_encrypted_link(tmp_path):
    port, tls_port = _free_port(), _free_port()
    proc = start_jarvisd(tmp_path, port, tls_port)
    try:
        with pytest.raises(OSError):
            socket.create_connection(("127.0.0.1", tls_port), timeout=2).close()
    finally:
        stop_jarvisd(proc)


def _rt(tmp_path, folder="echomuse-tls", port=8770, enabled=True):
    devices = SimpleNamespace(echolink_enabled=enabled, echolink_tls_port=port, echolink_tls_dir=folder)
    return SimpleNamespace(config=SimpleNamespace(devices=devices), paths=SimpleNamespace(data=tmp_path))


def test_which_certificates_are_used(tmp_path):
    assert tls_files(_rt(tmp_path)) is None  # nothing copied yet
    pki = echomuse_pki(tmp_path / "echomuse-tls")
    assert tls_files(_rt(tmp_path)) == (pki / "server.pem", pki / "server.key")
    assert tls_files(_rt(tmp_path, port=0)) is None
    assert tls_files(_rt(tmp_path, enabled=False)) is None
    elsewhere = echomuse_pki(tmp_path / "elsewhere")
    assert tls_files(_rt(tmp_path, folder=str(elsewhere))) == (elsewhere / "server.pem", elsewhere / "server.key")


def test_certificates_that_a_dot_would_reject_are_refused(tmp_path):
    wrong_name = echomuse_pki(tmp_path / "wrong", server_name="jarvis.local")
    assert "not echomuse-controller" in check_certificate(wrong_name / "server.pem", wrong_name / "server.key")
    good, other = echomuse_pki(tmp_path / "good"), echomuse_pki(tmp_path / "other")
    assert "can't be used together" in check_certificate(good / "server.pem", other / "server.key")
    assert check_certificate(good / "server.pem", good / "server.key") is None
    assert tls_files(_rt(tmp_path, folder=str(wrong_name))) is None


def test_mdns_advertises_the_encrypted_port_only_while_it_listens():
    rt = SimpleNamespace()
    assert controller_properties(rt, {"version": "x"}) == {"version": "x"}
    rt.echolink_tls_port = 8770
    assert controller_properties(rt, {"version": "x"}) == {"version": "x", "tls_port": "8770"}
