"""Language-model provider interface.

JARVIS uses Claude as its only language model; this interface exists so the Claude
integration can be swapped between access methods (direct API today; other *legitimate*
Claude services later) and so tests can use a scripted fake. It is not an invitation to plug
in other LLM vendors.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any
from collections.abc import Awaitable, Callable


class ProviderError(Exception):
    """Raised for provider failures, with a message suitable for speaking to the user."""

    def __init__(self, message: str, kind: str = "error", retryable: bool = False):
        super().__init__(message)
        self.kind = kind  # auth | rate_limit | offline | overloaded | refused | bad_request | error
        self.retryable = retryable


@dataclass
class ToolCall:
    id: str
    name: str
    input: Any


@dataclass
class ToolOutcome:
    content: str
    is_error: bool = False


@dataclass
class AIRequest:
    model: str
    system: str
    messages: list[dict[str, Any]]
    max_tokens: int = 2048
    effort: str | None = None
    thinking: str = "none"            # "adaptive" | "none"
    tools: list[dict[str, Any]] = field(default_factory=list)
    timeout: float = 30.0
    max_tool_iterations: int = 4


@dataclass
class AIResponse:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    stop_reason: str | None = None
    latency_ms: int = 0
    refused: bool = False
    truncated: bool = False
    tool_calls: list[str] = field(default_factory=list)


TextCallback = Callable[[str], Awaitable[None] | None]
ToolExecutor = Callable[[ToolCall], Awaitable[ToolOutcome]]


class LanguageModelProvider(ABC):
    name: str = "provider"

    @abstractmethod
    def available(self) -> tuple[bool, str]:
        """(usable, human-readable reason)."""

    @abstractmethod
    async def complete(self, request: AIRequest, on_text: TextCallback | None = None,
                       run_tool: ToolExecutor | None = None) -> AIResponse:
        """Run one user turn (including any tool calls) and return the final answer."""

    async def list_models(self) -> list[dict[str, Any]]:
        return []

    async def close(self) -> None:
        return None
