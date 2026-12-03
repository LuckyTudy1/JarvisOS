"""Shared test fixtures.

Everything here runs against software components and *simulated* hardware. Nothing in the
automated suite touches a physical Echo Dot.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

# Never let a developer's real credentials leak into tests.
for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "JARVIS_SECRET_KEY", "JARVIS_DATA_DIR"):
    os.environ.pop(var, None)

OWNER_PASSWORD = "Correct-Horse-42"


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    d = tmp_path / "jarvis-data"
    d.mkdir()
    return d


@pytest.fixture
def runtime(data_dir: Path):
    from jarvis.runtime import JarvisRuntime

    env = {"JARVIS__VOICE__ASR__ENGINE": "disabled", "JARVIS__VOICE__TTS__ENGINE": "tone",
           "JARVIS__VOICE__WAKE__ENGINE": "disabled", "JARVIS__SERVER__MDNS": "false",
           # tests start from a household that has done its first-run voice training
           "JARVIS__VOICE__INITIAL_TRAINING": "false"}
    rt = JarvisRuntime(data_dir, environ=env, configure_logs=False, enable_network_services=False)
    yield rt
    try:
        rt.db.close()
    except Exception:
        pass


@pytest.fixture
def client(runtime):
    from fastapi.testclient import TestClient

    from jarvis.app import create_app

    app = create_app(runtime)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def owner_client(client, runtime):
    r = client.post("/api/v1/setup", json={"setup_code": runtime.auth.setup_code, "username": "owner",
                                           "password": OWNER_PASSWORD, "pin": "4321"})
    assert r.status_code == 200, r.text
    client.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return client
