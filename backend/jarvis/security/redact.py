"""Redaction of secrets from logs, audit records and terminal output."""

from __future__ import annotations

import re
from typing import Any

SENSITIVE_KEY = re.compile(
    r"(pass(word)?|secret|token|api[_-]?key|authori[sz]ation|cookie|psk|pin|credential|private[_-]?key)",
    re.IGNORECASE,
)
_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),            # Anthropic keys
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-~+/]{8,}=*"),  # bearer tokens
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),  # JWTs
    re.compile(r"(?i)(password|passwd|token|secret|api_key)=([^\s&]+)"),
]
MASK = "***"


def redact_text(text: str) -> str:
    if not text:
        return text
    out = text
    for pat in _PATTERNS:
        if pat.groups >= 2:
            out = pat.sub(lambda m: f"{m.group(1)}={MASK}", out)
        else:
            out = pat.sub(MASK, out)
    return out


def redact(value: Any, _depth: int = 0) -> Any:
    if _depth > 20:
        return MASK
    if isinstance(value, dict):
        return {k: (MASK if isinstance(k, str) and SENSITIVE_KEY.search(k) and v not in (None, "", False)
                    else redact(v, _depth + 1)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v, _depth + 1) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    return value
