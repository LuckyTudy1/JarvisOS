"""Fallback "speech" output used when no TTS engine is available.

It cannot speak: it plays a short confirmation or error tone so the user gets *some* feedback,
and the text reply is still shown in the Control Centre. ``is_speech`` is False so the rest of
JARVIS (and the dashboard) knows speech output is degraded.
"""

from __future__ import annotations

from ..audio import AudioClip
from ..sounds import cue
from .base import TextToSpeech


class ToneTTS(TextToSpeech):
    name = "tone"
    voice = "tone"
    is_speech = False

    async def synthesize(self, text: str) -> AudioClip:
        lowered = text.lower()
        bad = any(w in lowered for w in ("sorry", "can't", "cannot", "unable", "error", "isn't"))
        return cue("error" if bad else "soft")
