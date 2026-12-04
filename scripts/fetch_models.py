#!/usr/bin/env python3
"""Download the local speech models JARVIS uses, and optionally its local AI model, into <data>/models.

    python scripts/fetch_models.py                    # defaults from config: Piper voice + Whisper model
    python scripts/fetch_models.py --voice en_GB-northern_english_male-medium --whisper small.en
    python scripts/fetch_models.py --local-ai         # also the local AI model for everyday questions
    python scripts/fetch_models.py --local-ai SmolLM2 --no-speech   # another evaluated model, on its own
    python scripts/fetch_models.py --check            # report what's present, download nothing

What it fetches, and from where:
  * Piper voice (text to speech): rhasspy/piper-voices on Hugging Face, pinned to one commit.
    The default British voice is checked against a known SHA-256; other voices are reported
    with their hash so you can verify them yourself.
  * faster-whisper model (speech recognition): Systran/faster-whisper-<size> on Hugging Face.
  * Local AI model (--local-ai, ADR-0008): a GGUF file from Hugging Face, pinned to the commit
    that was evaluated (docs/reports/local-ai-evaluation.md) and checked against its SHA-256.
    Only models in LLM_MODELS below can be fetched; all are Apache-2.0.
  * openWakeWord "hey_jarvis": bundled inside openwakeword 0.4 (Python 3.12+). openwakeword 0.5+
    (Python 3.11, e.g. Raspberry Pi OS Bookworm) downloads it and its feature models from the
    openWakeWord GitHub releases with its own helper; this script puts them in <data>/models/oww
    and checks them against known SHA-256 hashes.

Nothing is installed or executed: these are data files. Each voice has its own licence;
read the MODEL_CARD next to it on Hugging Face (see docs/licensing.md).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

# Pinned to the commit the default voice was tested with (piper's own downloader follows "main").
PIPER_COMMIT = "9642c3d66c983be64ac78d7c95eaa30aee17f638"
PIPER_BASE = f"https://huggingface.co/rhasspy/piper-voices/resolve/{PIPER_COMMIT}"
# Hashes of files we have downloaded and used; a mismatch means the file isn't what we tested.
KNOWN_SHA256 = {
    "en_GB-alan-medium.onnx": "149984ff0aedb53d9d5a0051f5ce5d0532bca5237d7a8f16ec624d4d98904dd1",
    "en_GB-alan-medium.onnx.json": "7031e69a78c5341023de991664157704abc5c2e1e8068cdf0e91c7338fcfe685",
}
# openWakeWord files as published in its v0.5.1 release (hey_jarvis, melspectrogram and silero_vad
# are identical to the copies bundled in openwakeword 0.4; the embedding model was updated).
OWW_SHA256 = {
    "hey_jarvis_v0.1.onnx": {"94a13cfe60075b132f6a472e7e462e8123ee70861bc3fb58434a73712ee0d2cb"},
    "melspectrogram.onnx": {"ba2b0e0f8b7b875369a2c89cb13360ff53bac436f2895cced9f479fa65eb176f"},
    "embedding_model.onnx": {"70d164290c1d095d1d4ee149bc5e00543250a7316b59f31d056cff7bd3075c1f",
                             "ba754db3cd768a524c655ea90655ee5e6055a43b8dfd29366a11e93716ae9e51"},
    "silero_vad.onnx": {"a35ebf52fd3ce5f1469b2a36158dba761bc47b973ea3382b3186ca15b1f5af28"},
}
MAX_BYTES = 400 * 1024 * 1024

# Local AI models that have been evaluated (scripts/eval_local_ai.py). Each is pinned to a commit
# and to the SHA-256 of the exact file that was tested; anything else is refused.
LLM_DEFAULT = "Qwen3.5-2B-Q4_K_M.gguf"  # keep in step with jarvis.ai.local.DEFAULT_MODEL
LLM_MODELS = {
    "Qwen3.5-2B-Q4_K_M.gguf": {
        "repo": "unsloth/Qwen3.5-2B-GGUF", "commit": "f6d5376be1edb4d416d56da11e5397a961aca8ae",
        "sha256": "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223", "size": 1280835840,
        "base": "Qwen/Qwen3.5-2B", "licence": "Apache-2.0"},
    "smollm2-1.7b-instruct-q4_k_m.gguf": {
        "repo": "HuggingFaceTB/SmolLM2-1.7B-Instruct-GGUF", "commit": "2d4a76a30b4af41ecd395c35725ac11688d4cfe4",
        "sha256": "decd2598bc2c8ed08c19adc3c8fdd461ee19ed5708679d1c54ef54a5a30d4f33", "size": 1055609536,
        "base": "HuggingFaceTB/SmolLM2-1.7B-Instruct", "licence": "Apache-2.0"},
    "SmolLM3-Q4_K_M.gguf": {
        "repo": "ggml-org/SmolLM3-3B-GGUF", "commit": "4965cb60b150737b68a0408c36aeefb65078f894",
        "sha256": "8334b850b7bd46238c16b0c550df2138f0889bf433809008cc17a8b05761863e", "size": 1915305312,
        "base": "HuggingFaceTB/SmolLM3-3B", "licence": "Apache-2.0"},
    "Qwen3.5-0.8B-Q8_0.gguf": {
        "repo": "ggml-org/Qwen3.5-0.8B-GGUF", "commit": "1c0b5292de5ccd62235595d1557c0d70d46c3d9d",
        "sha256": "49738991d8d1441056f9048043a518bf61ff8c83bb51eed9b621358f7797da30", "size": 833590240,
        "base": "Qwen/Qwen3.5-0.8B", "licence": "Apache-2.0"},
}


def default_data_dir() -> Path:
    env = os.environ.get("JARVIS_DATA_DIR")
    if env:
        return Path(env).expanduser()
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "jarvis"


def configured(data: Path) -> tuple[str, str, str]:
    """(piper voice, whisper model, wake model) from config.yaml, falling back to the defaults."""
    voice, whisper, wake = "en_GB-alan-medium", "base.en", "hey_jarvis"
    cfg = data / "config.yaml"
    if cfg.exists():
        try:
            import yaml

            v = (yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}).get("voice", {}) or {}
            voice = (v.get("tts") or {}).get("voice", voice)
            whisper = (v.get("asr") or {}).get("model", whisper)
            wake = (v.get("wake") or {}).get("model", wake)
        except Exception as exc:  # noqa: BLE001 - a broken config shouldn't stop a download
            print(f"note: couldn't read {cfg} ({exc}); using defaults")
    return voice, whisper, wake


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, target: Path, max_bytes: int = MAX_BYTES, progress: bool = False) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "jarvis-os-fetch-models"})
    with urllib.request.urlopen(req, timeout=60) as r, tempfile.NamedTemporaryFile(
        dir=target.parent, delete=False, prefix=".part-"
    ) as tmp:
        size, shown = 0, 0
        try:
            while chunk := r.read(1 << 20):
                size += len(chunk)
                if size > max_bytes:
                    raise RuntimeError(f"{url} is larger than {max_bytes // 2**20} MB; refusing")
                tmp.write(chunk)
                if progress and size - shown >= 100 * 2**20:
                    shown = size
                    print(f"           {size // 2**20} MB", flush=True)
        except BaseException:
            Path(tmp.name).unlink(missing_ok=True)
            raise
    os.replace(tmp.name, target)


def piper_url(voice: str, suffix: str) -> str:
    # en_GB-alan-medium -> en/en_GB/alan/medium/en_GB-alan-medium.onnx
    try:
        locale, name, quality = voice.split("-", 2)
    except ValueError:
        raise SystemExit(f"'{voice}' doesn't look like a Piper voice name (e.g. en_GB-alan-medium)") from None
    return f"{PIPER_BASE}/{locale.split('_')[0]}/{locale}/{name}/{quality}/{voice}{suffix}"


def fetch_piper(models: Path, voice: str, check: bool) -> bool:
    ok = True
    for suffix in (".onnx.json", ".onnx"):
        name = f"{voice}{suffix}"
        target = models / "piper" / name
        if not target.exists():
            if check:
                print(f"  missing  piper/{name}")
                ok = False
                continue
            print(f"  fetching piper/{name}")
            download(piper_url(voice, suffix), target)
        digest = sha256(target)
        known = KNOWN_SHA256.get(name)
        if known and digest != known:
            target.unlink()
            print(f"  BAD      piper/{name}: SHA-256 {digest} doesn't match the known file; deleted")
            ok = False
        elif known:
            print(f"  ok       piper/{name} (verified)")
        else:
            print(f"  ok       piper/{name} (sha256 {digest}; not a voice JARVIS has a known hash for)")
    if ok and not check:
        json.loads((models / "piper" / f"{voice}.onnx.json").read_text(encoding="utf-8"))  # sanity check
    return ok


def fetch_whisper(models: Path, size: str, check: bool) -> bool:
    try:
        from faster_whisper.utils import download_model
    except ImportError:
        print("  skipped  whisper: faster-whisper isn't installed (pip install 'jarvis-os[voice-local]')")
        return not check
    try:
        path = download_model(size, cache_dir=str(models / "whisper"), local_files_only=check)
        print(f"  ok       whisper/{size} ({path})")
        return True
    except Exception as exc:  # noqa: BLE001 - report and carry on
        print(f"  {'missing ' if check else 'FAILED  '} whisper/{size}: {exc}")
        return False


def fetch_wake(models: Path, name: str, check: bool) -> bool:
    oww = models / "oww"
    custom = oww / f"{name}.onnx"
    if custom.exists():
        print(f"  ok       oww/{name}.onnx (custom model)")
        return True
    try:
        import openwakeword
        import openwakeword.utils
    except ImportError:
        print("  skipped  wake word: openwakeword isn't installed")
        return not check
    if not hasattr(openwakeword, "MODELS"):  # 0.4: the models are inside the package
        path = (getattr(openwakeword, "models", {}).get(name) or {}).get("model_path")
        if path and Path(path).exists():
            print(f"  ok       wake word '{name}' (bundled: {path})")
            return True
        print(f"  missing  wake word '{name}': not bundled with this openwakeword; put a model at {custom}")
        return False
    # 0.5+: download into <data>/models/oww (the package directory isn't writable by the service).
    needed = ["melspectrogram.onnx", "embedding_model.onnx", "silero_vad.onnx"]
    have = sorted(oww.glob(f"{name}_v*.onnx"))
    if (not have or not all((oww / f).exists() for f in needed)) and not check:
        print(f"  fetching oww/{name} and openWakeWord's feature models")
        oww.mkdir(parents=True, exist_ok=True)
        openwakeword.utils.download_models(model_names=[name], target_directory=str(oww))
        for extra in oww.glob("*.tflite"):  # JARVIS runs the ONNX versions only
            extra.unlink()
        have = sorted(oww.glob(f"{name}_v*.onnx"))
    ok = bool(have)
    if not have:
        print(f"  missing  oww/{name}_v*.onnx")
    for f in ([have[-1].name] if have else []) + needed:
        target = oww / f
        if not target.exists():
            print(f"  missing  oww/{f}")
            ok = False
            continue
        digest, known = sha256(target), OWW_SHA256.get(f)
        if known and digest not in known:
            target.unlink()
            print(f"  BAD      oww/{f}: SHA-256 {digest} doesn't match the known file; deleted")
            ok = False
        else:
            print(f"  ok       oww/{f}" + (" (verified)" if known else f" (sha256 {digest})"))
    return ok


def llm_choice(name: str) -> str:
    """A file name from LLM_MODELS, matched case-insensitively by any unambiguous part ("smollm2")."""
    if name in ("", "default"):
        return LLM_DEFAULT
    hits = [m for m in LLM_MODELS if name.lower() in m.lower()]
    if len(hits) != 1:
        raise SystemExit(f"'{name}' isn't one local AI model JARVIS can fetch. Choose from: {', '.join(LLM_MODELS)}")
    return hits[0]


def fetch_llm(models: Path, name: str, check: bool) -> bool:
    info = LLM_MODELS[name]
    target = models / "llm" / name
    if not target.exists():
        if check:
            print(f"  missing  llm/{name}")
            return False
        target.parent.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(target.parent).free
        if free < info["size"] * 1.1:
            print(f"  FAILED   llm/{name}: needs {info['size'] // 2**20} MB, only {free // 2**20} MB free")
            return False
        print(f"  fetching llm/{name} ({info['size'] // 2**20} MB, {info['licence']}, from {info['repo']})")
        url = f"https://huggingface.co/{info['repo']}/resolve/{info['commit']}/{name}"
        download(url, target, max_bytes=info["size"] + 2**20, progress=True)
    digest = sha256(target)
    if digest != info["sha256"]:
        target.unlink()
        print(f"  BAD      llm/{name}: SHA-256 {digest} doesn't match the evaluated file; deleted")
        return False
    print(f"  ok       llm/{name} (verified)")
    return True


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--data-dir", type=Path, default=None)
    p.add_argument("--voice", help="Piper voice, e.g. en_GB-alan-medium")
    p.add_argument("--whisper", help="faster-whisper size, e.g. tiny.en, base.en, small.en")
    p.add_argument("--local-ai", nargs="?", const="default", metavar="MODEL",
                   help=f"also fetch a local AI model (default {LLM_DEFAULT}; or one of: {', '.join(LLM_MODELS)})")
    p.add_argument("--no-speech", action="store_true", help="skip the speech models")
    p.add_argument("--check", action="store_true", help="only report what's present")
    args = p.parse_args(argv)
    data = (args.data_dir or default_data_dir()).expanduser()
    voice, whisper, wake = configured(data)
    voice, whisper = args.voice or voice, args.whisper or whisper
    models = data / "models"
    print(f"models directory: {models}")
    results = []
    if not args.no_speech:
        results += [fetch_piper(models, voice, args.check), fetch_whisper(models, whisper, args.check),
                    fetch_wake(models, wake, args.check)]
    if args.local_ai:
        results.append(fetch_llm(models, llm_choice(args.local_ai), args.check))
    if all(results):
        print("all models present" if args.check else "done")
        return 0
    print("some models are missing" if args.check else "some downloads failed")
    return 1


if __name__ == "__main__":
    sys.exit(main())
