"""Shared outbound HTTP helpers: one identifiable user agent, timeouts and size limits.

Uses ``httpx2`` (the HTTP client the Anthropic SDK depends on), so no extra dependency.
Proxy settings from the environment (HTTPS_PROXY etc.) are honoured.
"""

from __future__ import annotations

import json
from typing import Any

import httpx2 as httpx

from .. import __version__

USER_AGENT = f"JARVIS-OS/{__version__} (self-hosted home assistant)"  # no owner-identifying details
MAX_BYTES = 3_000_000


class HttpError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


def client(timeout: float = 10.0, **kwargs: Any) -> httpx.AsyncClient:
    headers = {"User-Agent": USER_AGENT, **kwargs.pop("headers", {})}
    return httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=True, **kwargs)


async def get_bytes(url: str, params: dict | None = None, timeout: float = 10.0, max_bytes: int = MAX_BYTES,
                    headers: dict | None = None) -> bytes:
    try:
        async with client(timeout, headers=headers or {}) as c:
            async with c.stream("GET", url, params=params) as r:
                if r.status_code == 429:
                    raise HttpError("the service is rate-limiting requests", 429)
                if r.status_code >= 400:
                    raise HttpError(f"HTTP {r.status_code}", r.status_code)
                data = bytearray()
                async for chunk in r.aiter_bytes():
                    data += chunk
                    if len(data) > max_bytes:
                        raise HttpError("response too large")
                return bytes(data)
    except httpx.TimeoutException as exc:
        raise HttpError("the request timed out") from exc
    except httpx.HTTPError as exc:
        raise HttpError(f"network error: {type(exc).__name__}") from exc


async def get_json(url: str, params: dict | None = None, timeout: float = 10.0, headers: dict | None = None) -> Any:
    raw = await get_bytes(url, params, timeout, headers=headers)
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise HttpError("invalid JSON from service") from exc


async def request_json(method: str, url: str, *, json_body: Any = None, data: dict | None = None,
                       params: dict | None = None, headers: dict | None = None, timeout: float = 10.0,
                       verify: bool = True) -> Any:
    """Any-method request returning parsed JSON (``None`` for an empty body)."""
    try:
        async with client(timeout, headers=headers or {}, verify=verify) as c:
            r = await c.request(method, url, json=json_body, data=data, params=params)
    except httpx.TimeoutException as exc:
        raise HttpError("the request timed out") from exc
    except httpx.HTTPError as exc:
        raise HttpError(f"network error: {type(exc).__name__}") from exc
    if r.status_code == 429:
        raise HttpError("the service is rate-limiting requests", 429)
    if r.status_code >= 400:
        detail = ""
        try:
            body = r.json()
            detail = str(body.get("error", {}).get("message") if isinstance(body.get("error"), dict)
                         else body.get("error_description") or body.get("message") or body.get("error") or "")[:200]
        except (ValueError, AttributeError):
            pass
        raise HttpError(f"HTTP {r.status_code}{': ' + detail if detail else ''}", r.status_code)
    if not r.content:
        return None
    try:
        return r.json()
    except ValueError as exc:
        raise HttpError("invalid JSON from service") from exc
