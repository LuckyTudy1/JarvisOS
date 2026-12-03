"""Voice activity detection used to decide when the user has finished speaking.

``EnergyVAD`` adapts to the room's noise floor and needs no model. ``SileroVAD`` uses the
Silero VAD ONNX model bundled with openWakeWord when that package is installed and is more
robust to background noise (music, television). Both process 16 kHz s16le audio and drive the
same end-pointing state machine.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .audio import to_array

FRAME = 480  # 30 ms at 16 kHz


@dataclass
class VadSettings:
    silence_ms: int = 800
    min_speech_ms: int = 250
    start_timeout_seconds: float = 6.0
    max_listen_seconds: float = 12.0
    energy_ratio: float = 3.0
    speech_threshold: float = 0.5  # Silero probability


class EndPointer:
    """Turns per-frame speech decisions into listen events.

    ``feed`` returns one of: None (keep listening), "speech_start", "end" (utterance finished),
    "no_speech" (start timeout) or "max" (maximum length reached)."""

    def __init__(self, settings: VadSettings):
        self.s = settings
        self.reset()

    def reset(self) -> None:
        self.elapsed_ms = 0
        self.speech_ms = 0
        self.silence_ms = 0
        self.started = False

    def update(self, is_speech: bool, frame_ms: int = 30) -> str | None:
        self.elapsed_ms += frame_ms
        event = None
        if is_speech:
            self.speech_ms += frame_ms
            self.silence_ms = 0
            if not self.started and self.speech_ms >= min(self.s.min_speech_ms, 120):
                self.started = True
                event = "speech_start"
        else:
            self.silence_ms += frame_ms
            if not self.started:
                self.speech_ms = max(0, self.speech_ms - frame_ms)
        if self.started and self.silence_ms >= self.s.silence_ms and self.speech_ms >= self.s.min_speech_ms:
            return "end"
        if not self.started and self.elapsed_ms >= self.s.start_timeout_seconds * 1000:
            return "no_speech"
        if self.elapsed_ms >= self.s.max_listen_seconds * 1000:
            return "max"
        return event


class VoiceActivityDetector:
    name = "base"

    def __init__(self, settings: VadSettings):
        self.settings = settings
        self.endpointer = EndPointer(settings)
        self._buf = b""

    def reset(self) -> None:
        self.endpointer.reset()
        self._buf = b""

    def is_speech(self, frame: np.ndarray) -> bool:  # pragma: no cover - abstract
        raise NotImplementedError

    def feed(self, pcm: bytes) -> list[str]:
        """Feed 16 kHz PCM; returns events in order (usually zero or one)."""
        self._buf += pcm
        events = []
        step = FRAME * 2
        while len(self._buf) >= step:
            frame, self._buf = to_array(self._buf[:step]), self._buf[step:]
            ev = self.endpointer.update(self.is_speech(frame))
            if ev:
                events.append(ev)
                if ev in ("end", "no_speech", "max"):
                    break
        return events


class EnergyVAD(VoiceActivityDetector):
    name = "energy"

    def __init__(self, settings: VadSettings):
        super().__init__(settings)
        self.noise = None

    def reset(self) -> None:
        super().reset()
        # keep the learnt noise floor between utterances

    def is_speech(self, frame: np.ndarray) -> bool:
        f = frame.astype(np.float32)
        energy = float(np.sqrt(np.mean(f * f))) + 1.0
        if self.noise is None:
            self.noise = max(energy, 50.0)
        speech = energy > self.noise * self.settings.energy_ratio and energy > 300.0
        if not speech:
            # slow adaptation of the noise floor during non-speech
            self.noise = 0.95 * self.noise + 0.05 * max(energy, 30.0)
        return speech


class SileroVAD(VoiceActivityDetector):
    name = "silero"

    def __init__(self, settings: VadSettings):
        super().__init__(settings)
        from openwakeword.vad import VAD  # bundled silero_vad.onnx (MIT)

        self._vad = VAD()

    def reset(self) -> None:
        super().reset()
        self._vad.reset_states()

    def is_speech(self, frame: np.ndarray) -> bool:
        return float(self._vad.predict(frame, frame_size=FRAME)) >= self.settings.speech_threshold


def make_vad(engine: str, settings: VadSettings) -> VoiceActivityDetector:
    if engine == "silero":
        try:
            return SileroVAD(settings)
        except Exception:  # noqa: BLE001 - fall back if onnxruntime/openwakeword is missing
            pass
    return EnergyVAD(settings)

