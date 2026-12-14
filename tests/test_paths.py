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


def test_starts_without_the_optional_speech_engines(tmp_path):
    """`install.sh --no-voice` (speech on a Wyoming server) and the Docker image built without
    VOICE install no local speech engines. JARVIS must still start, and everything it imports
    must come from its base dependencies. Found when numpy, which the audio code needs, was only
    in the optional extras, so jarvisd failed to start on such installs."""
    import json
    import re
    import subprocess
    import sys
    import tomllib
    from importlib import metadata

    # Modules Python itself loaded before JARVIS (on Python 3.11 a venv's setuptools loads
    # _distutils_hack at start-up) aren't JARVIS's imports.
    code = f"""
import json, sys
already = {{m.split(".")[0] for m in sys.modules}}
for name in ("faster_whisper", "piper", "openwakeword", "onnxruntime", "vosk", "sounddevice", "ctranslate2"):
    sys.modules[name] = None  # importing any of these now fails, as if not installed
from pathlib import Path
import jarvis.main
from jarvis.runtime import JarvisRuntime
rt = JarvisRuntime(Path({str(tmp_path)!r}), environ={{"JARVIS__SERVER__MDNS": "false"}}, configure_logs=False,
                   enable_network_services=False)
rt.voice.build()
print(json.dumps(sorted({{m.split(".")[0] for m, mod in sys.modules.items() if mod is not None}} - already)))
"""
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    loaded = json.loads(r.stdout.strip().splitlines()[-1])

    def norm(name: str) -> str:
        return re.sub(r"[-_.]+", "-", name).lower()

    base = tomllib.loads((paths.REPO_ROOT / "pyproject.toml").read_text())["project"]["dependencies"]
    allowed, todo = set(), [re.match(r"[A-Za-z0-9_.-]+", d).group(0) for d in base]
    while todo:  # the base dependencies and everything they need (not their extras)
        name = norm(todo.pop())
        if name in allowed:
            continue
        allowed.add(name)
        try:
            reqs = metadata.requires(name) or []
        except metadata.PackageNotFoundError:
            continue
        todo += [re.match(r"[A-Za-z0-9_.-]+", q).group(0) for q in reqs if "extra ==" not in q]
    owners = metadata.packages_distributions()
    outside = {m: owners[m] for m in loaded if m in owners
               and not any(norm(d) in allowed or norm(d) == "jarvis-os" for d in owners[m])}
    assert not outside, f"imported at start but not a base dependency: {outside}"
