"""Builds the configured speech engines and reports honestly which ones are working."""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from typing import Any

from .audio import AudioClip
from .providers.base import ProviderUnavailable, SpeechToText, TextToSpeech, Transcript, WakeWordProvider
from .providers.tone import ToneTTS
from .vad import VadSettings, VoiceActivityDetector, make_vad

log = logging.getLogger("jarvis.voice")


class VoiceEngines:
    def __init__(self, rt):
        self.rt = rt
        self.wake: WakeWordProvider | None = None
        self.stt: SpeechToText | None = None
        self.tts: TextToSpeech = ToneTTS()
        self.status: dict[str, dict[str, Any]] = {}
        self._tts_cache: OrderedDict[str, AudioClip] = OrderedDict()
        self._lock = asyncio.Lock()
        self.loaded = False
        self.generation = 0  # bumped on every rebuild so per-device wake detectors are recreated

    # ------------------------------------------------------------------ construction
    def _cfg(self):
        return self.rt.config.voice

    def build(self) -> None:
        cfg = self._cfg()
        models = self.rt.paths.models
        self._tts_cache.clear()
        self.generation += 1
        # wake word (host-side; devices that detect on-board report wakes themselves)
        self.wake = None
        w = cfg.wake
        if w.engine == "openwakeword":
            self.wake = self._try("wake", lambda: _local().OpenWakeWord(w.model, w.threshold, w.min_frames,
                                                                        _custom(models / "oww", w.model),
                                                                        models / "oww"))
        elif w.engine in ("device", "disabled"):
            self.status["wake"] = {"engine": w.engine, "ok": True,
                                   "detail": "wake word detected on the device" if w.engine == "device"
                                   else "wake word disabled (push-to-talk only)"}
        elif w.engine == "wyoming":
            self.status["wake"] = {"engine": "wyoming", "ok": False,
                                   "detail": "Wyoming wake-word streaming is not implemented yet; use openwakeword"}
        # speech recognition
        a = cfg.asr
        self.stt = None
        if a.engine == "faster-whisper":
            self.stt = self._try("asr", lambda: _local().FasterWhisper(a.model, a.compute_type, models / "whisper",
                                                                       a.beam_size, a.language))
        elif a.engine == "vosk":
            self.stt = self._try("asr", lambda: _local().Vosk(a.vosk_model_path))
        elif a.engine == "wyoming":
            from .providers.remote import WyomingSTT

            self.stt = self._try("asr", lambda: WyomingSTT(a.wyoming_uri, a.language))
        else:
            self.status["asr"] = {"engine": "disabled", "ok": False, "detail": "speech recognition disabled"}
        # speech synthesis
        t = cfg.tts
        tts: TextToSpeech | None = None
        if t.engine == "piper":
            tts = self._try("tts", lambda: _local().Piper(t.voice, models / "piper", t.speed, t.volume,
                                                          t.pitch_semitones))
        elif t.engine == "wyoming":
            from .providers.remote import WyomingTTS

            tts = self._try("tts", lambda: WyomingTTS(t.wyoming_uri, t.voice))
        else:
            self.status["tts"] = {"engine": "tone", "ok": False,
                                  "detail": "speech output disabled; tones only (text shown in the Control Centre)"}
        if tts is None and t.engine != "tone":
            self.status["tts"]["detail"] += " — falling back to tones"
        self.tts = tts or ToneTTS()
        self.loaded = True

    def _try(self, kind: str, factory):
        try:
            engine = factory()
        except ProviderUnavailable as exc:
            self.status[kind] = {"engine": None, "ok": False, "detail": str(exc)}
            log.warning("%s engine unavailable: %s", kind, exc)
            return None
        except Exception as exc:  # noqa: BLE001 - a broken engine must not stop JARVIS
            self.status[kind] = {"engine": None, "ok": False, "detail": f"failed to start: {exc}"}
            log.exception("%s engine failed to start", kind)
            return None
        self.status[kind] = {"engine": engine.name, "ok": True, "detail": "ready"}
        return engine

    def make_wake(self, threshold: float | None = None) -> WakeWordProvider | None:
        """Wake detectors keep audio state, so every device stream gets its own instance.

        ``threshold`` is the device's own sensitivity, if it has one; otherwise the default applies.
        """
        if self.wake is None:
            return None
        clone = getattr(self.wake, "clone", None)
        det = clone() if callable(clone) else self.wake
        if threshold is not None and det is not self.wake and hasattr(det, "set_threshold"):
            det.set_threshold(threshold)
        return det

    def make_vad(self) -> VoiceActivityDetector:
        v = self._cfg().vad
        return make_vad(v.engine, VadSettings(v.silence_ms, v.min_speech_ms, v.start_timeout_seconds,
                                              v.max_listen_seconds, v.energy_ratio), self.rt.paths.models / "oww")

    # ------------------------------------------------------------------ use
    async def transcribe(self, pcm16k: bytes) -> Transcript:
        if self.stt is None:
            raise ProviderUnavailable(self.status.get("asr", {}).get("detail", "speech recognition unavailable"))
        hotwords = self.rt.training.hotwords() if hasattr(self.rt, "training") else []
        tr = await self.stt.transcribe(pcm16k, hotwords)
        if hasattr(self.rt, "training"):
            tr.text = self.rt.training.apply(tr.text)
        return tr

    async def synthesize(self, text: str) -> AudioClip:
        key = f"{getattr(self.tts, 'voice', '')}|{text}"
        if key in self._tts_cache:
            self._tts_cache.move_to_end(key)
            return self._tts_cache[key]
        try:
            clip = await self.tts.synthesize(text)
        except ProviderUnavailable as exc:
            log.warning("TTS failed: %s", exc)
            clip = await ToneTTS().synthesize(text)
        if len(text) <= 80:
            self._tts_cache[key] = clip
            while len(self._tts_cache) > 64:
                self._tts_cache.popitem(last=False)
        return clip

    async def warm_up(self) -> None:
        for engine in (self.stt, self.tts):
            if engine is not None:
                try:
                    await engine.warm_up()
                except Exception as exc:  # noqa: BLE001
                    log.warning("warm-up of %s failed: %s", engine.name, exc)

    def status_summary(self) -> dict[str, Any]:
        return {"engines": self.status, "speech_output": self.tts.is_speech,
                "wake_phrase": "Jarvis", "wake_threshold": self._cfg().wake.threshold}

    def status_line(self) -> str:
        parts = []
        for kind in ("wake", "asr", "tts"):
            st = self.status.get(kind, {})
            parts.append(f"{kind} {'ok' if st.get('ok') else 'unavailable'}" +
                         (f" ({st.get('engine')})" if st.get("engine") else ""))
        return "Voice: " + " · ".join(parts)

    def diagnostics(self) -> list[dict[str, Any]]:
        return [{"check": f"voice {k}", "ok": bool(v.get("ok")) or v.get("engine") in ("disabled", "device"),
                 "detail": v.get("detail", "")} for k, v in self.status.items()]


def _local():
    from .providers import local

    return local


def _custom(directory, name):
    """A custom wake-word model dropped into <data>/models/oww/<name>.onnx takes precedence."""
    p = directory / f"{name}.onnx"
    return p if p.exists() else None
