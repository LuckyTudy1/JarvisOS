"""In-process speech engines (optional dependencies, installed with ``pip install jarvis-os[voice-local]``).

* openWakeWord ``hey_jarvis`` - Apache-2.0 code; the pre-trained model is CC BY-NC-SA 4.0
  (non-commercial use only). It responds to "Jarvis" as well as "Hey Jarvis".
* faster-whisper (MIT) with Whisper ``base.en``/``tiny.en`` weights (MIT).
* Piper (GPL-3.0) with the ``en_GB-alan-medium`` voice. Piper is imported only at runtime when
  selected; see docs/licensing.md for distribution notes.
* Vosk (Apache-2.0) as a lightweight alternative recogniser.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import time
import wave
from pathlib import Path

import numpy as np

from ..audio import AudioClip, pitch_shift, to_array
from .base import ProviderUnavailable, SpeechToText, TextToSpeech, Transcript, WakeDetection, WakeWordProvider

log = logging.getLogger("jarvis.voice.engines")


class OpenWakeWord(WakeWordProvider):
    name = "openwakeword"
    CHUNK = 1280  # 80 ms at 16 kHz, the model's native step

    def __init__(self, model: str = "hey_jarvis", threshold: float = 0.5, min_frames: int = 2,
                 custom_model_path: Path | None = None, model_dir: Path | None = None):
        try:
            import openwakeword  # noqa: F401
        except ImportError as exc:
            raise ProviderUnavailable("openwakeword is not installed (pip install jarvis-os[voice-local])") from exc
        from . import oww_compat

        path = oww_compat.wake_model_path(model, model_dir, custom_model_path)
        if path is None:
            raise ProviderUnavailable(f"wake-word model '{model}' not found (run scripts/fetch_models.py)")
        self._args = (model, threshold, min_frames, custom_model_path, model_dir)
        try:
            self._model = oww_compat.load_model(path, model_dir)
        except (OSError, ValueError) as exc:  # e.g. 0.5+ without its downloaded feature models
            raise ProviderUnavailable(f"openWakeWord couldn't load '{model}': {exc} (run scripts/fetch_models.py)") from exc
        self._key = next(iter(self._model.models))
        self.threshold = threshold
        self.min_frames = max(1, min_frames)
        self.phrase = "Jarvis"
        self._buf = b""
        self._hits = 0
        self.last_score = 0.0

    def set_threshold(self, threshold: float) -> None:
        self.threshold = threshold

    def clone(self) -> "OpenWakeWord":
        """A detector with its own audio state, for another device's microphone stream."""
        model, _, _, custom, model_dir = self._args
        return OpenWakeWord(model, self.threshold, self.min_frames, custom, model_dir)

    def reset(self) -> None:
        self._model.reset()
        self._buf = b""
        self._hits = 0

    def process(self, pcm16k: bytes) -> list[WakeDetection]:
        self._buf += pcm16k
        out: list[WakeDetection] = []
        step = self.CHUNK * 2
        while len(self._buf) >= step:
            chunk, self._buf = self._buf[:step], self._buf[step:]
            score = float(self._model.predict(to_array(chunk))[self._key])
            self.last_score = score
            if score >= self.threshold:
                self._hits += 1
                if self._hits >= self.min_frames:
                    out.append(WakeDetection(self.phrase, score))
                    self._model.reset()
                    self._hits = 0
            else:
                self._hits = 0
        return out


class FasterWhisper(SpeechToText):
    name = "faster-whisper"

    def __init__(self, model: str, compute_type: str, download_root: Path, beam_size: int = 1, language: str = "en"):
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise ProviderUnavailable("faster-whisper is not installed (pip install jarvis-os[voice-local])") from exc
        self._cls = WhisperModel
        self.model_name, self.compute_type = model, compute_type
        self.download_root = download_root
        self.beam_size, self.language = beam_size, language
        self._model = None
        self._lock = asyncio.Lock()

    def _load(self):
        if self._model is None:
            t = time.perf_counter()
            opts = {"device": "cpu", "compute_type": self.compute_type, "download_root": str(self.download_root)}
            try:
                # Use the copy on disk without asking huggingface.co about it first, so JARVIS
                # contacts no one when it starts, and starts the same with the internet down.
                self._model = self._cls(self.model_name, local_files_only=True, **opts)
            except FileNotFoundError:  # not downloaded yet (huggingface_hub's LocalEntryNotFoundError)
                log.info("downloading Whisper %s into %s", self.model_name, self.download_root)
                self._model = self._cls(self.model_name, **opts)
            log.info("loaded Whisper %s (%s) in %.1fs", self.model_name, self.compute_type, time.perf_counter() - t)
        return self._model

    async def warm_up(self) -> None:
        await asyncio.to_thread(self._load)

    def _run(self, pcm16k: bytes, hotwords: list[str] | None) -> Transcript:
        model = self._load()
        audio = to_array(pcm16k).astype(np.float32) / 32768.0
        prompt = None
        if hotwords:
            prompt = "Jarvis. " + ", ".join(hotwords[:40]) + "."
        t = time.perf_counter()
        segments, _info = model.transcribe(audio, language=self.language, beam_size=self.beam_size,
                                           vad_filter=False, initial_prompt=prompt, condition_on_previous_text=False)
        segs = list(segments)
        text = "".join(s.text for s in segs).strip()
        if segs:
            avg_lp = sum(s.avg_logprob for s in segs) / len(segs)
            no_speech = max(s.no_speech_prob for s in segs)
            conf = max(0.0, min(1.0, math.exp(avg_lp) * (1 - no_speech * 0.5)))
        else:
            conf = 0.0
        return Transcript(text, conf, int((time.perf_counter() - t) * 1000), self.name)

    async def transcribe(self, pcm16k: bytes, hotwords: list[str] | None = None) -> Transcript:
        async with self._lock:
            return await asyncio.to_thread(self._run, pcm16k, hotwords)


class Vosk(SpeechToText):
    name = "vosk"

    def __init__(self, model_path: str | None):
        try:
            import vosk
        except ImportError as exc:
            raise ProviderUnavailable("vosk is not installed (pip install jarvis-os[voice-vosk])") from exc
        if not model_path or not Path(model_path).exists():
            raise ProviderUnavailable("set voice.asr.vosk_model_path to a downloaded Vosk model directory")
        vosk.SetLogLevel(-1)
        self._model = vosk.Model(model_path)
        self._vosk = vosk

    def _run(self, pcm16k: bytes) -> Transcript:
        t = time.perf_counter()
        rec = self._vosk.KaldiRecognizer(self._model, 16000)
        rec.SetWords(True)
        rec.AcceptWaveform(pcm16k)
        res = json.loads(rec.FinalResult())
        words = res.get("result") or []
        conf = sum(w.get("conf", 0) for w in words) / len(words) if words else 0.0
        return Transcript(res.get("text", ""), conf, int((time.perf_counter() - t) * 1000), self.name)

    async def transcribe(self, pcm16k: bytes, hotwords: list[str] | None = None) -> Transcript:
        return await asyncio.to_thread(self._run, pcm16k)


class Piper(TextToSpeech):
    name = "piper"

    def __init__(self, voice: str, models_dir: Path, speed: float = 1.0, volume: float = 1.0,
                 pitch_semitones: float = 0.0):
        try:
            from piper import PiperVoice, SynthesisConfig
        except ImportError as exc:
            raise ProviderUnavailable("piper-tts is not installed (pip install jarvis-os[voice-local])") from exc
        path = models_dir / f"{voice}.onnx"
        if not path.exists():
            raise ProviderUnavailable(f"Piper voice {voice} not found in {models_dir} (run scripts/fetch_models.py)")
        self.voice = voice
        self._voice = PiperVoice.load(str(path))
        # Pitch: synthesise longer by the pitch ratio, then play it back faster (see pitch_shift).
        self.pitch = max(-6.0, min(6.0, pitch_semitones))
        stretch = 2 ** (self.pitch / 12)
        self._cfg = SynthesisConfig(length_scale=stretch / max(0.5, min(2.0, speed)), volume=max(0.1, min(2.0, volume)))
        self._lock = asyncio.Lock()

    def _run(self, text: str) -> AudioClip:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            self._voice.synthesize_wav(text, wf, syn_config=self._cfg)
        buf.seek(0)
        with wave.open(buf) as wf:
            return AudioClip(pitch_shift(wf.readframes(wf.getnframes()), self.pitch), wf.getframerate())

    async def synthesize(self, text: str) -> AudioClip:
        async with self._lock:
            return await asyncio.to_thread(self._run, text)

    async def warm_up(self) -> None:
        await self.synthesize("Ready.")
