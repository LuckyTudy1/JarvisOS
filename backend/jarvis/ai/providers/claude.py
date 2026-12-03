"""Claude via the official Anthropic Python SDK (Messages API).

Access requires an Anthropic API key that the owner enters in the Control Centre (stored
encrypted in the JARVIS secret store) or supplies as ``ANTHROPIC_API_KEY`` in the service
environment. A Claude.ai subscription login cannot be used by third-party software, and JARVIS
never reuses browser sessions. Without a key this provider reports itself unavailable and
JARVIS keeps working with its local (Level 1) features.

Design notes
* Inter-turn history is plain text only. Tool-use blocks exist only inside a single turn,
  where the full ``response.content`` is appended back exactly as returned.
* Streaming is used for every request so the first sentence can be spoken while the rest is
  still generating, and so long answers never hit request time-outs.
* Client tools set ``eager_input_streaming`` and every tool input is validated by the tool
  registry before it runs; a truncated (``max_tokens``) tool call is never executed.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import time
from typing import Any

from .base import AIRequest, AIResponse, LanguageModelProvider, ProviderError, TextCallback, ToolCall, ToolExecutor

log = logging.getLogger("jarvis.ai.claude")

SECRET_NAME = "anthropic.api_key"


class ClaudeProvider(LanguageModelProvider):
    name = "claude"

    def __init__(self, secrets, environ: dict[str, str] | None = None):
        self._secrets = secrets
        self._environ = environ if environ is not None else os.environ
        self._client = None
        self._client_key: str | None = None
        self.last_error: str | None = None

    # ------------------------------------------------------------------ credentials
    def _api_key(self) -> str | None:
        try:
            key = self._secrets.get(SECRET_NAME)
        except Exception:  # noqa: BLE001 - unreadable store is reported by diagnostics
            key = None
        return key or self._environ.get("ANTHROPIC_API_KEY") or None

    def credential_source(self) -> str | None:
        try:
            if self._secrets.get(SECRET_NAME):
                return "secret store"
        except Exception:  # noqa: BLE001
            pass
        return "environment" if self._environ.get("ANTHROPIC_API_KEY") else None

    def available(self) -> tuple[bool, str]:
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False, "The anthropic Python package is not installed."
        if not self._api_key():
            return False, ("No Claude API credential is configured. Add an Anthropic API key in the "
                           "Control Centre (AI models page) to enable Claude.")
        return True, "Claude API credential configured."

    def _get_client(self):
        key = self._api_key()
        if not key:
            raise ProviderError("Claude isn't connected yet. The owner can add an API key in the Control Centre.",
                                kind="auth")
        if self._client is None or key != self._client_key:
            from anthropic import AsyncAnthropic

            self._client = AsyncAnthropic(api_key=key, max_retries=2)
            self._client_key = key
        return self._client

    def reset_client(self) -> None:
        self._client = None
        self._client_key = None

    # ------------------------------------------------------------------ models
    async def list_models(self) -> list[dict[str, Any]]:
        client = self._get_client()
        out = []
        try:
            async for info in client.models.list(limit=100):
                out.append(info.model_dump(mode="json"))
        except Exception as exc:  # noqa: BLE001
            raise _translate(exc) from exc
        return out

    async def test_connection(self) -> dict[str, Any]:
        models = await self.list_models()
        return {"ok": True, "models": len(models)}

    # ------------------------------------------------------------------ completion
    def _params(self, req: AIRequest, messages: list[dict[str, Any]]) -> dict[str, Any]:
        params: dict[str, Any] = {
            "model": req.model,
            "max_tokens": req.max_tokens,
            "system": req.system,
            "messages": messages,
        }
        if req.thinking == "adaptive":
            params["thinking"] = {"type": "adaptive"}
        if req.effort:
            params["output_config"] = {"effort": req.effort}
        if req.tools:
            params["tools"] = [dict(t, eager_input_streaming=True) for t in req.tools]
        return params

    async def complete(self, request: AIRequest, on_text: TextCallback | None = None,
                       run_tool: ToolExecutor | None = None) -> AIResponse:
        client = self._get_client()
        started = time.monotonic()
        messages: list[dict[str, Any]] = list(request.messages)
        texts: list[str] = []
        in_tokens = out_tokens = 0
        tool_names: list[str] = []
        stop_reason = None
        json_retries = 0
        iterations = 0
        final_model = request.model
        while True:
            try:
                async with asyncio.timeout(request.timeout):
                    async with client.messages.stream(**self._params(request, messages)) as stream:
                        async for event in stream:
                            if event.type == "text" and on_text is not None:
                                res = on_text(event.text)
                                if inspect.isawaitable(res):
                                    await res
                        response = await stream.get_final_message()
                json_retries = 0
            except ValueError as exc:
                # Tool input JSON the SDK could not parse at all: re-issue the turn (bounded).
                json_retries += 1
                if json_retries > 2:
                    raise ProviderError("Claude sent a malformed tool request.", kind="error") from exc
                continue
            except TimeoutError as exc:
                raise ProviderError("Claude took too long to answer.", kind="timeout", retryable=True) from exc
            except ProviderError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise _translate(exc) from exc

            usage = getattr(response, "usage", None)
            in_tokens += getattr(usage, "input_tokens", 0) or 0
            out_tokens += getattr(usage, "output_tokens", 0) or 0
            final_model = getattr(response, "model", request.model) or request.model
            stop_reason = response.stop_reason
            turn_text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
            if turn_text:
                texts.append(turn_text)

            if stop_reason == "refusal":
                return AIResponse(text="".join(texts).strip(), model=final_model, input_tokens=in_tokens,
                                  output_tokens=out_tokens, stop_reason=stop_reason, refused=True,
                                  latency_ms=_ms(started), tool_calls=tool_names)
            if stop_reason == "pause_turn":
                messages.append({"role": "assistant", "content": response.content})
                continue
            tool_uses = [b for b in response.content if getattr(b, "type", "") == "tool_use"]
            if not tool_uses or run_tool is None:
                break
            if stop_reason == "max_tokens":
                log.warning("tool input truncated by max_tokens; not executing")
                break
            iterations += 1
            if iterations > request.max_tool_iterations:
                log.warning("tool iteration limit reached")
                break
            messages.append({"role": "assistant", "content": response.content})
            results = []
            for block in tool_uses:
                tool_names.append(block.name)
                outcome = await run_tool(ToolCall(block.id, block.name, block.input))
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": outcome.content,
                                "is_error": outcome.is_error})
            messages.append({"role": "user", "content": results})

        return AIResponse(text="\n".join(t.strip() for t in texts if t.strip()), model=final_model,
                          input_tokens=in_tokens, output_tokens=out_tokens, stop_reason=stop_reason,
                          truncated=stop_reason == "max_tokens", latency_ms=_ms(started), tool_calls=tool_names)

    async def close(self) -> None:
        if self._client is not None:
            try:
                await self._client.close()
            except Exception:  # noqa: BLE001
                pass
            self._client = None


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _translate(exc: Exception) -> ProviderError:
    """Map SDK exceptions to user-facing ProviderErrors (most specific first)."""
    try:
        import anthropic
    except ImportError:  # pragma: no cover
        return ProviderError(str(exc))
    if isinstance(exc, anthropic.AuthenticationError):
        return ProviderError("Claude rejected the API key. The owner needs to update it in the Control Centre.",
                             kind="auth")
    if isinstance(exc, anthropic.PermissionDeniedError):
        return ProviderError("The Claude API key doesn't have permission for that model.", kind="auth")
    if isinstance(exc, anthropic.RateLimitError):
        return ProviderError("Claude is rate-limiting requests right now. Try again in a moment.",
                             kind="rate_limit", retryable=True)
    if isinstance(exc, anthropic.NotFoundError):
        return ProviderError("That Claude model isn't available to this API key.", kind="bad_request")
    if isinstance(exc, anthropic.BadRequestError):
        msg = _error_message(exc)
        if "credit" in msg.lower() or "billing" in msg.lower():
            return ProviderError("The Claude API account has no remaining credit.", kind="billing")
        return ProviderError("Claude couldn't process that request.", kind="bad_request")
    if isinstance(exc, anthropic.APIConnectionError):
        return ProviderError("I can't reach Claude at the moment. Check the internet connection.",
                             kind="offline", retryable=True)
    if isinstance(exc, anthropic.APIStatusError):
        status = getattr(exc, "status_code", 0)
        if status in (529, 503):
            return ProviderError("Claude is overloaded right now. Try again shortly.", kind="overloaded",
                                 retryable=True)
        return ProviderError("Claude returned an error.", kind="error", retryable=status >= 500)
    return ProviderError(f"Unexpected error talking to Claude: {type(exc).__name__}", kind="error")


def _error_message(exc: Exception) -> str:
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        err = body.get("error") or {}
        if isinstance(err, dict):
            return str(err.get("message", ""))
    try:
        return json.dumps(body) if body else str(exc)
    except TypeError:
        return str(exc)
