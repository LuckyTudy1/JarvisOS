"""Filesystem locations used by jarvisd.

Everything JARVIS writes lives under one data directory so that backups, updates and
"delete all my data" are simple and complete.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = Path(__file__).resolve().parent


def default_data_dir() -> Path:
    env = os.environ.get("JARVIS_DATA_DIR")
    if env:
        return Path(env).expanduser().resolve()
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return (base / "jarvis").resolve()


@dataclass(frozen=True)
class Paths:
    data: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "data", Path(self.data).expanduser())

    @property
    def config_file(self) -> Path:
        return self.data / "config.yaml"

    @property
    def database(self) -> Path:
        return self.data / "jarvis.db"

    @property
    def secret_key(self) -> Path:
        return self.data / "secret.key"

    @property
    def secrets(self) -> Path:
        return self.data / "secrets.enc"

    @property
    def models(self) -> Path:
        return self.data / "models"

    @property
    def music(self) -> Path:
        return self.data / "music"

    @property
    def backups(self) -> Path:
        return self.data / "backups"

    @property
    def logs(self) -> Path:
        return self.data / "logs"

    @property
    def plugins(self) -> Path:
        return self.data / "plugins"

    @property
    def releases(self) -> Path:
        return self.data / "releases"

    @property
    def cache(self) -> Path:
        return self.data / "cache"

    @property
    def training_audio(self) -> Path:
        return self.data / "training-audio"

    def ensure(self) -> "Paths":
        for p in (self.data, self.models, self.music, self.backups, self.logs, self.plugins,
                  self.releases, self.cache):
            p.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.data, 0o700)
        except OSError:  # pragma: no cover - e.g. on some network filesystems
            pass
        return self


def bundled_config_dir() -> Path:
    """Directory holding shipped defaults (config/models.yaml etc.)."""
    candidates = [REPO_ROOT / "config", PACKAGE_ROOT / "data" / "config"]
    for c in candidates:
        if (c / "models.yaml").exists():
            return c
    return candidates[0]


def bundled_plugins_dir() -> Path:
    return REPO_ROOT / "plugins"


def static_dir() -> Path:
    return PACKAGE_ROOT / "static"
