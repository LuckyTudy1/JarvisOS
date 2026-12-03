"""openWakeWord 0.4 and 0.5+ load their models differently; these helpers work with both.

* 0.4 ships its models inside the package, lists them in ``openwakeword.models`` and takes
  ``Model(wakeword_model_paths=[...])`` (ONNX only).
* 0.5+ downloads its models (``openwakeword.utils.download_models``), lists them in
  ``openwakeword.MODELS``, takes ``Model(wakeword_models=[...], inference_framework=...)`` and
  defaults to tflite.

pip picks 0.6 on Python 3.11 and 0.4 on 3.12+ (0.6 needs tflite-runtime, which has no newer
wheels), so a Raspberry Pi OS install and a Docker image get different versions.
``scripts/fetch_models.py`` downloads 0.5+'s files into ``<data>/models/oww``, because the
package directory belongs to root and the service can't write there. JARVIS always runs ONNX.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any


def oww_version() -> tuple[int, int]:
    try:
        major, minor = (version("openwakeword").split(".") + ["0"])[:2]
        return int(major), int("".join(c for c in minor if c.isdigit()) or 0)
    except (PackageNotFoundError, ValueError):
        return (0, 0)


def wake_model_path(name: str, model_dir: Path | None = None, custom: Path | None = None) -> Path | None:
    """The ONNX file for wake word ``name``: a custom model, a downloaded one, or a bundled one."""
    if custom is not None and custom.exists():
        return custom
    if model_dir is not None:
        found = sorted(model_dir.glob(f"{name}_v*.onnx"))
        if found:
            return found[-1]
    import openwakeword

    table = getattr(openwakeword, "MODELS", None) or getattr(openwakeword, "models", None) or {}
    bundled = (table.get(name) or {}).get("model_path")
    if bundled:
        onnx = Path(bundled).with_suffix(".onnx")  # 0.5+ lists the .tflite file
        if onnx.exists():
            return onnx
    return None


def feature_model_args(model_dir: Path | None) -> dict[str, str]:
    """0.5+ needs the melspectrogram and embedding models; 0.4 bundles them."""
    if oww_version() < (0, 5) or model_dir is None:
        return {}
    mel, emb = model_dir / "melspectrogram.onnx", model_dir / "embedding_model.onnx"
    if mel.exists() and emb.exists():
        return {"melspec_model_path": str(mel), "embedding_model_path": str(emb)}
    return {}


def load_model(path: Path, model_dir: Path | None = None) -> Any:
    from openwakeword.model import Model

    if oww_version() >= (0, 5):
        return Model(wakeword_models=[str(path)], inference_framework="onnx", **feature_model_args(model_dir))
    return Model(wakeword_model_paths=[str(path)])


def vad_model_path(model_dir: Path | None) -> Path | None:
    """silero_vad.onnx downloaded next to the wake models, if there is one."""
    p = model_dir / "silero_vad.onnx" if model_dir is not None else None
    return p if p is not None and p.exists() else None
