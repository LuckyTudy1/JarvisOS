"""Voice subsystem: VAD, cues, LEDs, training, Wyoming protocol and the pipeline state machine.

Pipeline tests drive a *simulated* device with fake speech engines; the optional
``voice_local`` tests run the real openWakeWord/faster-whisper/Piper engines on synthetic
speech (they never involve a physical Echo Dot or a microphone).
"""

import asyncio
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from fakes import FakeSTT, FakeTTS

from jarvis.devices.simulated import SimulatedDevice
from jarvis.voice.audio import AudioClip, read_wav, resample, rms_dbfs, to_bytes, wav_bytes
from jarvis.voice.leds import STATES, animation_for
from jarvis.voice.sounds import available, cue
from jarvis.voice.training import diff_phrases, word_error_rate
from jarvis.voice.vad import EnergyVAD, VadSettings
from jarvis.voice.wyoming import wyoming_synthesize, wyoming_transcribe

REPO_MODELS = Path(__file__).resolve().parents[1] / "var" / "models"


def tone(seconds: float, freq: float = 300.0, amp: float = 8000, rate: int = 16000) -> bytes:
    t = np.arange(int(seconds * rate)) / rate
    return to_bytes(np.sin(2 * np.pi * freq * t) * amp)


def silence(seconds: float, rate: int = 16000) -> bytes:
    rng = np.random.default_rng(0)
    return to_bytes(rng.normal(0, 30, int(seconds * rate)))


# ---------------------------------------------------------------------------- audio, VAD, cues, LEDs
def test_pitch_shift_changes_pitch_by_the_semitone_ratio():
    import numpy as np

    from jarvis.voice.audio import pitch_shift, to_array

    rate = 22050

    def peak_hz(pcm: bytes) -> float:
        a = to_array(pcm).astype(np.float32)
        spectrum = np.abs(np.fft.rfft(a * np.hanning(len(a))))
        return float(np.fft.rfftfreq(len(a), 1 / rate)[int(np.argmax(spectrum))])

    t = np.arange(rate) / rate
    a440 = (np.sin(2 * np.pi * 440 * t) * 12000).astype(np.int16).tobytes()  # one second of A4
    up = pitch_shift(a440, 12)
    assert abs(len(up) / 2 - rate / 2) <= 1 and abs(peak_hz(up) - 880) < 5  # an octave up, half as long
    down = pitch_shift(a440, -5)
    assert abs(peak_hz(down) - 440 * 2 ** (-5 / 12)) < 5
    assert pitch_shift(a440, 0) == a440


def test_audio_helpers():
    pcm = tone(0.5, rate=22050)
    up = resample(pcm, 22050, 48000)
    assert abs(len(up) / 2 - 24000) <= 1
    clip = read_wav(wav_bytes(pcm, 22050))
    assert clip.rate == 22050 and clip.pcm == pcm
    assert rms_dbfs(silence(0.1)) < -50 < rms_dbfs(tone(0.1))


def test_energy_vad_endpointing():
    vad = EnergyVAD(VadSettings(silence_ms=600, min_speech_ms=200, start_timeout_seconds=3, max_listen_seconds=10))
    events = vad.feed(silence(0.5) + tone(1.0) + silence(1.0))
    assert events == ["speech_start", "end"]
    vad2 = EnergyVAD(VadSettings(start_timeout_seconds=1.0))
    assert vad2.feed(silence(1.5)) == ["no_speech"]
    vad3 = EnergyVAD(VadSettings(max_listen_seconds=1.0))
    assert vad3.feed(silence(0.2) + tone(2.0))[-1] == "max"


def test_cues_are_generated():
    for name in available():
        c = cue(name)
        assert c.rate == 48000 and 0.05 < c.seconds < 2.0
        assert max(abs(np.frombuffer(c.pcm, "<i2"))) > 1000


def test_led_states_map_to_echomuse():
    colours = {}
    for state in STATES:
        anim = animation_for(state, colours)
        msg = anim.to_echomuse()
        assert msg["type"] in ("led_anim", "leds")
    listening = animation_for("listening", {}).to_echomuse(listening=True)
    assert listening == {"type": "led_anim", "anim": {"pattern": "spin", "colors": listening["anim"]["colors"],
                                                      "periodMs": 900, "listening": True}}
    progress = animation_for("updating", {}, progress=0.5).to_echomuse()
    lit = [led for led in progress["leds"] if led["r"] or led["g"] or led["b"]]
    assert progress["type"] == "leds" and len(progress["leds"]) == 12 and len(lit) == 6
    thinking = animation_for("processing", {}, brightness=1.0)
    assert thinking.pattern == "pulse" and thinking.colours == [(0xa0, 0x20, 0xf0)]  # a purple pulse
    assert animation_for("training", {}, brightness=1.0).colours != thinking.colours  # training looks different
    own = animation_for("processing", {"processing": "#00ff00"}, brightness=1.0)
    assert own.colours == [(0, 255, 0)]  # the owner's own colour wins
    assert animation_for("standby", {}).pattern == "off"
    assert animation_for("error", {}).ttl_seconds > 0


# ---------------------------------------------------------------------------- training
def test_wer_and_diff():
    assert word_error_rate("set a timer for ten minutes", "set a timer for ten minutes") == 0
    assert word_error_rate("play radio four", "play radio for") == pytest.approx(1 / 3)
    assert diff_phrases("play radio for", "play radio four") == [("for", "four")]


def test_training_corrections_and_stats(runtime):
    tr = runtime.training
    tr.add_correction("jervis", "Jarvis")
    assert tr.apply("hey jervis what's up") == "hey Jarvis what's up"
    tr.record("set a timer", "set a timer", "confirmed")
    # a correction is only learnt automatically once the same mistake is seen twice
    tr.record("play radio for", "play radio four", "corrected")
    assert tr.apply("play radio for") == "play radio for"
    tr.record("play radio for please", "play radio four please", "corrected")
    assert tr.apply("play radio for") == "play radio four"
    tr.add_vocabulary("Ngozi")
    assert "Ngozi" in tr.hotwords()
    s = tr.stats()
    assert s["examples"] == 3 and s["confirmed"] == 1 and s["corrected"] == 2
    assert s["accuracy_percent"] == pytest.approx(33.3, abs=0.1)
    assert "not retrained" in s["note"]
    assert s["misunderstood"] == [{"heard": "for", "meant": "four", "count": 2}]
    # "play radio four" is test phrase "Jarvis, play Radio 4"; heard first as "play radio for"
    assert s["test_phrases"] == {"examples": 1, "right_first_time_percent": 0.0, "word_error_rate": 0.333}
    with pytest.raises(ValueError):
        tr.add_correction("same", "same")

    # Brief §7: accuracy on separate test phrases. Examples that are one of the test phrases are kept
    # apart ("Jarvis" may or may not be in the transcript, and "ten" is the same as "10").
    tr.record("set a timer for 10 minutes", "set a timer for 10 minutes", "confirmed")
    tr.record("jarvis play radio for", "Jarvis, play Radio 4", "corrected")
    tr.record("what time is it", None, "rejected")  # nobody said what was right: not scored
    s = tr.stats()
    assert s["examples"] == 6 and s["rejected"] == 1
    assert s["test_phrases"]["examples"] == 3 and s["test_phrases"]["right_first_time_percent"] == 33.3
    assert s["test_phrases"]["word_error_rate"] == pytest.approx((1 / 3 + 0 + 1 / 3) / 3, abs=0.001)
    assert {"heard": "for", "meant": "4", "count": 1} in s["misunderstood"]


def test_training_api(owner_client):
    r = owner_client.post("/api/v1/voice/corrections", json={"heard": "jervis", "replacement": "Jarvis"})
    assert r.status_code == 200
    ex = owner_client.post("/api/v1/voice/training/examples",
                           json={"recognised": "turn of the lights", "confirmed": "turn off the lights"}).json()
    assert ex["outcome"] == "manual"
    data = owner_client.get("/api/v1/voice/training").json()
    assert data["stats"]["examples"] == 1 and len(data["test_phrases"]) >= 10
    r = owner_client.post(f"/api/v1/voice/training/examples/{ex['id']}/correct", json={"text": "turn off the lights"})
    assert r.status_code == 200
    assert any(c["heard"] == "of" for c in owner_client.get("/api/v1/voice/training").json()["corrections"])
    wav = owner_client.post("/api/v1/voice/tts", json={"text": "Hello"})
    assert wav.status_code == 200 and wav.content[:4] == b"RIFF" and wav.headers["x-is-speech"] == "false"
    # what was said is for owners and admins only
    owner_client.post("/api/v1/users", json={"username": "kid", "password": "Kid-Password-9", "role": "child",
                                             "confirm_pin": "4321"})
    owner_client.post("/api/v1/users", json={"username": "teen", "password": "Teen-Password-9", "role": "member",
                                             "confirm_pin": "4321"})
    for who, password in (("kid", "Kid-Password-9"), ("teen", "Teen-Password-9")):
        login = owner_client.post("/api/v1/auth/login", json={"username": who, "password": password})
        assert login.status_code == 200, who
        as_them = {"Authorization": "Bearer " + login.json()["token"]}
        seen = owner_client.get("/api/v1/voice/training", headers=as_them).json()
        assert seen["speech_hidden"] and seen["examples"][0]["recognised"] == "(hidden)", who
        assert "turn" not in str(seen["examples"])
        assert seen["stats"]["misunderstood"] == []  # pieces of what was said, too
        r = owner_client.post(f"/api/v1/voice/training/examples/{ex['id']}/correct", json={"text": "x"}, headers=as_them)
        assert r.status_code == 403, who
    mine = owner_client.get("/api/v1/voice/training").json()
    assert mine["speech_hidden"] is False and {"heard": "of", "meant": "off", "count": 1} in mine["stats"]["misunderstood"]


# ---------------------------------------------------------------------------- Wyoming protocol
async def _fake_wyoming_server():
    async def handle(reader, writer):
        async def read_event():
            header = json.loads(await reader.readline())
            data = json.loads(await reader.readexactly(header["data_length"])) if header.get("data_length") else {}
            payload = await reader.readexactly(header["payload_length"]) if header.get("payload_length") else b""
            return header["type"], data, payload

        def send(etype, data=None, payload=b""):
            body = json.dumps(data).encode() if data else b""
            hdr = {"type": etype}
            if body:
                hdr["data_length"] = len(body)
            if payload:
                hdr["payload_length"] = len(payload)
            writer.write(json.dumps(hdr).encode() + b"\n" + body + payload)

        etype, data, _ = await read_event()
        if etype == "transcribe":
            total = 0
            while True:
                t, _d, payload = await read_event()
                total += len(payload)
                if t == "audio-stop":
                    break
            send("transcript", {"text": f"heard {total} bytes"})
        elif etype == "synthesize":
            fmt = {"rate": 22050, "width": 2, "channels": 1}
            send("audio-start", fmt)
            send("audio-chunk", fmt, b"\x01\x00" * 100)
            send("audio-chunk", fmt, b"\x02\x00" * 100)
            send("audio-stop", {})
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def test_wyoming_client_round_trip():
    server, port = await _fake_wyoming_server()
    async with server:
        text = await wyoming_transcribe(f"tcp://127.0.0.1:{port}", b"\x00\x00" * 8000)
        assert text == "heard 16000 bytes"
        pcm, rate = await wyoming_synthesize(f"tcp://127.0.0.1:{port}", "hello", "en_GB-alan-medium")
        assert rate == 22050 and len(pcm) == 400


# ---------------------------------------------------------------------------- pipeline
@pytest.fixture
async def voice_rig(runtime):
    runtime.voice.build()
    runtime.voice.stt = FakeSTT()
    runtime.voice.tts = FakeTTS()
    runtime.events.subscribe("voice.say", lambda e: runtime.voice.tts.spoken.append(e.data["text"]))
    dev = SimulatedDevice()
    pipe = await runtime.devices.attach(dev)
    return runtime, dev, pipe


async def utter(dev, pipe, transcript, confidence=0.9):
    pipe.rt.voice.stt.transcripts.append((transcript, confidence))
    await dev.send_audio(silence(0.3) + tone(0.8) + silence(1.0))
    if pipe._task:
        await pipe._task
    for _ in range(20):  # let follow-up listening start
        await asyncio.sleep(0)


async def test_pipeline_wake_to_reply(voice_rig):
    rt, dev, pipe = voice_rig
    await dev.wake(0.93)
    assert pipe.state == "listening" and dev.listening
    assert dev.led_history[-2:] == ["wake", "listening"] and ("duck", True) in dev.events
    await utter(dev, pipe, "set a timer for five minutes")
    assert rt.voice.tts.spoken[-1] == "Timer set for 5 minutes."
    assert pipe.state == "idle" and dev.led_history[-1] == "standby" and ("duck", False) in dev.events
    assert "processing" in dev.led_history and "speaking" in dev.led_history
    assert len(rt.scheduler.list("timer")) == 1
    assert dev.status_history == ["Thinking…", ""] and dev.status_text == ""  # shown while working it out
    assert any(a["channel"] == "speech" for a in dev.audio_log)


async def test_pipeline_no_speech_returns_to_idle(voice_rig):
    rt, dev, pipe = voice_rig
    rt.config_manager.update("voice.vad.start_timeout_seconds", 1.0)
    await dev.wake()
    await dev.send_audio(silence(1.5))
    assert pipe.state == "idle" and rt.voice.stt.calls == 0


async def test_training_dialogue(voice_rig):
    rt, dev, pipe = voice_rig
    await dev.wake()
    await utter(dev, pipe, "start voice training")
    assert pipe.training_mode and "Voice training started" in rt.voice.tts.spoken[-1]
    assert dev.led_history[-1] == "training"
    # correct recognition -> confirmed
    await dev.wake()
    await utter(dev, pipe, "set a timer for ten minutes")
    assert rt.voice.tts.spoken[-1] == "Did you say: set a timer for ten minutes?" and pipe.state == "listening"
    await utter(dev, pipe, "yes")
    assert rt.voice.tts.spoken[-1] == "Okay, speech recognition updated."
    assert rt.scheduler.list("timer") == []  # training does not execute commands
    # wrong recognition -> "Sorry, what did you say?" -> restated -> confirmed as a correction
    await dev.wake()
    await utter(dev, pipe, "play radio for")
    await utter(dev, pipe, "no")
    assert rt.voice.tts.spoken[-1] == "Sorry, what did you say?" and pipe.state == "listening"
    await utter(dev, pipe, "play radio four")
    assert rt.voice.tts.spoken[-1] == "Did you say: play radio four?"
    await utter(dev, pipe, "yes")
    assert rt.voice.tts.spoken[-1] == "Okay, speech recognition updated."
    ex = rt.training.examples()
    assert [(e["recognised"], e["confirmed"], e["outcome"]) for e in ex[:2]] == [
        ("play radio for", "play radio four", "corrected"),
        ("set a timer for ten minutes", "set a timer for ten minutes", "confirmed")]
    await dev.wake()
    await utter(dev, pipe, "stop voice training")
    assert not pipe.training_mode and "Voice training finished" in rt.voice.tts.spoken[-1]
    # Acceptance criterion: training can be completed and revisited. Earlier examples are kept.
    kept = len(rt.training.examples(limit=100))
    await dev.wake()
    await utter(dev, pipe, "start voice training")
    assert pipe.training_mode and dev.led_history[-1] == "training"
    await dev.wake()  # as the brief describes it: "Jarvis", then the sentence
    await utter(dev, pipe, "what time is it")
    await utter(dev, pipe, "yes")
    assert rt.voice.tts.spoken[-1] == "Okay, speech recognition updated."
    assert len(rt.training.examples(limit=100)) == kept + 1
    await dev.wake()
    await utter(dev, pipe, "stop voice training")
    assert not pipe.training_mode


async def test_low_confidence_asks_for_confirmation(voice_rig):
    rt, dev, pipe = voice_rig
    await dev.wake()
    await utter(dev, pipe, "what time is it", confidence=0.1)
    assert rt.voice.tts.spoken[-1] == "Did you say: what time is it?"
    await utter(dev, pipe, "yes")
    assert rt.voice.tts.spoken[-1].startswith("It's ")


async def test_each_device_can_have_its_own_wake_sensitivity(voice_rig, owner_client):
    rt, dev, pipe = voice_rig

    class FakeOWW:
        def __init__(self, threshold=0.5):
            self.threshold = threshold

        def clone(self):
            return FakeOWW(self.threshold)

        def set_threshold(self, value):
            self.threshold = value

        def process(self, pcm):
            return []

    rt.voice.wake = FakeOWW(0.5)
    rt.voice.generation += 1
    assert pipe._wake_detector().threshold == 0.5  # the default
    r = owner_client.patch(f"/api/v1/devices/{dev.id}", json={"wake_threshold": 0.8})
    assert r.status_code == 200 and rt.devices.wake_threshold(dev.id) == 0.8
    assert pipe._wake_detector().threshold == 0.8 and rt.voice.wake.threshold == 0.5  # only this device
    listed = next(d for d in owner_client.get("/api/v1/devices").json() if d["id"] == dev.id)
    assert listed["settings"] == {"wake_threshold": 0.8}
    assert owner_client.patch(f"/api/v1/devices/{dev.id}", json={"wake_threshold": 2}).status_code == 422
    owner_client.patch(f"/api/v1/devices/{dev.id}", json={"name": "Kitchen"})  # leaves the setting alone
    assert rt.devices.wake_threshold(dev.id) == 0.8
    owner_client.patch(f"/api/v1/devices/{dev.id}", json={"wake_threshold": None})  # back to the default
    assert rt.devices.wake_threshold(dev.id) is None and pipe._wake_detector().threshold == 0.5



async def test_quiet_mode_mutes_chimes_and_softens_speech(voice_rig):
    rt, dev, pipe = voice_rig
    peaks = []

    async def play(clip, channel="speech"):
        peaks.append(int(np.abs(np.frombuffer(clip.pcm, dtype=np.int16)).max()))

    class LoudTTS(FakeTTS):
        async def synthesize(self, text):
            return AudioClip(tone(0.2, 440, rate=48000), 48000)

    dev.play_audio = play
    rt.voice.tts = LoudTTS()
    await pipe.play_cue("activation")
    await pipe._speak_one("Hello.")
    normal_speech = peaks[-1]
    assert len(peaks) == 2 and normal_speech > 1000
    rt.quiet.turn_on()
    await pipe.play_cue("activation")
    assert len(peaks) == 2  # no chime
    await pipe.play_cue("alarm")
    assert len(peaks) == 3  # alarms and timers still ring
    await pipe._speak_one("Hello.")
    assert peaks[-1] == pytest.approx(normal_speech * 10 ** (-10 / 20), rel=0.02)  # 10 dB quieter
    rt.quiet.turn_off()
    await pipe._speak_one("Hello.")
    assert peaks[-1] == normal_speech

async def test_mute_buttons_and_interrupt(voice_rig):
    rt, dev, pipe = voice_rig
    await dev.press("mute", muted=True)
    assert dev.muted and dev.led_history[-1] == "muted"
    await dev.wake()
    assert pipe.state == "idle"  # wake ignored while muted
    await dev.press("mute", muted=False)
    await dev.press("volume_up")
    assert dev.volume == 60
    pipe.state = "speaking"
    await dev.wake()
    assert ("stop_audio", "speech") in dev.events and pipe.state == "listening"


async def test_timer_rings_on_device_and_stop_dismisses(voice_rig):
    rt, dev, pipe = voice_rig
    item = rt.scheduler.create_timer(60, "eggs")
    rt.scheduler._save(item.id, state="ringing")
    ring = asyncio.create_task(pipe.ring(item.to_dict()))
    await asyncio.sleep(0.4)
    assert "Your eggs timer is done." in rt.voice.tts.spoken and dev.led_history[-1] == "alarm"
    await dev.press("action")  # the action button dismisses, like on an Echo
    await asyncio.sleep(0.05)
    assert rt.scheduler.get(item.id).state == "done"
    await asyncio.wait_for(ring, 5)


async def test_wake_arbitration_picks_loudest(runtime):
    runtime.voice.build()
    a, b = SimulatedDevice("kitchen", "Kitchen"), SimulatedDevice("lounge", "Lounge")
    await runtime.devices.attach(a)
    await runtime.devices.attach(b)
    await runtime.devices.report_wake(a, 0.6, "device")
    await runtime.devices.report_wake(b, 0.9, "device")
    await asyncio.sleep(0.4)
    assert runtime.devices.pipeline("lounge").state == "listening"
    assert runtime.devices.pipeline("kitchen").state == "idle"


# ---------------------------------------------------------------------------- real engines (optional)
def _have_models() -> bool:
    try:
        import faster_whisper  # noqa: F401
        import openwakeword  # noqa: F401
        import piper  # noqa: F401
    except ImportError:
        return False
    return (REPO_MODELS / "piper" / "en_GB-alan-medium.onnx").exists() and (REPO_MODELS / "whisper").exists()


@pytest.mark.voice_local
@pytest.mark.skipif(not _have_models(), reason="local voice engines/models not installed")
async def test_real_engines_loopback(tmp_path):
    """Piper speaks, openWakeWord hears 'Jarvis', Whisper transcribes. Synthetic speech, host CPU only."""
    from jarvis.voice.providers.local import FasterWhisper, OpenWakeWord, Piper

    tts = Piper("en_GB-alan-medium", REPO_MODELS / "piper")
    stt = FasterWhisper("base.en", "int8", REPO_MODELS / "whisper")
    wake = OpenWakeWord("hey_jarvis", threshold=0.5, min_frames=1)
    clip = await tts.synthesize("Hey Jarvis.")
    pcm = silence(1.0) + clip.resampled(16000).pcm + silence(1.0)
    assert wake.process(pcm), f"wake word not detected (last score {wake.last_score:.2f})"
    wake.reset()
    assert not wake.process(silence(1.0) + (await tts.synthesize("Hello there, how are you?")).resampled(16000).pcm)
    said = "Set a timer for ten minutes."
    tr = await stt.transcribe((await tts.synthesize(said)).resampled(16000).pcm)
    assert word_error_rate(said, tr.text) <= 0.2, tr.text


@pytest.mark.parametrize("downloaded", [True, False])
async def test_whisper_uses_the_model_on_disk_without_going_online(tmp_path, monkeypatch, downloaded):
    """Speech models are fetched when JARVIS is installed, not each time it starts: a downloaded
    Whisper model is loaded without asking huggingface.co about it, so a Pi that restarts with the
    internet down still understands speech. Only a model that isn't there yet is downloaded."""
    import sys
    from types import SimpleNamespace

    calls: list[bool] = []

    class FakeWhisperModel:
        def __init__(self, name, *, local_files_only=False, **opts):
            calls.append(local_files_only)
            assert opts["download_root"] == str(tmp_path)
            if local_files_only and not downloaded:
                raise FileNotFoundError("not in the local cache")  # as huggingface_hub's LocalEntryNotFoundError

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=FakeWhisperModel))
    from jarvis.voice.providers.local import FasterWhisper

    stt = FasterWhisper("base.en", "int8", tmp_path)
    await stt.warm_up()
    await stt.warm_up()  # loaded once, then reused
    assert calls == ([True] if downloaded else [True, False])


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
async def test_music_player_streams_local_file_to_device(runtime, tmp_path):
    lib = tmp_path / "music" / "Test Artist" / "Test Album"
    lib.mkdir(parents=True)
    (lib / "01 - Calm Tune.wav").write_bytes(wav_bytes(tone(0.6, 440, rate=22050), 22050))
    runtime.config_manager.update("music.library_paths", [str(tmp_path / "music")])
    dev = SimulatedDevice()
    await runtime.devices.attach(dev)
    reply = await runtime.assistant.handle("play calm tune", device_id=dev.id)
    assert reply.speech == "Playing Calm Tune by Test Artist."
    for _ in range(100):
        await asyncio.sleep(0.05)
        if runtime.music.state == "stopped":
            break
    music = [a for a in dev.audio_log if a["channel"] == "music"]
    assert music and abs(sum(a["seconds"] for a in music) - 0.6) < 0.1
    assert music[0]["rate"] == 48000
    assert AudioClip(b"", 48000).seconds == 0


async def test_a_new_installation_starts_in_voice_training(tmp_path):
    """Brief §7: "When JARVIS is first configured, it should enter Training Mode." Devices start
    in training (purple ring), the first "Jarvis" explains it, and once someone finishes or stops
    training it doesn't start by itself again, on any device."""
    from jarvis.runtime import JarvisRuntime
    from jarvis.voice.pipeline import TRAINING_INTRO

    data = tmp_path / "fresh"
    data.mkdir()
    rt = JarvisRuntime(data, environ={"JARVIS__VOICE__ASR__ENGINE": "disabled", "JARVIS__VOICE__TTS__ENGINE": "tone",
                                      "JARVIS__VOICE__WAKE__ENGINE": "disabled", "JARVIS__SERVER__MDNS": "false",
                                      "JARVIS__DEVICES__ARBITRATION_WINDOW_MS": "0"},  # one device at a time here
                       configure_logs=False, enable_network_services=False)
    try:
        rt.voice.build()
        rt.voice.stt, rt.voice.tts = FakeSTT(), FakeTTS()
        rt.events.subscribe("voice.say", lambda e: rt.voice.tts.spoken.append(e.data["text"]))
        dev, other = SimulatedDevice(), SimulatedDevice(device_id="kitchen", name="Kitchen")
        pipe, pipe2 = await rt.devices.attach(dev), await rt.devices.attach(other)
        assert pipe.training_mode and pipe2.training_mode
        await pipe.led("standby")
        assert dev.led_history[-1] == "training"  # soft white ring while waiting
        await dev.wake()
        assert rt.voice.tts.spoken[-1] == TRAINING_INTRO and pipe.state == "listening"
        await utter(dev, pipe, "turn on the kitchen lights")
        assert rt.voice.tts.spoken[-1] == "Did you say: turn on the kitchen lights?"
        await utter(dev, pipe, "yes")
        assert rt.voice.tts.spoken[-1] == "Okay, speech recognition updated."
        await dev.wake()
        assert rt.voice.tts.spoken[-1] != TRAINING_INTRO  # explained once
        await utter(dev, pipe, "stop voice training")
        assert not pipe.training_mode and rt.config.voice.initial_training is False
        # the other device leaves first-run training too, and new devices never enter it
        await other.wake()
        assert not pipe2.training_mode and rt.voice.tts.spoken[-1] != TRAINING_INTRO
        assert not (await rt.devices.attach(SimulatedDevice(device_id="lounge", name="Lounge"))).training_mode
    finally:
        rt.db.close()
