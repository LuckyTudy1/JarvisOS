"""Private listening (EchoMuse ``docs/listening.md``): the Echo Dot hears "Jarvis" itself and sends
no audio until it does. These tests play the Dot's side of the protocol in software. They check
JARVIS's half of it; they are NOT a test of an Echo Dot.
"""

from __future__ import annotations

import asyncio
import json
import struct

import numpy as np
import pytest

from fakes import FakeSTT, FakeTTS
from jarvis.devices import echolink
from jarvis.devices.echolink import EchoLinkConnection, EchoLinkHub, SessionRouter
from jarvis.voice.audio import to_bytes

# Some of the capabilities current EchoMuse firmware always announces (upstream 45263e3).
DOT_CAPS = ["mic", "speaker", "leds", "led_anim", "buttons", "button_hold", "audio_mix", "aec_hw_ref",
            "oww_shadow", "oww_trigger", "oww_local_only", "wake_cue", "wake_word_off", "playback_start"]


def tone(seconds: float, freq: float = 300.0, amp: float = 8000) -> bytes:
    t = np.arange(int(seconds * 16000)) / 16000
    return to_bytes(np.sin(2 * np.pi * freq * t) * amp)


def silence(seconds: float) -> bytes:
    return to_bytes(np.random.default_rng(0).normal(0, 30, int(seconds * 16000)))


def session_frames(session: int, pcm: bytes, chunk: int = 2560) -> list[bytes]:
    """``[0x07][session u32 BE][seq u16 BE][pcm]`` in 80 ms frames, as the Dot sends them."""
    return [struct.pack(">BIH", 0x07, session, i & 0xFFFF) + pcm[off:off + chunk]
            for i, off in enumerate(range(0, len(pcm), chunk))]


def mic_frames(pcm: bytes, chunk: int = 2560) -> list[bytes]:
    return [struct.pack(">BH", 0x01, i & 0xFFFF) + pcm[off:off + chunk]
            for i, off in enumerate(range(0, len(pcm), chunk))]


class FakeWS:
    def __init__(self):
        self.text: list[dict] = []
        self.binary: list[bytes] = []

    async def send_text(self, t):
        self.text.append(json.loads(t))

    async def send_bytes(self, b):
        self.binary.append(b)

    async def close(self):
        pass

    def sent(self, kind: str) -> list[dict]:
        return [m for m in self.text if m.get("type") == kind]


class Dot:
    """The Dot's end of the link: what it sends JARVIS and what JARVIS sent it."""

    def __init__(self, conn: EchoLinkConnection, ctl: FakeWS, data: FakeWS):
        self.conn, self.ctl, self.data = conn, ctl, data

    async def say(self, **msg):
        await self.conn.on_control(msg)

    async def send(self, frames: list[bytes]):
        for f in frames:
            await self.conn.on_data(f)

    def sent(self, kind: str) -> list[dict]:
        return self.ctl.sent(kind)


@pytest.fixture
async def rig(runtime):
    stt, tts = FakeSTT(), FakeTTS()

    def fakes(*_):  # changing a wake setting rebuilds the speech engines; keep the test doubles
        runtime.voice.stt, runtime.voice.tts = stt, tts

    runtime.voice.build()
    fakes()
    runtime.config_manager.on_change(fakes)
    # the test runtime starts with the wake word off; JARVIS's default is on
    runtime.config_manager.update("voice.wake.engine", "openwakeword")
    runtime.config_manager.update("voice.vad.start_timeout_seconds", 1.0)
    hub = getattr(runtime, "echolink", None) or EchoLinkHub(runtime)
    said: list[str] = []
    runtime.events.subscribe("voice.say", lambda e: said.append(e.data["text"]))

    async def connect(device_id: str = "dot-kitchen", caps=DOT_CAPS, report: str | None = "local") -> Dot:
        ctl, data = FakeWS(), FakeWS()
        reg = {"type": "register", "device_id": device_id, "board": "biscuit", "base_os": "emos",
               "version": "2.30.0", "capabilities": list(caps)}
        conn = EchoLinkConnection(hub, ctl, reg, "192.168.1.50")
        conn.attach_data(data)
        await hub.admit(conn)
        dot = Dot(conn, ctl, data)
        if report:
            await dot.say(type="listen_state", state=report)
        return dot

    return runtime, connect, said


async def settle(rt, device_id):
    pipe = rt.devices.pipeline(device_id)
    if pipe and pipe._task:
        await pipe._task
    for _ in range(20):
        await asyncio.sleep(0)


# ---------------------------------------------------------------------------- negotiation
async def test_the_dot_is_told_to_listen_itself_and_nothing_starts_until_it_says_it_is(rig):
    rt, connect, _ = rig
    dot = await connect(report=None)
    assert dot.conn.private and dot.conn.has("wake_on_device") and not dot.conn.host_wake
    ack = dot.sent("ack")[0]
    assert ack["features"] == ["listen_session"] and ack["device_id"] == "dot-kitchen"
    config = dot.sent("config")
    # owwOnDevice is a string in EchoMuse's config message. A JSON true would make the Dot's Go
    # decoder reject the whole message, so none of these settings would arrive.
    assert config[0] == {"type": "config", "owwOnDevice": "on", "owwThreshold": 0.5, "owwMinFrames": 2,
                         "wakeSound": False, "owwModel": "hey_jarvis_v0.1"}  # JARVIS's chime only
    assert isinstance(config[0]["owwOnDevice"], str)
    assert config[1] == {"type": "config", "wakeWordEnabled": True}
    # the Dot hasn't reported yet: JARVIS starts nothing, so nothing can stream
    assert not dot.sent("mic_start") and dot.conn.wake_word() == {"mode": "waiting"}
    await dot.say(type="listen_state", state="stream")  # still switching over
    assert not dot.sent("mic_start")
    await dot.say(type="listen_state", state="local")
    assert dot.sent("mic_start") == [{"type": "mic_start"}]  # its own listening, which sends nothing
    assert dot.conn.wake_word() == {"mode": "private"} and dot.conn.info()["wake_word"] == {"mode": "private"}
    await dot.say(type="listen_state", state="local")  # repeated after every ack: nothing new
    assert len(dot.sent("mic_start")) == 1


async def test_a_dot_that_cannot_run_its_wake_word_is_button_only_and_never_streams(rig):
    rt, connect, _ = rig
    events = []
    rt.events.subscribe("device.listening", lambda e: events.append(e.data))
    dot = await connect(report="degraded")
    assert not dot.sent("mic_start")
    assert dot.conn.wake_word() == {"mode": "button_only", "reason": ""}
    await dot.say(type="listen_state", state="degraded", reason="wake word model missing")
    assert dot.conn.wake_word() == {"mode": "button_only", "reason": "wake word model missing"}
    await asyncio.sleep(0.05)
    assert events[-1] == {"device_id": "dot-kitchen", "mode": "button_only", "reason": "wake word model missing"}
    # the action button still works, as a bounded turn
    await dot.say(type="button", clickType=138, down=True)
    assert dot.sent("mic_start") == [{"type": "mic_start", "lock_mic": True}]


async def test_streaming_and_older_firmware_stay_on_the_baseline_paths(rig):
    rt, connect, _ = rig
    rt.config_manager.update("devices.echo_listening", "stream")
    dot = await connect("dot-stream", report=None)
    assert not dot.conn.private and dot.sent("ack")[0]["features"] == []
    assert not dot.sent("config") and dot.sent("mic_start") == [{"type": "mic_start"}]  # JARVIS listens
    assert dot.conn.wake_word() == {"mode": "streams"}
    rt.config_manager.update("devices.echo_listening", "private")
    old = await connect("dot-old", caps=[c for c in DOT_CAPS if c != "oww_local_only"], report=None)
    assert not old.conn.private and old.sent("ack")[0]["features"] == [] and old.conn.host_wake
    # Firmware that triggers on its own wake word but can't listen privately, with the wake engine
    # set to "device": it is told so with a string, and its stream stays open between turns.
    rt.config_manager.update("voice.wake.engine", "device")
    legacy = await connect("dot-legacy", caps=["mic", "speaker", "oww_trigger"], report=None)
    assert not legacy.conn.private and legacy.conn.has("wake_on_device")
    assert legacy.sent("config")[0]["owwOnDevice"] == "on" and legacy.sent("mic_start") == [{"type": "mic_start"}]
    await legacy.conn.start_listening()
    await legacy.conn.stop_listening()
    assert not legacy.sent("mic_stop") and legacy.sent("mic_start") == [{"type": "mic_start"}]


async def test_a_changed_sensitivity_reaches_the_dot(rig):
    rt, connect, _ = rig
    dot = await connect()
    await rt.devices.set_wake_threshold("dot-kitchen", 0.7)
    assert dot.sent("config")[-2]["owwThreshold"] == 0.7
    rt.config_manager.update("voice.wake.engine", "disabled")
    await rt.devices.set_wake_threshold("dot-kitchen", None)
    assert dot.sent("config")[-1] == {"type": "config", "wakeWordEnabled": False}  # stops at the wake word



async def test_changing_where_the_dot_listens_reconnects_it_and_wake_settings_reach_it(rig):
    rt, connect, _ = rig
    dot = await connect()
    rt.config_manager.update("voice.wake.threshold", 0.65)
    await asyncio.sleep(0.05)
    assert dot.sent("config")[-2]["owwThreshold"] == 0.65 and not dot.conn.closed.is_set()
    rt.config_manager.update("devices.echo_listening", "stream")
    await asyncio.sleep(0.05)
    assert dot.conn.closed.is_set()  # it dials straight back and is set up to stream


# ---------------------------------------------------------------------------- sessions
async def test_a_wake_on_the_dot_runs_a_turn_on_its_session_audio(rig):
    rt, connect, said = rig
    dot = await connect()
    rt.voice.stt.transcripts.append(("set a timer for five minutes", 0.9))
    audio = session_frames(7, silence(0.3) + tone(0.8) + silence(1.0))
    # data and control are separate sockets: the first audio can arrive before the wake
    await dot.send(audio[:2])
    assert dot.conn.mic_frames == 0 and rt.devices.pipeline("dot-kitchen").state == "idle"
    await dot.say(type="oww_wake", score=0.81, threshold=0.5, ageMs=120, capturedMono=123456, session=7,
                  floor=0.004, barge=False, level=-31.0, peak=-12.0)
    assert dot.sent("listen_ack") == [{"type": "listen_ack", "session": 7}]
    assert rt.devices.pipeline("dot-kitchen").state == "listening"
    assert dot.conn.mic_frames == 2  # the held audio was delivered, in order
    await dot.send(audio[2:])
    await settle(rt, "dot-kitchen")
    assert dot.sent("listen_close") == [{"type": "listen_close", "session": 7, "reason": "end_of_speech"}]
    assert said[-1] == "Timer set for 5 minutes." and len(rt.scheduler.list("timer")) == 1
    # a straggler from the closed session is dropped, and no bounded turn was ever opened
    frames_before = dot.conn.mic_frames
    await dot.send(session_frames(7, silence(0.2)))
    assert dot.conn.mic_frames == frames_before and dot.conn.router.dropped >= 1
    assert all(not m.get("lock_mic") for m in dot.sent("mic_start"))
    # a late, repeated wake for that session is ignored
    await dot.say(type="oww_wake", score=0.8, session=7)
    assert len(dot.sent("listen_ack")) == 1 and rt.devices.pipeline("dot-kitchen").state == "idle"


async def test_the_button_and_follow_ups_use_a_bounded_turn(rig):
    rt, connect, _ = rig
    rt.config_manager.update("voice.follow_up_seconds", 3.0)
    dot = await connect()
    rt.voice.stt.transcripts.append(("what time is it", 0.9))
    await dot.say(type="button", clickType=138, down=True)
    assert dot.sent("mic_start")[-1] == {"type": "mic_start", "lock_mic": True}
    await dot.send(mic_frames(silence(0.3) + tone(0.8) + silence(1.0)))
    await settle(rt, "dot-kitchen")
    # the reply ends with the microphone open for a follow-up: another bounded turn, never a stream
    starts = dot.sent("mic_start")
    assert starts[-1] == {"type": "mic_start", "lock_mic": True} and len(starts) == 3  # local, button, follow-up
    assert len(dot.sent("mic_stop")) == 1 and not dot.sent("listen_ack")
    await dot.send([bytes([0x05])])  # the Dot heard nothing and ended the turn itself
    assert rt.devices.pipeline("dot-kitchen").state == "idle" and not dot.conn._turn_stream
    assert len(dot.sent("mic_stop")) == 1  # it ended that turn itself, so there is nothing to stop


async def test_wakes_jarvis_does_not_answer_are_closed_at_once(rig):
    rt, connect, _ = rig
    dot = await connect()
    pipe = rt.devices.pipeline("dot-kitchen")
    dot.conn.muted = True
    await dot.say(type="oww_wake", score=0.9, session=3)
    assert dot.sent("listen_close")[-1] == {"type": "listen_close", "session": 3, "reason": "muted"}
    dot.conn.muted = False
    pipe.state = "processing"  # already answering: a wake inside a turn is declined
    await dot.say(type="oww_wake", score=0.9, session=4)
    assert dot.sent("listen_close")[-1] == {"type": "listen_close", "session": 4, "reason": "busy"}
    pipe.state = "idle"
    rt.config_manager.update("voice.wake.engine", "disabled")
    await dot.say(type="oww_wake", score=0.9, session=5)
    assert dot.sent("listen_close")[-1] == {"type": "listen_close", "session": 5, "reason": "wake_off"}
    assert not dot.sent("listen_ack") and pipe.state == "idle"
    # audio for any of those sessions goes nowhere
    await dot.send(session_frames(4, tone(0.3)))
    assert dot.conn.mic_frames == 0


async def test_an_unanswered_wake_is_closed_before_the_dot_gives_up(rig, monkeypatch):
    rt, connect, _ = rig
    monkeypatch.setattr(echolink, "OFFER_SECONDS", 0.05)
    dot = await connect()
    dot.conn.on_wake = None  # nobody takes it
    await dot.say(type="oww_wake", score=0.9, session=12)
    assert not dot.sent("listen_close")
    await asyncio.sleep(0.15)
    assert dot.sent("listen_close") == [{"type": "listen_close", "session": 12, "reason": "declined"}]


async def test_the_dot_ending_a_session_ends_the_turn(rig):
    rt, connect, _ = rig
    dot = await connect()
    pipe = rt.devices.pipeline("dot-kitchen")
    await dot.say(type="oww_wake", score=0.9, session=20)
    assert pipe.state == "listening"
    await dot.send(session_frames(20, tone(0.5)))
    await dot.say(type="listen_end", session=20, reason="muted")
    assert pipe.state == "idle" and rt.voice.stt.calls == 0  # discarded, not transcribed
    assert not dot.sent("listen_close")  # it is already closed; nothing to send
    # after 30 s open the Dot closes it too, but what was said is still answered
    rt.voice.stt.transcripts.append(("stop", 0.9))
    await dot.say(type="oww_wake", score=0.9, session=21)
    await dot.send(session_frames(21, tone(0.8)))
    await dot.say(type="listen_end", session=21, reason="max_open")
    await settle(rt, "dot-kitchen")
    assert rt.voice.stt.calls == 1
    # a listen_end for a session that isn't open changes nothing
    await dot.say(type="listen_end", session=999, reason="ack_timeout")
    assert pipe.state == "idle"


async def test_saying_jarvis_over_a_reply_interrupts_it(rig):
    rt, connect, _ = rig
    dot = await connect()
    pipe = rt.devices.pipeline("dot-kitchen")
    pipe.state = "speaking"
    await dot.say(type="oww_wake", score=0.6, session=30, barge=True)
    assert dot.sent("speaker_flush") and dot.sent("listen_ack") == [{"type": "listen_ack", "session": 30}]
    assert pipe.state == "listening"


async def test_two_dots_hear_the_same_wake_and_one_answers(rig):
    rt, connect, _ = rig
    kitchen = await connect("dot-kitchen")
    lounge = await connect("dot-lounge")
    await kitchen.say(type="oww_wake", score=0.6, session=1)
    await lounge.say(type="oww_wake", score=0.9, session=1)
    await asyncio.sleep(0.5)  # the arbitration window is 250 ms
    assert lounge.sent("listen_ack") == [{"type": "listen_ack", "session": 1}]
    assert kitchen.sent("listen_close") == [{"type": "listen_close", "session": 1, "reason": "ceded"}]
    assert rt.devices.pipeline("dot-lounge").state == "listening"
    assert rt.devices.pipeline("dot-kitchen").state == "idle"


# ---------------------------------------------------------------------------- routing rules
def test_session_router_holds_delivers_and_drops():
    r = SessionRouter()
    assert not r.frame(5, b"a", 0.0) and not r.frame(5, b"b", 0.1)   # held: no wake yet
    assert r.open(5, 0.2) == [b"a", b"b"]                               # delivered in order
    assert r.frame(5, b"c", 0.3)                                        # open: straight through
    r.close(5)
    assert not r.frame(5, b"d", 0.4) and r.dropped == 1 and r.is_closed(5)
    # opening a new session closes the old one
    r.open(6, 1.0)
    r.open(7, 1.1)
    assert r.is_closed(6) and not r.frame(6, b"x", 1.2)
    # audio for a wake that never comes is dropped after PENDING_MAX_S
    assert not r.frame(8, b"e", 2.0)
    assert not r.frame(9, b"f", 2.0 + echolink.PENDING_MAX_S + 0.1)
    assert r.is_closed(8) and r.open(8, 6.0) == []
    # at most four unannounced sessions, and a bounded amount of audio for each
    r2 = SessionRouter()
    for s in range(10, 15):
        r2.frame(s, b"z", 0.0)
    assert r2.open(10, 0.0) == []  # the oldest was dropped to make room
    big = b"\x00" * (echolink.PENDING_MAX_BYTES - 10)
    assert not r2.frame(20, big, 0.0) and not r2.frame(20, b"\x00" * 20, 0.0)
    assert r2.open(20, 0.0) == [big]


# ---------------------------------------------------------------------------- over real sockets
@pytest.fixture
async def server(runtime):
    import socket

    import uvicorn

    from jarvis.app import create_app

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(create_app(runtime), host="127.0.0.1", port=port, log_level="warning",
                                        lifespan="on"))
    task = asyncio.create_task(srv.serve())
    for _ in range(250):
        if srv.started and runtime.voice.loaded:
            break
        await asyncio.sleep(0.02)
    stt, tts = FakeSTT(), FakeTTS()

    def fakes(*_):
        runtime.voice.stt, runtime.voice.tts = stt, tts

    fakes()
    runtime.config_manager.on_change(fakes)
    runtime.config_manager.update("voice.wake.engine", "openwakeword")
    runtime.config_manager.update("devices.require_approval", False)
    yield runtime, port
    srv.should_exit = True
    await asyncio.wait_for(task, 10)


async def test_a_private_wake_over_the_wire(server):
    """Register, settings, the Dot's report, a wake, its audio and the close, over WebSockets."""
    from websockets.asyncio.client import connect

    rt, port = server
    said: list[str] = []
    rt.events.subscribe("voice.say", lambda e: said.append(e.data["text"]))
    rt.voice.stt.transcripts.append(("set a timer for five minutes", 0.9))
    got: list[dict] = []

    async def until(cond, timeout=8.0):
        for _ in range(int(timeout / 0.02)):
            if cond():
                return
            await asyncio.sleep(0.02)
        raise AssertionError(f"not seen in time; JARVIS sent {[m.get('type') for m in got]}")

    def sent(kind):
        return [m for m in got if m.get("type") == kind]

    reg = {"type": "register", "device_id": "dot-wire", "board": "biscuit", "base_os": "emos", "version": "2.30.0",
           "capabilities": DOT_CAPS}
    async with connect(f"ws://127.0.0.1:{port}/control", open_timeout=10) as ctl:
        await ctl.send(json.dumps(reg))

        async def read():
            async for raw in ctl:
                got.append(json.loads(raw))

        reader = asyncio.create_task(read())
        try:
            await until(lambda: sent("config") and sent("ack"))
            assert sent("ack")[0]["features"] == ["listen_session"]
            assert sent("config")[0]["owwOnDevice"] == "on" and not sent("mic_start")
            async with connect(f"ws://127.0.0.1:{port}/data?device_id=dot-wire", open_timeout=10) as data:
                await until(lambda: rt.devices.get("dot-wire") is not None and rt.devices.get("dot-wire").data)
                await ctl.send(json.dumps({"type": "listen_state", "state": "local"}))
                await until(lambda: sent("mic_start"))
                assert sent("mic_start") == [{"type": "mic_start"}]
                audio = session_frames(1, silence(0.3) + tone(0.8) + silence(1.0))
                for f in audio[:3]:  # the audio overtakes the wake
                    await data.send(f)
                await asyncio.sleep(0.1)
                await ctl.send(json.dumps({"type": "oww_wake", "score": 0.77, "threshold": 0.5, "ageMs": 90,
                                           "session": 1, "floor": 0.003, "barge": False}))
                await until(lambda: sent("listen_ack"))
                conn = rt.devices.get("dot-wire")
                await until(lambda: conn.mic_frames == 3)  # the early audio is kept and delivered at the ack
                for f in audio[3:]:
                    await data.send(f)
                await until(lambda: sent("listen_close"))
                assert sent("listen_close") == [{"type": "listen_close", "session": 1, "reason": "end_of_speech"}]
                await until(lambda: said and said[-1] == "Timer set for 5 minutes.")
                # every frame was either heard or, once the turn had ended, dropped
                await until(lambda: conn.mic_frames + conn.router.dropped == len(audio))
        finally:
            reader.cancel()
    assert len(rt.scheduler.list("timer")) == 1
