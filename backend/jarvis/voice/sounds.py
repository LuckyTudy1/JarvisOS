"""Generated sound cues (no third-party audio assets, so no licensing questions).

Each cue is synthesised once from simple sine partials with smooth envelopes and cached.
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np

from .audio import SPEAKER_RATE, AudioClip, to_bytes

# name -> list of (start_s, duration_s, [frequencies], level)
CUES: dict[str, list[tuple[float, float, list[float], float]]] = {
    "chime": [(0.0, 0.12, [880.0, 1760.0], 0.35), (0.10, 0.18, [1318.5, 2637.0], 0.30)],
    "soft": [(0.0, 0.16, [987.8], 0.25)],
    "ding": [(0.0, 0.5, [1567.98, 3135.96], 0.30)],
    "startup": [(0.0, 0.18, [523.25], 0.25), (0.16, 0.18, [659.25], 0.25), (0.32, 0.35, [783.99, 1567.98], 0.25)],
    "error": [(0.0, 0.16, [440.0], 0.30), (0.18, 0.28, [349.23], 0.30)],
    "success": [(0.0, 0.10, [1046.5], 0.25), (0.09, 0.16, [1568.0], 0.25)],
    "listening_end": [(0.0, 0.10, [1318.5], 0.20), (0.08, 0.12, [880.0], 0.18)],
    "notification": [(0.0, 0.14, [1174.66], 0.30), (0.16, 0.14, [1174.66], 0.30), (0.32, 0.30, [1567.98], 0.30)],
    "alarm": [(i * 0.25, 0.18, [1046.5, 2093.0], 0.40) for i in range(4)],
    "training": [(0.0, 0.14, [698.46], 0.25), (0.12, 0.2, [932.33], 0.25)],
}
STYLE_ALIASES = {"activation": "chime", "confirmation": "soft"}


def _render(spec: list[tuple[float, float, list[float], float]], rate: int) -> np.ndarray:
    total = max(s + d for s, d, _, _ in spec) + 0.05
    out = np.zeros(int(total * rate), dtype=np.float32)
    for start, dur, freqs, level in spec:
        n = int(dur * rate)
        t = np.arange(n) / rate
        tone = sum(np.sin(2 * np.pi * f * t) / (i + 1) for i, f in enumerate(freqs))
        attack = np.minimum(1.0, t / 0.008)
        decay = np.exp(-4.0 * t / dur)
        seg = tone * attack * decay * level
        i0 = int(start * rate)
        out[i0:i0 + n] += seg[: len(out) - i0]
    return out


@lru_cache(maxsize=64)
def cue(name: str, rate: int = SPEAKER_RATE, volume: float = 1.0) -> AudioClip:
    spec = CUES.get(STYLE_ALIASES.get(name, name)) or CUES["chime"]
    arr = _render(spec, rate) * 32767 * max(0.0, min(1.0, volume))
    return AudioClip(to_bytes(arr), rate)


def available() -> list[str]:
    return sorted(CUES)
