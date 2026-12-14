"""Per-device voice pipeline.

    idle --wake--> listening --VAD end--> processing --reply--> speaking --> idle
                      ^                                              |
                      +------------ follow-up / confirmation --------+

* Wake comes from the device (EchoMuse runs openWakeWord on the Dot) or from the host-side
  wake engine fed with the device's microphone stream.
* While muted, wakes are ignored and the LEDs show the muted state.
* A wake (or the action button) while JARVIS is speaking interrupts it.
* Training mode and low-confidence recognitions use the confirmation dialogue
  "Did you say …?" -> yes: "Okay, speech recognition updated." / no: "Sorry, what did you say?"
* Streamed Claude answers are spoken sentence by sentence as they arrive.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from typing import TYPE_CHECKING, Any

from ..quiet import QUIET_GAIN_DB
from .audio import SPEAKER_RATE, AudioClip, apply_gain_db
from .leds import STATUS_TEXT, animation_for
from .providers.base import ProviderUnavailable
from .sounds import cue

if TYPE_CHECKING:  # pragma: no cover
    from ..devices.base import DeviceConnection

log = logging.getLogger("jarvis.voice.pipeline")

YES = re.compile(r"^(yes|yeah|yep|yup|correct|that is right|that's right|right|affirmative|it is|i did)\b", re.I)
NO = re.compile(r"^(no|nope|wrong|incorrect|that is wrong|that's wrong|negative|i didn't|i did not)\b", re.I)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9£\"'])")


TRAINING_INTRO = ("Hello, I'm Jarvis. Let's start with a short voice training, so that I learn how you speak. "
                  "Say Jarvis, then any sentence, and I'll read back what I heard. Say Jarvis, stop voice training, "
                  "when you've had enough. Go ahead.")


class VoicePipeline:
    def __init__(self, rt, device: "DeviceConnection"):
        self.rt = rt
        self.device = device
        self.state = "idle"
        # First run: devices start in training mode until training is finished or stopped once.
        self._initial_training = self._initial_training_due()
        self._training_intro = self._initial_training
        self.training_mode = self._initial_training
        self.pending_confirm: dict[str, Any] | None = None
        self.vad = rt.voice.make_vad()
        self._audio = bytearray()
        self._listen_started = 0.0
        self._task: asyncio.Task | None = None
        self._speak_queue: asyncio.Queue | None = None
        self._interrupt = asyncio.Event()
        self._ringing: dict[int, asyncio.Task] = {}
        self.last_transcript: str | None = None
        self.metrics: dict[str, float] = {}
        self._wake = None
        self._wake_gen = -1

    # ------------------------------------------------------------------ helpers
    @property
    def cfg(self):
        return self.rt.config

    def _initial_training_due(self) -> bool:
        voice = self.rt.config.voice
        return bool(voice.initial_training and not voice.training_completed)

    async def led(self, state: str, progress: float | None = None) -> None:
        if self.device.muted and state in ("standby",):
            state = "muted"
        elif self.training_mode and state == "standby":
            state = "training"
        leds = self.cfg.leds
        try:
            await self.device.set_led(animation_for(state, leds.colours, leds.brightness, progress,
                                                    leds.music_animation))
            text = STATUS_TEXT.get(state, "")
            if text != self.device.status_text:
                await self.device.show_status(text)
        except Exception as exc:  # noqa: BLE001 - LEDs and status text are cosmetic
            log.debug("LED update failed: %s", exc)

    async def play_cue(self, name: str) -> None:
        snd = self.cfg.voice.sounds
        if not snd.enabled or not self.device.has("speaker"):
            return
        if name != "alarm" and self._quiet():
            return  # quiet mode: no chimes, but alarms and timers still ring
        mapped = {"activation": snd.activation, "confirmation": snd.confirmation, "notification": snd.notification,
                  "startup": snd.startup, "error": snd.error, "alarm": snd.alarm}.get(name, name)
        await self.device.play_audio(cue(mapped, SPEAKER_RATE, snd.volume), channel="speech")

    def _quiet(self) -> bool:
        quiet = getattr(self.rt, "quiet", None)
        return bool(quiet and quiet.active())

    def _publish(self, topic: str, **data: Any) -> None:
        self.rt.events.publish_nowait(topic, {"device_id": self.device.id, **data}, source="voice")

    def _set_state(self, state: str) -> None:
        self.state = state
        self._publish("voice.state", state=state)

    # ------------------------------------------------------------------ inputs
    async def on_wake(self, score: float = 1.0, source: str = "device") -> bool:
        """Start a turn. Returns False if the wake was ignored (muted, or already in a turn)."""
        if self.device.muted:
            return False
        if self._ringing:
            # Waking during an alarm stops the sound so the user can be heard ("snooze", "stop").
            await self.stop_ringing_sound()
        if self.state == "speaking":
            await self.interrupt()
        elif self.state in ("listening", "processing"):
            return False
        if self._initial_training and not self._initial_training_due():
            # finished or stopped on another device
            self._initial_training = self._training_intro = self.training_mode = False
        self._publish("voice.wake", score=score, source=source)
        if self._training_intro:
            self._training_intro = False
            await self.device.decline_wake("intro")  # the intro is spoken first; the turn starts after it
            await self.led("wake")
            await self.play_cue("activation")
            await self._speak_one(TRAINING_INTRO)
            if not self._interrupt.is_set():
                await self.begin_listening(wake=False, timeout=8.0)
            return True
        await self.begin_listening(wake=True)
        return True

    async def begin_listening(self, wake: bool = False, timeout: float | None = None) -> None:
        self._audio.clear()
        self.vad = self.rt.voice.make_vad()
        if timeout:
            self.vad.settings.start_timeout_seconds = timeout
        self._listen_started = time.monotonic()
        self._set_state("listening")
        await self.device.duck(True)
        if wake:
            await self.led("wake")
            await self.play_cue("activation")
        await self.led("listening")
        await self.device.start_listening()

    def _wake_detector(self):
        gen = (getattr(self.rt.voice, "generation", 0), self.rt.devices.wake_threshold(self.device.id))
        if self._wake_gen != gen:
            make = getattr(self.rt.voice, "make_wake", None)
            self._wake = make(threshold=gen[1]) if callable(make) else self.rt.voice.wake
            self._wake_gen = gen
        return self._wake

    async def on_audio(self, pcm16k: bytes) -> None:
        # Host-side wake word: when idle, and while speaking if the device cancels its own echo
        # (otherwise JARVIS saying "Jarvis" could wake itself).
        if self.state == "idle" or (self.state == "speaking" and self.device.has("aec")):
            if self.device.muted or self.device.has("wake_on_device"):
                return  # a device that hears the wake word itself reports it; nothing to score here
            wake = self._wake_detector()
            if wake is not None:
                dets = await asyncio.to_thread(wake.process, pcm16k)
                if dets:
                    await self.rt.devices.report_wake(self.device, dets[0].score, source="host")
            return
        if self.state != "listening":
            return
        self._audio += pcm16k
        for ev in self.vad.feed(pcm16k):
            if ev == "speech_start":
                self._publish("voice.speech_start")
            elif ev in ("end", "max"):
                await self.end_listening()
                return
            elif ev == "no_speech":
                await self.end_listening(no_speech=True)
                return

    async def on_device_endpoint(self, no_speech: bool = False) -> None:
        """The device's own VAD ended the turn (EchoMuse bounded turns: 0x04 / 0x05)."""
        if self.state == "listening":
            await self.end_listening(no_speech=no_speech)

    async def end_listening(self, no_speech: bool = False) -> None:
        if self.state != "listening":
            return
        await self.device.stop_listening()
        audio = bytes(self._audio)
        self._audio.clear()
        if no_speech or len(audio) < 16000 * 2 * 0.25:
            self._publish("voice.no_speech")
            if self.pending_confirm:
                self.pending_confirm = None
            await self.finish()
            return
        self._set_state("processing")
        await self.led("processing")
        self._task = asyncio.create_task(self._process(audio))

    async def on_button(self, button: str, details: dict | None = None) -> None:
        details = details or {}
        if button == "action":
            if self._ringing:
                self.rt.scheduler.dismiss()
                return
            if self.state == "speaking":
                await self.interrupt()
                await self.finish()
                return
            await self.on_wake(1.0, source="button")
        elif button in ("volume_up", "volume_down"):
            step = 10 if button == "volume_up" else -10
            await self.device.set_volume(self.device.volume + step)
            self._publish("device.volume", level=self.device.volume)
            await self.play_cue("confirmation")
        elif button == "mute":
            self.device.muted = bool(details.get("muted", not self.device.muted))
            self._publish("device.mute", muted=self.device.muted)
            if self.device.muted and self.state == "listening":
                await self.device.stop_listening()
                self._set_state("idle")
            await self.led("muted" if self.device.muted else "standby")

    # ------------------------------------------------------------------ processing
    async def _process(self, audio: bytes) -> None:
        t0 = time.monotonic()
        try:
            try:
                tr = await self.rt.voice.transcribe(audio)
            except ProviderUnavailable as exc:
                log.warning("speech recognition unavailable: %s", exc)
                await self.say("Sorry, my speech recognition isn't working at the moment.", led="error")
                return
            self.metrics["asr_ms"] = tr.latency_ms
            text = tr.text.strip()
            self.last_transcript = text
            self._publish("voice.transcript", text=text, confidence=round(tr.confidence, 3))
            if not text or re.fullmatch(r"[\W_]*", text):
                await self.say("Sorry, I didn't catch that.") if self.pending_confirm else await self.finish()
                return
            if await self._handle_confirmation(text):
                return
            if self.training_mode and not re.search(r"\b(stop|end|exit|finish|cancel|quit)\b.*\btraining\b", text, re.I):
                self.pending_confirm = {"heard": text, "original": text, "attempt": 1, "mode": "training"}
                await self.say(f"Did you say: {text}?", follow_up=True)
                return
            if tr.confidence < self.cfg.voice.clarify_below_confidence and len(text.split()) > 1:
                self.pending_confirm = {"heard": text, "original": text, "attempt": 1, "mode": "clarify"}
                await self.say(f"Did you say: {text}?", follow_up=True)
                return
            await self._respond(text)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("voice processing failed")
            await self.say("Sorry, something went wrong.", led="error")
        finally:
            self.metrics["total_ms"] = (time.monotonic() - t0) * 1000

    async def _handle_confirmation(self, text: str) -> bool:
        pc = self.pending_confirm
        if not pc:
            return False
        training = self.rt.training
        if YES.match(text):
            self.pending_confirm = None
            outcome = "confirmed" if pc["heard"] == pc["original"] else "corrected"
            training.record(pc["original"], pc["heard"], outcome, source=pc["mode"])
            if pc["mode"] == "training":
                await self.say("Okay, speech recognition updated.", follow_up=False, led="success")
            else:
                await self._respond(pc["heard"])
            return True
        if NO.match(text) and len(text.split()) <= 4:
            if pc["attempt"] >= 3:
                self.pending_confirm = None
                training.record(pc["original"], None, "rejected", source=pc["mode"])
                await self.say("Sorry, I'm still not getting it. You can type the correction on the voice training "
                               "page of the Control Centre.")
                return True
            pc["attempt"] += 1
            pc["awaiting_restatement"] = True
            await self.say("Sorry, what did you say?", follow_up=True)
            return True
        if pc.get("awaiting_restatement"):
            pc["heard"] = text
            pc["awaiting_restatement"] = False
            await self.say(f"Did you say: {text}?", follow_up=True)
            return True
        # Something else entirely: drop the confirmation and treat it as a new request.
        self.pending_confirm = None
        return False

    async def _respond(self, text: str) -> None:
        principal = self.rt.devices.voice_principal(self.device)
        streamer = _SentenceStreamer(self)
        reply = await self.rt.assistant.handle(text, device_id=self.device.id, principal=principal, source="voice",
                                               on_text=streamer.feed)
        if reply.action == "training.start":
            self.training_mode = True
        elif reply.action == "training.stop":
            self.training_mode = self._initial_training = self._training_intro = False
        spoken = await streamer.finish()
        follow = reply.expect_follow_up or self.cfg.voice.follow_up_seconds > 0
        led = "error" if reply.error else None
        if spoken:
            await self._after_speech(follow, led)
        elif reply.speech:
            await self.say(reply.speech, follow_up=follow, led=led)
        else:
            await self.finish()

    # ------------------------------------------------------------------ output
    async def say(self, text: str, follow_up: bool = False, led: str | None = None) -> None:
        """Speak ``text`` on this device, then go idle (or listen for a follow-up)."""
        await self._speak_one(text)
        await self._after_speech(follow_up, led)

    async def _speak_one(self, text: str) -> None:
        if self.state != "speaking":
            self._set_state("speaking")
            await self.led("speaking")
            self._interrupt.clear()
        self._publish("voice.say", text=text)
        if not self.device.has("speaker"):
            return
        t = time.monotonic()
        clip = await self.rt.voice.synthesize(text)
        self.metrics["tts_ms"] = (time.monotonic() - t) * 1000
        clip = clip.resampled(SPEAKER_RATE)
        if self._quiet():
            clip = AudioClip(apply_gain_db(clip.pcm, QUIET_GAIN_DB), clip.rate)
        if self._interrupt.is_set():
            return
        await self.device.play_audio(clip, channel="speech")
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._interrupt.wait(), timeout=clip.seconds + 0.15)

    async def _after_speech(self, follow_up: bool, led: str | None) -> None:
        if self._interrupt.is_set():
            return
        if led:
            await self.led(led)
        if self.pending_confirm or follow_up:
            timeout = 6.0 if self.pending_confirm else max(2.0, self.cfg.voice.follow_up_seconds)
            await self.begin_listening(wake=False, timeout=timeout)
            return
        await self.finish(keep_led=bool(led))

    async def finish(self, keep_led: bool = False) -> None:
        self._set_state("idle")
        await self.device.duck(False)
        if not keep_led:
            await self.led("standby")

    async def interrupt(self) -> None:
        self._interrupt.set()
        await self.device.stop_audio("speech")
        self._publish("voice.interrupted")

    # ------------------------------------------------------------------ alerts
    async def announce(self, text: str, sound: str = "notification") -> None:
        if self.state in ("listening", "processing"):
            await asyncio.sleep(0)  # do not cut the user off; announce after a short wait
        await self.led("notification")
        await self.play_cue(sound)
        await asyncio.sleep(0.6)
        await self.say(text)

    async def ring(self, item: dict[str, Any]) -> None:
        """Ring until the scheduler reports the alarm/timer stopped."""
        if item["id"] in self._ringing:
            return
        self._ringing[item["id"]] = asyncio.current_task()  # type: ignore[assignment]
        label = item.get("name")
        try:
            await self.led("alarm")
            if item["kind"] == "timer":
                await self.say(f"Your {label} timer is done." if label else "Your timer is done.")
            await self.led("alarm")
            for _ in range(int(self.cfg.scheduler.alarm_ring_minutes * 60 / 2.5)):
                if item["id"] not in self._ringing or self.state in ("listening", "processing", "speaking"):
                    await asyncio.sleep(0.5)
                    if item["id"] not in self._ringing:
                        break
                    continue
                await self.play_cue("alarm")
                await asyncio.sleep(2.5)
        finally:
            self._ringing.pop(item["id"], None)
            if self.state == "idle":
                await self.led("standby")

    async def stop_ringing(self, item_id: int) -> None:
        task = self._ringing.pop(item_id, None)
        if task is not None:
            await self.device.stop_audio("speech")

    async def stop_ringing_sound(self) -> None:
        await self.device.stop_audio("speech")

    def info(self) -> dict[str, Any]:
        return {"state": self.state, "training_mode": self.training_mode, "ringing": list(self._ringing),
                "last_transcript": self.last_transcript, "metrics": self.metrics,
                "pending_confirmation": bool(self.pending_confirm)}


class _SentenceStreamer:
    """Collects streamed text and speaks complete sentences as soon as they arrive."""

    def __init__(self, pipeline: VoicePipeline):
        self.p = pipeline
        self.buf = ""
        self.spoken = False
        self.queue: asyncio.Queue[str | None] = asyncio.Queue()
        self.worker: asyncio.Task | None = None

    async def feed(self, delta: str) -> None:
        self.buf += delta
        parts = SENTENCE_END.split(self.buf)
        if len(parts) > 1:
            for sentence in parts[:-1]:
                await self._enqueue(sentence)
            self.buf = parts[-1]

    async def _enqueue(self, sentence: str) -> None:
        sentence = sentence.strip()
        if not sentence:
            return
        if self.worker is None:
            self.worker = asyncio.create_task(self._run())
        self.spoken = True
        await self.queue.put(sentence)

    async def _run(self) -> None:
        while True:
            s = await self.queue.get()
            if s is None or self.p._interrupt.is_set():
                return
            await self.p._speak_one(s)

    async def finish(self) -> bool:
        if self.spoken and self.buf.strip():
            await self._enqueue(self.buf)
        self.buf = ""
        if self.worker is not None:
            await self.queue.put(None)
            await self.worker
        return self.spoken
