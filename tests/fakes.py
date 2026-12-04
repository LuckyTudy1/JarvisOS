"""Test doubles. These exist only in the test-suite and are never used by the product.

* ScriptedProvider stands in for Claude so routing, tool use, refusals and accounting can be
  tested without an API key or network access. It is not a language model.
* FakeSTT / FakeTTS stand in for speech engines.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from jarvis.ai.providers.base import AIRequest, AIResponse, LanguageModelProvider, ProviderError, ToolCall
from jarvis.voice.audio import AudioClip
from jarvis.voice.providers.base import SpeechToText, TextToSpeech, Transcript


@dataclass
class Script:
    text: str = "Scripted answer."
    tool: tuple[str, dict] | None = None   # ask the registry to run this tool first
    refused: bool = False
    error: ProviderError | None = None
    input_tokens: int = 100
    output_tokens: int = 20


class ScriptedProvider(LanguageModelProvider):
    name = "scripted-test-double"

    def __init__(self, scripts: list[Script] | None = None, available: bool = True):
        self.scripts = list(scripts or [])
        self._available = available
        self.requests: list[AIRequest] = []
        self.tool_outcomes: list[Any] = []

    def available(self) -> tuple[bool, str]:
        return (True, "test double") if self._available else (False, "No Claude API credential is configured.")

    async def complete(self, request: AIRequest, on_text=None, run_tool=None) -> AIResponse:
        self.requests.append(request)
        script = self.scripts.pop(0) if self.scripts else Script()
        if script.error:
            raise script.error
        calls = []
        if script.tool and run_tool:
            name, inp = script.tool
            outcome = await run_tool(ToolCall("toolu_test", name, inp))
            self.tool_outcomes.append(outcome)
            calls.append(name)
        if on_text and not script.refused:
            for word in script.text.split(" "):
                res = on_text(word + " ")
                if hasattr(res, "__await__"):
                    await res
        return AIResponse(text="" if script.refused else script.text, model=request.model,
                          input_tokens=script.input_tokens, output_tokens=script.output_tokens,
                          stop_reason="refusal" if script.refused else "end_turn", refused=script.refused,
                          latency_ms=5, tool_calls=calls)

    async def list_models(self) -> list[dict[str, Any]]:
        return []


class FakeSTT(SpeechToText):
    name = "fake-stt"

    def __init__(self, transcripts: list[tuple[str, float]] | None = None):
        self.transcripts = list(transcripts or [])
        self.calls = 0

    async def transcribe(self, pcm16k: bytes, hotwords=None) -> Transcript:
        self.calls += 1
        text, conf = self.transcripts.pop(0) if self.transcripts else ("", 0.0)
        return Transcript(text, conf, 1, self.name)


class FakeTTS(TextToSpeech):
    name = "fake-tts"
    voice = "fake"

    def __init__(self):
        self.spoken: list[str] = []

    async def synthesize(self, text: str) -> AudioClip:
        # What was *said* is recorded from voice.say events by the tests (synthesis may be cached).
        return AudioClip(b"\x00\x00" * 480, 48000)  # 10 ms of silence


@dataclass
class Recorder:
    events: list = field(default_factory=list)

    def __call__(self, event):
        self.events.append(event)

    def topics(self) -> list[str]:
        return [e.topic for e in self.events]


class FakeLocalModel:
    """A stand-in for the local llama.cpp model: replies are scripted, prompts are recorded.
    Each reply is streamed in small pieces, the way the real model streams tokens."""

    def __init__(self, replies: list[str] | None = None, finish_reason: str = "stop"):
        self.replies = list(replies or [])
        self.finish_reason = finish_reason
        self.prompts: list[list[dict]] = []
        self.loaded = False
        self.load_seconds = 0.01
        self.path = None

    def __call__(self, path, threads, context_tokens):  # used as LocalAI.model_factory
        self.path = path
        return self

    def load(self) -> None:
        self.loaded = True

    def unload(self) -> None:
        self.loaded = False

    def generate(self, messages, max_tokens, temperature, on_piece=None, cancel=None):
        self.load()
        self.prompts.append(messages)
        text = self.replies.pop(0) if self.replies else "A scripted local answer."
        for i in range(0, len(text), 7):
            if on_piece:
                on_piece(text[i:i + 7])
        return {"text": text, "finish_reason": self.finish_reason, "prompt_tokens": 50,
                "answer_tokens": len(text.split()), "seconds": 0.01, "first_piece_seconds": 0.001}
