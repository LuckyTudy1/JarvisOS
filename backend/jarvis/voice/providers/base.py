"""Speech engine interfaces. Engines are replaceable without touching the pipeline."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from ..audio import AudioClip


class ProviderUnavailable(Exception):
    """The engine cannot run here (package or model missing, server unreachable)."""


@dataclass
class WakeDetection:
    phrase: str
    score: float


@dataclass
class Transcript:
    text: str
    confidence: float = 1.0        # 0..1, engine-specific estimate
    latency_ms: int = 0
    engine: str = ""
    alternatives: list[str] = field(default_factory=list)


class WakeWordProvider(ABC):
    name = "wake"
    phrase = "Jarvis"

    @abstractmethod
    def process(self, pcm16k: bytes) -> list[WakeDetection]:
        """Feed microphone audio (16 kHz s16le); returns detections (usually empty)."""

    def reset(self) -> None:
        return None

    def set_threshold(self, threshold: float) -> None:
        return None


class SpeechToText(ABC):
    name = "asr"

    @abstractmethod
    async def transcribe(self, pcm16k: bytes, hotwords: list[str] | None = None) -> Transcript:
        ...

    async def warm_up(self) -> None:
        return None


class TextToSpeech(ABC):
    name = "tts"
    voice = ""
    is_speech = True  # False for the tone fallback (it cannot actually speak)

    @abstractmethod
    async def synthesize(self, text: str) -> AudioClip:
        ...

    async def warm_up(self) -> None:
        return None
