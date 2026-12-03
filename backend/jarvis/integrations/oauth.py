"""OAuth 2.0 authorisation-code flow with PKCE for official account connections.

Used for Google (Calendar, Gmail IMAP/SMTP), Microsoft (Outlook calendar and mail) and
Spotify. The owner registers their own free app with each provider and enters its client id
(and, for Google/Microsoft "web" clients, the client secret) in the Control Centre. JARVIS
never sees account passwords and never automates a provider's sign-in pages.

Tokens are kept in the encrypted secret store. Disconnecting deletes them locally; it does
not prove the provider has deleted anything, so the Control Centre links to each provider's
own "third-party access" page to revoke access there too.

Loopback redirects (``http://127.0.0.1:<port>/api/v1/oauth/callback``) only reach JARVIS
when the browser runs on the JARVIS host. From another computer the final page fails to
load; paste its address into the Control Centre and the flow completes the same way.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from .http import HttpError, request_json


@dataclass(frozen=True)
class OAuthProvider:
    name: str
    label: str
    auth_url: str
    token_url: str
    scopes: tuple[str, ...]
    revoke_page: str
    extra_auth_params: dict[str, str] = field(default_factory=dict)


PROVIDERS: dict[str, OAuthProvider] = {
    "google": OAuthProvider(
        "google", "Google", "https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token",
        ("https://www.googleapis.com/auth/calendar.readonly", "https://mail.google.com/", "openid", "email"),
        "https://myaccount.google.com/permissions", {"access_type": "offline", "prompt": "consent"}),
    "microsoft": OAuthProvider(
        "microsoft", "Microsoft", "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
        "https://login.microsoftonline.com/common/oauth2/v2.0/token",
        ("offline_access", "openid", "email", "https://graph.microsoft.com/Calendars.Read",
         "https://outlook.office.com/IMAP.AccessAsUser.All", "https://outlook.office.com/SMTP.Send"),
        "https://account.live.com/consent/Manage"),
    "spotify": OAuthProvider(
        "spotify", "Spotify", "https://accounts.spotify.com/authorize", "https://accounts.spotify.com/api/token",
        ("user-read-playback-state", "user-modify-playback-state", "user-read-currently-playing",
         "playlist-read-private"),
        "https://www.spotify.com/account/apps/"),
}


class OAuthError(Exception):
    pass


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


class OAuthManager:
    PENDING_TTL = 600

    def __init__(self, rt):
        self.rt = rt
        self._pending: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------------ client registration
    def client_id(self, provider: str) -> str | None:
        return self.rt.secrets.get(f"oauth.{provider}.client_id") or None

    def set_client(self, provider: str, client_id: str, client_secret: str | None = None) -> None:
        self._provider(provider)
        self.rt.secrets.set(f"oauth.{provider}.client_id", client_id.strip())
        if client_secret:
            self.rt.secrets.set(f"oauth.{provider}.client_secret", client_secret.strip())
        else:
            self.rt.secrets.delete(f"oauth.{provider}.client_secret")

    def _provider(self, name: str) -> OAuthProvider:
        if name not in PROVIDERS:
            raise OAuthError(f"unknown provider {name}")
        return PROVIDERS[name]

    def redirect_uri(self) -> str:
        port = getattr(self.rt, "listen_port", None) or self.rt.config.server.port
        return f"http://127.0.0.1:{port}/api/v1/oauth/callback"

    # ------------------------------------------------------------------ flow
    def start(self, provider: str, scopes: tuple[str, ...] | None = None) -> str:
        p = self._provider(provider)
        cid = self.client_id(provider)
        if not cid:
            raise OAuthError(f"Enter the client id of your own {p.label} app first.")
        now = time.time()
        self._pending = {k: v for k, v in self._pending.items() if v["expires"] > now}
        verifier, challenge = pkce_pair()
        state = secrets.token_urlsafe(24)
        self._pending[state] = {"provider": provider, "verifier": verifier, "expires": now + self.PENDING_TTL}
        params = {"client_id": cid, "response_type": "code", "redirect_uri": self.redirect_uri(),
                  "scope": " ".join(scopes or p.scopes), "state": state, "code_challenge": challenge,
                  "code_challenge_method": "S256", **p.extra_auth_params}
        return f"{p.auth_url}?{urlencode(params)}"

    async def complete(self, state: str, code: str) -> str:
        pending = self._pending.pop(state, None)
        if not pending or pending["expires"] < time.time():
            raise OAuthError("This sign-in link has expired or was already used. Start again.")
        provider = pending["provider"]
        p = PROVIDERS[provider]
        form = {"grant_type": "authorization_code", "code": code, "redirect_uri": self.redirect_uri(),
                "client_id": self.client_id(provider), "code_verifier": pending["verifier"]}
        secret = self.rt.secrets.get(f"oauth.{provider}.client_secret")
        if secret:
            form["client_secret"] = secret
        try:
            tok = await request_json("POST", p.token_url, data=form, timeout=15)
        except HttpError as exc:
            raise OAuthError(f"{p.label} refused the sign-in: {exc}") from exc
        self._store(provider, tok)
        return provider

    async def complete_from_url(self, url: str) -> str:
        q = parse_qs(urlparse(url.strip()).query)
        if "error" in q:
            raise OAuthError(f"The provider reported: {q['error'][0]}")
        if "code" not in q or "state" not in q:
            raise OAuthError("That address doesn't contain a sign-in code.")
        return await self.complete(q["state"][0], q["code"][0])

    def _store(self, provider: str, tok: dict[str, Any], previous: dict[str, Any] | None = None) -> None:
        if not tok or "access_token" not in tok:
            raise OAuthError("The provider returned no access token.")
        record = {"access_token": tok["access_token"],
                  "refresh_token": tok.get("refresh_token") or (previous or {}).get("refresh_token"),
                  "expires_at": time.time() + int(tok.get("expires_in", 3600)) - 60,
                  "scope": tok.get("scope") or (previous or {}).get("scope", ""), "linked_at":
                      (previous or {}).get("linked_at", time.time())}
        self.rt.secrets.set(f"oauth.{provider}.tokens", json.dumps(record))

    def tokens(self, provider: str) -> dict[str, Any] | None:
        raw = self.rt.secrets.get(f"oauth.{provider}.tokens")
        return json.loads(raw) if raw else None

    def connected(self, provider: str) -> bool:
        return self.tokens(provider) is not None

    async def access_token(self, provider: str) -> str:
        rec = self.tokens(provider)
        if not rec:
            raise OAuthError(f"{PROVIDERS[provider].label} isn't connected.")
        if rec["expires_at"] > time.time():
            return rec["access_token"]
        if not rec.get("refresh_token"):
            raise OAuthError(f"The {PROVIDERS[provider].label} connection has expired. Reconnect it.")
        p = PROVIDERS[provider]
        form = {"grant_type": "refresh_token", "refresh_token": rec["refresh_token"],
                "client_id": self.client_id(provider)}
        secret = self.rt.secrets.get(f"oauth.{provider}.client_secret")
        if secret:
            form["client_secret"] = secret
        try:
            tok = await request_json("POST", p.token_url, data=form, timeout=15)
        except HttpError as exc:
            raise OAuthError(f"Couldn't refresh the {p.label} connection ({exc}). Reconnect it.") from exc
        self._store(provider, tok, rec)
        return tok["access_token"]

    def disconnect(self, provider: str) -> dict[str, str]:
        self.rt.secrets.delete(f"oauth.{provider}.tokens")
        p = self._provider(provider)
        return {"provider": provider, "local_tokens": "deleted",
                "note": f"JARVIS deleted its copy of the tokens. To withdraw access at {p.label} as well, "
                        f"visit {p.revoke_page}."}

    def status(self) -> list[dict[str, Any]]:
        out = []
        for name, p in PROVIDERS.items():
            rec = self.tokens(name)
            out.append({"provider": name, "label": p.label, "client_configured": bool(self.client_id(name)),
                        "connected": rec is not None, "scopes": (rec or {}).get("scope", ""),
                        "redirect_uri": self.redirect_uri(), "revoke_page": p.revoke_page})
        return out
