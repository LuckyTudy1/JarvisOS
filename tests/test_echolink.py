"""Echo Link (EchoMuse wire contract) over real WebSockets, with the jarvis-device agent as the
device. This validates the protocol implementation in software; it is NOT a test of an Echo Dot.
"""

from __future__ import annotations

import asyncio
import json
import socket
import struct
import sys

import numpy as np
import pytest
import uvicorn

from fakes import FakeSTT, FakeTTS
from jarvis.devices import echolink
from jarvis.devices.echolink import EchoLinkConnection, hash_token
from jarvis_device.agent import AgentConfig, DeviceAgent, describe_led
from jarvis_device.audio import NullAudio, Playback


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def wait_for(cond, timeout=5.0, step=0.02):
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if cond():
            return True
        await asyncio.sleep(step)
    raise AssertionError("condition not met in time")


@pytest.fixture
async def server(runtime):
    from jarvis.app import create_app

    runtime.config_manager.update("voice.vad.start_timeout_seconds", 1.0)
    port = free_port()
    srv = uvicorn.Server(uvicorn.Config(create_app(runtime), host="127.0.0.1", port=port, log_level="warning",
                                        ws_ping_interval=20, ws_ping_timeout=30, lifespan="on"))
    task = asyncio.create_task(srv.serve())
    await wait_for(lambda: srv.started)
    await wait_for(lambda: runtime.voice.loaded)  # the voice service builds engines at start-up
    runtime.voice.stt = FakeSTT()
    runtime.voice.tts = FakeTTS()
    yield runtime, f"ws://127.0.0.1:{port}"
    srv.should_exit = True
    await asyncio.wait_for(task, 10)


async def start_agent(url, device_id="agent-test", token=None, mic_wav=None):
    agent = DeviceAgent(AgentConfig(controller=url, device_id=device_id, token=token, show_leds=False),
                        NullAudio(mic_wav, realtime=True))
    task = asyncio.create_task(agent.run_forever())
    return agent, task


async def stop_agent(task):
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass


def speech_like_wav(path, seconds_speech=0.8):
    import wave

    rng = np.random.default_rng(1)
    sil = rng.normal(0, 30, 4800)
    t = np.arange(int(16000 * seconds_speech)) / 16000
    voice = 6000 * np.sin(2 * np.pi * 220 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))
    pcm = np.concatenate([sil, voice, rng.normal(0, 30, 24000)]).astype(np.int16).tobytes()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm)
    return path


async def test_pairing_approval_then_link(server):
    rt, url = server
    agent, task = await start_agent(url)
    try:
        await wait_for(lambda: agent.state == "pending")
        row = rt.db.query_one("SELECT approved, link FROM devices WHERE id = 'agent-test'")
        assert row["approved"] == 0 and row["link"] == "native"
        assert rt.devices.get("agent-test") is None  # nothing processed while pending
        rt.devices.approve("agent-test")
        await wait_for(lambda: agent.state == "linked")
        await wait_for(lambda: rt.devices.get("agent-test") is not None)
        conn = rt.devices.get("agent-test")
        assert conn.link == "native" and {"mic", "speaker", "leds", "buttons", "music_channel"} <= conn.capabilities
        # standby LEDs arrive as an EchoMuse led_anim message
        await wait_for(lambda: agent.led is not None)
        assert agent.led["type"] == "led_anim" and agent.led["anim"]["pattern"] == "off"
    finally:
        await stop_agent(task)
    await wait_for(lambda: rt.devices.get("agent-test") is None)


async def test_buttons_volume_and_announcement(server):
    rt, url = server
    rt.config_manager.update("devices.require_approval", False)
    agent, task = await start_agent(url)
    try:
        await wait_for(lambda: agent.state == "linked" and rt.devices.get("agent-test") is not None)
        await wait_for(lambda: agent._data is not None)
        await asyncio.sleep(0.1)
        await agent.press("volume_up")
        await wait_for(lambda: any(m.get("type") == "volume_set" for m in agent.received))
        assert agent.volume == 60
        n = await rt.devices.announce("Dinner is ready.", "agent-test")
        assert n == 1
        await wait_for(lambda: agent.playback.speech_bytes > 0 and agent.playback.speech_streams >= 1)
        # mute from the device: JARVIS shows the muted LED state and ignores wakes
        await agent.press("mute")
        await wait_for(lambda: rt.devices.get("agent-test").muted)
        await wait_for(lambda: agent.led["anim"]["pattern"] == "solid" and agent.led["anim"]["colors"][0][0] > 0)
    finally:
        await stop_agent(task)


async def test_end_to_end_voice_turn_over_the_wire(server, tmp_path):
    rt, url = server
    rt.config_manager.update("devices.require_approval", False)
    said = []
    rt.events.subscribe("voice.say", lambda e: said.append(e.data["text"]))
    rt.voice.stt.transcripts.append(("set a timer for five minutes", 0.9))
    agent, task = await start_agent(url)
    try:
        await wait_for(lambda: agent.state == "linked" and agent._data is not None)
        await agent.press("action")  # action button = push to talk
        await wait_for(lambda: agent.mic_on)
        # now feed "speech" from the agent's microphone
        wav = speech_like_wav(tmp_path / "utt.wav")
        agent.audio._mic_pcm = __import__("wave").open(str(wav)).readframes(10 ** 6)
        await wait_for(lambda: said and said[-1] == "Timer set for 5 minutes.", timeout=8)
        assert len(rt.scheduler.list("timer")) == 1
        await wait_for(lambda: not agent.mic_on, timeout=5)  # mic closed after the turn
        conn = rt.devices.get("agent-test")
        assert conn.mic_frames > 5 and conn.mic_gaps == 0
        await wait_for(lambda: agent.playback.speech_streams >= 2)  # activation cue + reply
        # The agent declares a display, so it was told "Thinking…" while JARVIS worked, then cleared.
        assert {"type": "display", "text": "Thinking…"} in agent.received
        await wait_for(lambda: agent.display_text == "")
    finally:
        await stop_agent(task)


async def test_wrong_token_is_refused_and_token_cannot_be_dropped(server):
    rt, url = server
    rt.config_manager.update("devices.require_approval", False)
    agent, task = await start_agent(url, device_id="dot-1")
    await wait_for(lambda: agent.state == "linked")
    await stop_agent(task)
    token = rt.echolink.issue_token("dot-1")
    assert rt.db.scalar("SELECT token_hash FROM devices WHERE id='dot-1'") == hash_token(token)
    # wrong token: refused
    bad, task = await start_agent(url, device_id="dot-1", token="nope")
    await wait_for(lambda: bad.state == "refused")
    await stop_agent(task)
    # right token: linked, and now remembered as presented
    good, task = await start_agent(url, device_id="dot-1", token=token)
    await wait_for(lambda: good.state == "linked")
    await stop_agent(task)
    assert rt.echolink.token_state("dot-1")["presented"]
    # tokenless after presenting once: refused (impostor protection, as EchoMuse does)
    none, task = await start_agent(url, device_id="dot-1")
    await wait_for(lambda: none.state == "refused")
    await stop_agent(task)


def test_decide_rules(runtime):
    from jarvis.devices.echolink import EchoLinkHub
    from jarvis.devices.simulated import SimulatedDevice

    hub = EchoLinkHub(runtime)
    assert hub.decide("new-device", None) == "pending"          # unknown -> owner approval
    assert hub.decide("new-device", "random-token") == "pending"  # unknown token ignored, not trusted
    runtime.devices.record(SimulatedDevice("d1"), approved=True)
    assert hub.decide("d1", None) == "accept"
    tok = hub.issue_token("d1")
    assert hub.decide("d1", "wrong") == "refuse"
    assert hub.decide("d1", tok) == "accept"
    runtime.config_manager.update("devices.require_token", True)
    assert hub.decide("d1", None) == "pending"
    assert hub.decide("d1", tok) == "accept"


class _FakeWS:
    def __init__(self):
        self.text, self.binary = [], []

    async def send_text(self, t):
        self.text.append(json.loads(t))

    async def send_bytes(self, b):
        self.binary.append(b)

    async def close(self):
        pass


async def test_connection_frames_and_messages(runtime):
    from jarvis.devices.echolink import EchoLinkHub
    from jarvis.voice.audio import AudioClip
    from jarvis.voice.leds import animation_for

    hub = EchoLinkHub(runtime)
    ctl, data = _FakeWS(), _FakeWS()
    reg = {"type": "register", "device_id": "dot", "version": "1.2.3", "base_os": "emos", "board": "biscuit",
           "capabilities": ["mic", "speaker", "leds", "led_anim", "buttons", "audio_mix", "oww_trigger", "aec_hw_ref"]}
    conn = EchoLinkConnection(hub, ctl, reg, "192.168.1.50")
    conn.attach_data(data)
    assert conn.link == "echolink" and "aec" in conn.capabilities and "wake_on_device" not in conn.capabilities
    # speech: 0x02 frames at 48 kHz then 0x03
    await conn.play_audio(AudioClip(b"\x01\x00" * 16000, 16000))  # 1 s at 16 kHz -> 96000 bytes at 48 kHz
    assert {f[0] for f in data.binary[:-1]} == {echolink.SPEAKER_PCM} and data.binary[-1] == bytes([0x03])
    assert sum(len(f) - 1 for f in data.binary[:-1]) == 96000
    # music: 0x04 without EOS, then end_stream -> 0x05
    data.binary.clear()
    await conn.play_audio(AudioClip(b"\x00\x00" * 4800, 48000), channel="music")
    await conn.end_stream("music")
    assert data.binary[0][0] == echolink.MUSIC_PCM and data.binary[-1] == bytes([0x05])
    # flush
    await conn.stop_audio("all")
    assert [m["type"] for m in ctl.text[-2:]] == ["speaker_flush", "music_flush"]
    # LEDs
    await conn.set_led(animation_for("listening", runtime.config.leds.colours))
    assert ctl.text[-1]["type"] == "led_anim" and ctl.text[-1]["anim"]["pattern"] == "spin"
    # Status text is only sent to devices with a display: EchoMuse doesn't declare one
    await conn.show_status("Thinking…")
    assert conn.status_text == "Thinking…" and ctl.text[-1]["type"] == "led_anim" and "display" not in conn.capabilities
    await conn.set_led(animation_for("updating", runtime.config.leds.colours, progress=0.5))
    assert ctl.text[-1]["type"] == "leds" and sum(1 for led in ctl.text[-1]["leds"] if led["b"]) == 6
    # inbound: mic frames with a sequence gap, VAD end, button press/release, unknown messages
    got, ends, buttons = [], [], []
    conn.on_audio = lambda pcm: got.append(pcm)
    conn.on_listen_end = lambda no_speech: ends.append(no_speech)
    conn.on_button = lambda b, d: buttons.append(b)
    await conn.on_data(bytes([0x01]) + struct.pack(">H", 1) + b"\x00\x00" * 10)
    await conn.on_data(bytes([0x01]) + struct.pack(">H", 3) + b"\x00\x00" * 10)
    await conn.on_data(bytes([0x04]))
    await conn.on_data(bytes([0x05]))
    await conn.on_data(bytes([0x99, 1, 2]))  # unknown frame code: ignored
    assert len(got) == 2 and conn.mic_gaps == 1 and ends == [False, True]
    await conn.on_control({"type": "button", "clickType": 138, "down": True})
    await conn.on_control({"type": "button", "clickType": 138, "down": False})
    await conn.on_control({"type": "button", "clickType": 999, "down": True})
    await conn.on_control({"type": "something_new", "x": 1})
    assert buttons == ["action"]
    await conn.on_control({"type": "volume_state", "level": 35})
    assert conn.volume == 35


def test_agent_led_description_and_mixing():
    assert "spin" in describe_led({"type": "led_anim", "anim": {"pattern": "spin", "colors": [[0, 229, 255]]}})
    assert describe_led({"type": "leds", "leds": [{"id": i, "r": 0, "g": 0, "b": 9 if i < 3 else 0}
                                                  for i in range(12)]}) == "progress 3/12"
    pb = Playback()
    pb.push("music", (np.ones(100, dtype=np.int16) * 1000).tobytes())
    pb.push("speech", (np.ones(50, dtype=np.int16) * 1000).tobytes())
    out = np.frombuffer(pb.read(200), dtype=np.int16)
    assert out[0] == 1150 and out[60] == 1000  # music ducked under speech, then full level


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX process handling")
def test_device_agent_keeps_running_without_a_terminal(tmp_path):
    """As a systemd service the agent's stdin is /dev/null. It must connect and stay up, not quit."""
    import os
    import socket
    import subprocess
    import time

    import httpx2 as httpx

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "JARVIS__VOICE__ASR__ENGINE": "disabled", "JARVIS__VOICE__WAKE__ENGINE": "disabled",
           "JARVIS__VOICE__TTS__ENGINE": "tone", "JARVIS__SERVER__MDNS": "false", "JARVIS__UPDATES__AUTO_CHECK": "false"}
    env.pop("ANTHROPIC_API_KEY", None)
    server = subprocess.Popen([sys.executable, "-m", "jarvis.main", "--data-dir", str(tmp_path / "data"),
                               "--host", "127.0.0.1", "--port", str(port), "--log-level", "WARNING"], env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    agent = None
    try:
        base = f"http://127.0.0.1:{port}/api/v1"
        for _ in range(120):
            try:
                if httpx.get(base + "/health").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.25)
        code = httpx.get(base + "/setup/status").json()["setup_code"]
        token = httpx.post(base + "/setup", json={"setup_code": code, "username": "owner",
                                                  "password": "Agent-Test-Pass-42", "pin": "2468"}).json()["token"]
        agent = subprocess.Popen([sys.executable, "-m", "jarvis_device", "--null-audio", "--name", "kitchen-pi",
                                  "--controller", f"ws://127.0.0.1:{port}"],
                                 env={**env, "JARVIS_DEVICE_DIR": str(tmp_path / "agent")},
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        devices = []
        for _ in range(60):
            devices = httpx.get(base + "/devices", headers={"Authorization": f"Bearer {token}"}).json()
            if devices:
                break
            time.sleep(0.25)
        assert [(d["name"], d["approved"]) for d in devices] == [("kitchen-pi", False)]  # waiting for approval
        time.sleep(1)
        assert agent.poll() is None  # still running
    finally:
        for proc in (agent, server):
            if proc is not None:
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()


async def test_a_token_from_another_controller_is_remembered_once_approved(server):
    """A Dot set up by an EchoMuse controller presents that controller's token. JARVIS ignores
    it until the owner approves the Dot, then remembers it, so nobody can pose as the Dot."""
    rt, url = server
    agent, task = await start_agent(url, device_id="dot-em", token="from-echomuse")
    try:
        await wait_for(lambda: agent.state == "pending")
        assert not rt.echolink.token_state("dot-em").get("hash")  # nothing trusted before approval
        rt.devices.approve("dot-em")
        await wait_for(lambda: agent.state == "linked")
    finally:
        await stop_agent(task)
    assert rt.echolink.token_state("dot-em") == {"hash": hash_token("from-echomuse"), "presented": True}
    impostor, task = await start_agent(url, device_id="dot-em", token="guess")
    await wait_for(lambda: impostor.state == "refused")
    await stop_agent(task)
    tokenless, task = await start_agent(url, device_id="dot-em")
    await wait_for(lambda: tokenless.state == "refused")
    await stop_agent(task)
