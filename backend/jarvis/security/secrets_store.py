"""Encrypted credential storage.

Secrets are kept in ``secrets.enc`` (Fernet: AES-128-CBC + HMAC-SHA256) with the key in a
separate ``secret.key`` file readable only by the JARVIS user. The key can instead be given
in ``JARVIS_SECRET_KEY`` (e.g. from a systemd credential) so the encrypted file alone is
useless to someone who copies it. Rotation re-encrypts everything under a fresh key.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken, MultiFernet


class SecretStoreError(RuntimeError):
    pass


class SecretStore:
    def __init__(self, data_path: Path, key_path: Path, environ: dict[str, str] | None = None):
        self.data_path = data_path
        self.key_path = key_path
        self._env = os.environ if environ is None else environ
        self._lock = threading.RLock()
        self._keys = self._load_keys()

    # ------------------------------------------------------------------ keys
    def _load_keys(self) -> list[bytes]:
        env_key = self._env.get("JARVIS_SECRET_KEY")
        if env_key:
            return [k.strip().encode() for k in env_key.split(",") if k.strip()]
        if self.key_path.exists():
            lines = [ln.strip() for ln in self.key_path.read_text().splitlines() if ln.strip()]
            if lines:
                return [ln.encode() for ln in lines]
        key = Fernet.generate_key()
        self._write_keyfile([key])
        return [key]

    def _write_keyfile(self, keys: list[bytes]) -> None:
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.key_path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write("\n".join(k.decode() for k in keys) + "\n")
            fh.flush()
            os.fsync(fh.fileno())  # on disk before it replaces the old one: a power cut can't leave it empty
        os.replace(tmp, self.key_path)
        os.chmod(self.key_path, 0o600)

    @property
    def _fernet(self) -> MultiFernet:
        return MultiFernet([Fernet(k) for k in self._keys])

    # ------------------------------------------------------------------ data
    def _read_all(self) -> dict[str, str]:
        if not self.data_path.exists():
            return {}
        blob = self.data_path.read_bytes()
        if not blob:
            return {}
        try:
            plain = self._fernet.decrypt(blob)
        except InvalidToken as exc:
            raise SecretStoreError("secret store cannot be decrypted with the configured key") from exc
        return json.loads(plain.decode("utf-8"))

    def _write_all(self, values: dict[str, str]) -> None:
        blob = self._fernet.encrypt(json.dumps(values, sort_keys=True).encode("utf-8"))
        tmp = self.data_path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(blob)
            fh.flush()
            os.fsync(fh.fileno())  # see _write_keyfile
        os.replace(tmp, self.data_path)

    def get(self, name: str, default: str | None = None) -> str | None:
        with self._lock:
            return self._read_all().get(name, default)

    def set(self, name: str, value: str) -> None:
        if not name or len(name) > 200:
            raise ValueError("invalid secret name")
        with self._lock:
            values = self._read_all()
            values[name] = value
            self._write_all(values)

    def delete(self, name: str) -> bool:
        with self._lock:
            values = self._read_all()
            existed = values.pop(name, None) is not None
            if existed:
                self._write_all(values)
            return existed

    def delete_prefix(self, prefix: str) -> int:
        with self._lock:
            values = self._read_all()
            doomed = [k for k in values if k.startswith(prefix)]
            for k in doomed:
                del values[k]
            if doomed:
                self._write_all(values)
            return len(doomed)

    def names(self) -> list[str]:
        with self._lock:
            return sorted(self._read_all())

    def has(self, name: str) -> bool:
        return self.get(name) is not None

    def rotate_key(self) -> None:
        """Generate a new key and re-encrypt every secret under it."""
        with self._lock:
            values = self._read_all()
            new_key = Fernet.generate_key()
            self._keys = [new_key]
            if not self._env.get("JARVIS_SECRET_KEY"):
                self._write_keyfile(self._keys)
            self._write_all(values)
