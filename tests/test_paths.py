"""Where JARVIS finds its shipped config and plugins (source checkout, pip install, override)."""

from __future__ import annotations

from pathlib import Path

from jarvis import paths


def test_source_checkout_is_found(monkeypatch):
    monkeypatch.delenv("JARVIS_SHARE_DIR", raising=False)
    assert paths.bundled_config_dir() == paths.REPO_ROOT / "config"
    assert paths.bundled_plugins_dir() == paths.REPO_ROOT / "plugins"


def test_share_dir_override_wins(tmp_path: Path, monkeypatch):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "models.yaml").write_text("models: []\n")
    (tmp_path / "plugins").mkdir()
    monkeypatch.setenv("JARVIS_SHARE_DIR", str(tmp_path))
    assert paths.share_dirs()[0] == tmp_path
    assert paths.bundled_config_dir() == tmp_path / "config"
    assert paths.bundled_plugins_dir() == tmp_path / "plugins"


def test_incomplete_override_falls_back(tmp_path: Path, monkeypatch):
    # An override without models.yaml must not hide the real defaults.
    monkeypatch.setenv("JARVIS_SHARE_DIR", str(tmp_path))
    assert paths.bundled_config_dir() == paths.REPO_ROOT / "config"
    assert paths.bundled_plugins_dir() == paths.REPO_ROOT / "plugins"


def test_pip_install_layout(tmp_path: Path, monkeypatch):
    # A wheel installs config/ and plugins/ under <prefix>/share/jarvis.
    share = tmp_path / "share" / "jarvis"
    (share / "config").mkdir(parents=True)
    (share / "config" / "models.yaml").write_text("models: []\n")
    (share / "plugins").mkdir()
    monkeypatch.delenv("JARVIS_SHARE_DIR", raising=False)
    monkeypatch.setattr(paths, "REPO_ROOT", tmp_path / "not-a-checkout")
    monkeypatch.setattr(paths.sys, "prefix", str(tmp_path))
    assert paths.bundled_config_dir() == share / "config"
    assert paths.bundled_plugins_dir() == share / "plugins"
