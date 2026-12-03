"""Speech engines reached over the Wyoming protocol (separate process or another computer)."""

from __future__ import annotations

import time

from ..audio import AudioClip
from ..wyoming import wyoming_synthesize, wyoming_transcribe
from .base import ProviderUnavailable, SpeechToText, TextToSpeech, Transcript


class WyomingSTT(SpeechToText):
    name = "wyoming"

    def __init__(self, uri: str, language: str = "en"):
        self.uri, self.language = uri, language

    async def transcribe(self, pcm16k: bytes, hotwords: list[str] | None = None) -> Transcript:
        t = time.perf_counter()
        try:
            text = await wyoming_transcribe(self.uri, pcm16k, self.language)
        except (OSError, ConnectionError, TimeoutError) as exc:
            raise ProviderUnavailable(f"speech recognition server {self.uri} unreachable: {exc}") from exc
        # Wyoming transcripts carry no confidence; report a neutral value.
        return Transcript(text, 0.8, int((time.perf_counter() - t) * 1000), self.name)


class WyomingTTS(TextToSpeech):
    name = "wyoming"

    def __init__(self, uri: str, voice: str | None = None):
        self.uri, self.voice = uri, voice or ""

    async def synthesize(self, text: str) -> AudioClip:
        try:
            pcm, rate = await wyoming_synthesize(self.uri, text, self.voice or None)
        except (OSError, ConnectionError, TimeoutError) as exc:
            raise ProviderUnavailable(f"speech synthesis server {self.uri} unreachable: {exc}") from exc
        return AudioClip(pcm, rate)
