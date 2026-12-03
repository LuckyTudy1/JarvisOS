"""PCM helpers. Internal formats:

* microphone audio: 16 kHz, mono, signed 16-bit little-endian (what the Echo Dot's EchoMuse
  daemon sends and what wake-word/ASR engines expect)
* speaker audio: 48 kHz, mono, signed 16-bit little-endian (EchoMuse speaker channel)
"""

from __future__ import annotations

import io
import shutil
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

MIC_RATE = 16000
SPEAKER_RATE = 48000


@dataclass
class AudioClip:
    pcm: bytes          # s16le mono
    rate: int

    @property
    def seconds(self) -> float:
        return len(self.pcm) / 2 / self.rate

    def resampled(self, rate: int) -> "AudioClip":
        return AudioClip(resample(self.pcm, self.rate, rate), rate) if rate != self.rate else self

    def to_wav(self) -> bytes:
        return wav_bytes(self.pcm, self.rate)


def to_array(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, dtype="<i2")


def to_bytes(arr: np.ndarray) -> bytes:
    return np.clip(arr, -32768, 32767).astype("<i2").tobytes()


def resample(pcm: bytes, src: int, dst: int) -> bytes:
    """Linear-interpolation resampler (adequate for speech; avoids a SciPy dependency)."""
    if src == dst or not pcm:
        return pcm
    a = to_array(pcm).astype(np.float32)
    n = max(1, int(round(len(a) * dst / src)))
    x = np.linspace(0, len(a) - 1, n)
    return to_bytes(np.interp(x, np.arange(len(a)), a))


def rms_dbfs(pcm: bytes) -> float:
    a = to_array(pcm).astype(np.float32)
    if a.size == 0:
        return -120.0
    rms = float(np.sqrt(np.mean(a * a)))
    return 20 * np.log10(max(rms, 1e-3) / 32768.0)


def apply_gain_db(pcm: bytes, db: float) -> bytes:
    if db == 0:
        return pcm
    return to_bytes(to_array(pcm).astype(np.float32) * (10 ** (db / 20)))


def wav_bytes(pcm: bytes, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm)
    return buf.getvalue()


def read_wav(data: bytes | Path) -> AudioClip:
    """Read a WAV (any rate, 8/16-bit, mono/stereo) and return mono s16le."""
    src = io.BytesIO(data) if isinstance(data, (bytes, bytearray)) else open(data, "rb")
    with src, wave.open(src) as wf:
        ch, width, rate = wf.getnchannels(), wf.getsampwidth(), wf.getframerate()
        frames = wf.readframes(wf.getnframes())
    if width == 1:
        a = (np.frombuffer(frames, dtype=np.uint8).astype(np.int16) - 128) << 8
    elif width == 2:
        a = np.frombuffer(frames, dtype="<i2")
    elif width == 4:
        a = (np.frombuffer(frames, dtype="<i4") >> 16).astype(np.int16)
    else:
        raise ValueError(f"unsupported WAV sample width {width}")
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    return AudioClip(to_bytes(a), rate)


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def decode_file(path: Path | str, rate: int = SPEAKER_RATE, max_seconds: float | None = None) -> AudioClip:
    """Decode any audio file ffmpeg understands to mono s16le."""
    if not ffmpeg_available():
        raise RuntimeError("ffmpeg is required to play this file but is not installed")
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path)]
    if max_seconds:
        cmd += ["-t", str(max_seconds)]
    cmd += ["-f", "s16le", "-ac", "1", "-ar", str(rate), "-"]
    out = subprocess.run(cmd, capture_output=True, check=True, timeout=120)
    return AudioClip(out.stdout, rate)
