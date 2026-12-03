"""Users, sessions, API tokens and first-run owner setup."""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from ..db import Database, iso, parse_iso, utcnow
from .passwords import hash_secret, new_token, password_problems, token_hash, verify_secret
from .rbac import Role, permissions_for, valid_role


class AuthError(Exception):
    pass


@dataclass(frozen=True)
class Principal:
    """The authenticated caller of an API request, terminal command or tool."""

    user_id: int | None
    username: str
    role: str
    kind: str = "user"  # user | api_token | device | system | voice
    grants: frozenset[str] = frozenset()  # permissions given to this person on top of their role

    @property
    def permissions(self) -> frozenset[str]:
        return permissions_for(self.role) | self.grants

    def can(self, permission: str) -> bool:
        return permission in self.permissions

    def to_dict(self) -> dict:
        return {"user_id": self.user_id, "username": self.username, "role": self.role, "kind": self.kind,
                "permissions": sorted(self.permissions)}


SYSTEM = Principal(user_id=None, username="system", role=Role.OWNER.value, kind="system")


class AuthManager:
    def __init__(self, db: Database, session_ttl_minutes: int = 720):
        self.db = db
        self.session_ttl = timedelta(minutes=session_ttl_minutes)
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()
        self.setup_code: str | None = None
        # (username, role) -> extra permissions; the runtime sets this from the configuration
        self.grants_for: Callable[[str, str], frozenset[str]] = lambda username, role: frozenset()
        if not self.has_users():
            self.setup_code = "-".join(secrets.token_hex(2).upper() for _ in range(3))

    # ------------------------------------------------------------------ users
    def has_users(self) -> bool:
        return bool(self.db.scalar("SELECT COUNT(*) FROM users"))

    def create_user(self, username: str, password: str | None, role: str, display_name: str | None = None,
                    pin: str | None = None) -> dict:
        username = username.strip()
        if not username or len(username) > 64 or not all(c.isalnum() or c in "._-" for c in username):
            raise AuthError("username must be 1-64 letters, digits, '.', '_' or '-'")
        if not valid_role(role):
            raise AuthError(f"unknown role {role!r}")
        if password is not None:
            problems = password_problems(password)
            if problems:
                raise AuthError("password " + "; ".join(problems))
        if pin is not None and (not pin.isdigit() or not 4 <= len(pin) <= 8):
            raise AuthError("PIN must be 4-8 digits")
        if self.db.query_one("SELECT id FROM users WHERE username = ?", (username,)):
            raise AuthError("username already exists")
        uid = self.db.insert("users", {
            "username": username, "display_name": display_name or username, "role": role,
            "password_hash": hash_secret(password) if password else None,
            "pin_hash": hash_secret(pin) if pin else None, "created_at": iso(utcnow()),
        })
        return self.get_user(uid)

    def setup_owner(self, setup_code: str, username: str, password: str, pin: str | None = None) -> dict:
        if self.has_users():
            raise AuthError("setup has already been completed")
        if not self.setup_code or not secrets.compare_digest(setup_code.strip().upper(), self.setup_code):
            raise AuthError("invalid setup code")
        user = self.create_user(username, password, Role.OWNER.value, pin=pin)
        self.setup_code = None
        return user

    def get_user(self, user_id: int) -> dict:
        row = self.db.query_one(
            "SELECT id, username, display_name, role, disabled, created_at, "
            "pin_hash IS NOT NULL AS has_pin FROM users WHERE id = ?", (user_id,))
        if not row:
            raise AuthError("no such user")
        row["disabled"] = bool(row["disabled"])
        row["has_pin"] = bool(row["has_pin"])
        return row

    def list_users(self) -> list[dict]:
        rows = self.db.query("SELECT id, username, display_name, role, disabled, created_at, "
                             "pin_hash IS NOT NULL AS has_pin FROM users ORDER BY id")
        for r in rows:
            r["disabled"] = bool(r["disabled"])
            r["has_pin"] = bool(r["has_pin"])
        return rows

    def update_user(self, user_id: int, *, role: str | None = None, disabled: bool | None = None,
                    display_name: str | None = None, password: str | None = None, pin: str | None = None) -> dict:
        user = self.get_user(user_id)
        values: dict = {}
        if role is not None:
            if not valid_role(role):
                raise AuthError(f"unknown role {role!r}")
            if user["role"] == Role.OWNER.value and role != Role.OWNER.value and self._owner_count() <= 1:
                raise AuthError("cannot demote the last owner")
            values["role"] = role
        if disabled is not None:
            if disabled and user["role"] == Role.OWNER.value and self._owner_count() <= 1:
                raise AuthError("cannot disable the last owner")
            values["disabled"] = int(disabled)
        if display_name is not None:
            values["display_name"] = display_name[:100]
        if password is not None:
            problems = password_problems(password)
            if problems:
                raise AuthError("password " + "; ".join(problems))
            values["password_hash"] = hash_secret(password)
        if pin is not None:
            if pin == "":
                values["pin_hash"] = None
            elif not pin.isdigit() or not 4 <= len(pin) <= 8:
                raise AuthError("PIN must be 4-8 digits")
            else:
                values["pin_hash"] = hash_secret(pin)
        if values:
            self.db.update("users", "id", user_id, values)
        if disabled or password is not None:
            self.db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        return self.get_user(user_id)

    def delete_user(self, user_id: int) -> None:
        user = self.get_user(user_id)
        if user["role"] == Role.OWNER.value and self._owner_count() <= 1:
            raise AuthError("cannot delete the last owner")
        self.db.execute("DELETE FROM users WHERE id = ?", (user_id,))

    def _owner_count(self) -> int:
        return int(self.db.scalar("SELECT COUNT(*) FROM users WHERE role = 'owner' AND disabled = 0") or 0)

    # ------------------------------------------------------------------ login
    def _throttled(self, key: str, limit_per_minute: int) -> bool:
        now = time.monotonic()
        with self._lock:
            attempts = [t for t in self._failures.get(key, []) if now - t < 60]
            self._failures[key] = attempts
            return len(attempts) >= limit_per_minute

    def _record_failure(self, key: str) -> None:
        with self._lock:
            self._failures.setdefault(key, []).append(time.monotonic())

    def login(self, username: str, password: str, ip: str | None = None, user_agent: str | None = None,
              limit_per_minute: int = 5) -> tuple[str, dict]:
        key = f"{(username or '').lower()}|{ip}"
        if self._throttled(key, limit_per_minute):
            raise AuthError("too many attempts; wait a minute and try again")
        row = self.db.query_one("SELECT * FROM users WHERE username = ?", (username,))
        if not row or row["disabled"] or not verify_secret(password, row["password_hash"]):
            self._record_failure(key)
            raise AuthError("invalid username or password")
        token = new_token()
        now = utcnow()
        self.db.insert("sessions", {
            "token_hash": token_hash(token), "user_id": row["id"], "created_at": iso(now),
            "expires_at": iso(now + self.session_ttl), "last_seen": iso(now), "ip": ip,
            "user_agent": (user_agent or "")[:200],
        })
        return token, self.get_user(row["id"])

    def verify_password(self, user_id: int, password: str) -> bool:
        row = self.db.query_one("SELECT password_hash FROM users WHERE id = ?", (user_id,))
        return bool(row) and verify_secret(password, row["password_hash"])

    def verify_pin(self, user_id: int, pin: str) -> bool:
        key = f"pin|{user_id}"
        if self._throttled(key, 5):
            return False
        row = self.db.query_one("SELECT pin_hash FROM users WHERE id = ?", (user_id,))
        ok = bool(row) and verify_secret(pin, row["pin_hash"])
        if not ok:
            self._record_failure(key)
        return ok

    def logout(self, token: str) -> None:
        self.db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))

    def authenticate(self, token: str | None) -> Principal | None:
        if not token:
            return None
        h = token_hash(token)
        now = utcnow()
        row = self.db.query_one(
            "SELECT s.expires_at, u.id, u.username, u.role, u.disabled FROM sessions s "
            "JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?", (h,))
        if row:
            if row["disabled"] or parse_iso(row["expires_at"]) < now:
                self.db.execute("DELETE FROM sessions WHERE token_hash = ?", (h,))
                return None
            self.db.execute("UPDATE sessions SET last_seen = ? WHERE token_hash = ?", (iso(now), h))
            return Principal(row["id"], row["username"], row["role"], "user",
                             self.grants_for(row["username"], row["role"]))
        row = self.db.query_one(
            "SELECT t.id AS token_id, t.expires_at, u.id, u.username, u.role, u.disabled FROM api_tokens t "
            "JOIN users u ON u.id = t.user_id WHERE t.token_hash = ?", (h,))
        if row:
            if row["disabled"] or (row["expires_at"] and parse_iso(row["expires_at"]) < now):
                return None
            self.db.execute("UPDATE api_tokens SET last_used = ? WHERE id = ?", (iso(now), row["token_id"]))
            return Principal(row["id"], row["username"], row["role"], "api_token",
                             self.grants_for(row["username"], row["role"]))
        return None

    def purge_expired_sessions(self) -> int:
        cur = self.db.execute("DELETE FROM sessions WHERE expires_at < ?", (iso(utcnow()),))
        return cur.rowcount

    # ------------------------------------------------------------------ API tokens
    def create_api_token(self, user_id: int, name: str, days: int | None = 365) -> str:
        token = "jv_" + new_token()
        now = utcnow()
        self.db.insert("api_tokens", {
            "user_id": user_id, "name": name[:100], "token_hash": token_hash(token), "created_at": iso(now),
            "expires_at": iso(now + timedelta(days=days)) if days else None,
        })
        return token

    def list_api_tokens(self, user_id: int) -> list[dict]:
        return self.db.query("SELECT id, name, created_at, last_used, expires_at FROM api_tokens "
                             "WHERE user_id = ? ORDER BY id", (user_id,))

    def revoke_api_token(self, user_id: int, token_id: int) -> bool:
        return self.db.execute("DELETE FROM api_tokens WHERE id = ? AND user_id = ?",
                               (token_id, user_id)).rowcount > 0
