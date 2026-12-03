"""Request signing shared by JARVIS and the companion (HMAC-SHA256, replay-protected)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time

MAX_SKEW_SECONDS = 30


def canonical(ts: str, nonce: str, method: str, path: str, body: bytes) -> bytes:
    return "\n".join([ts, nonce, method.upper(), path, hashlib.sha256(body).hexdigest()]).encode()


def sign(secret: str, method: str, path: str, body: bytes = b"", ts: float | None = None,
         nonce: str | None = None) -> dict[str, str]:
    ts_s = str(int(ts if ts is not None else time.time()))
    nonce = nonce or secrets.token_hex(12)
    sig = hmac.new(secret.encode(), canonical(ts_s, nonce, method, path, body), hashlib.sha256).hexdigest()
    return {"X-Jarvis-Timestamp": ts_s, "X-Jarvis-Nonce": nonce, "X-Jarvis-Signature": sig}


class Verifier:
    """Checks signatures and rejects stale or replayed requests."""

    def __init__(self, secret: str):
        self.secret = secret
        self._seen: dict[str, float] = {}

    def verify(self, headers, method: str, path: str, body: bytes, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        ts, nonce, sig = (headers.get("X-Jarvis-Timestamp"), headers.get("X-Jarvis-Nonce"),
                          headers.get("X-Jarvis-Signature"))
        if not ts or not nonce or not sig or not ts.isdigit() or len(nonce) > 64:
            return False
        if abs(now - int(ts)) > MAX_SKEW_SECONDS:
            return False
        self._seen = {n: t for n, t in self._seen.items() if now - t < 2 * MAX_SKEW_SECONDS}
        if nonce in self._seen:
            return False
        expected = hmac.new(self.secret.encode(), canonical(ts, nonce, method, path, body), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig):
            return False
        self._seen[nonce] = now
        return True
