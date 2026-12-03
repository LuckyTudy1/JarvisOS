"""Audio back-ends for the device agent.

* ``SoundDeviceAudio`` - the computer's microphone and speakers (``pip install
  jarvis-os[device-audio]``, PortAudio).
* ``NullAudio`` - no hardware: microphone input comes from a WAV file (or silence) and
  playback is recorded. Used by the test-suite and for headless checks.

Speech (voice plane) and music are mixed; while speech plays, or while the host asks for
ducking, music is attenuated.
"""

from __future__ import annotations

import threading
import time
import wave
from collections import deque
from pathlib import Path
from collections.abc import Callable

MIC_RATE = 16000
MIC_FRAME_SAMPLES = 1280  # 80 ms
SPEAKER_RATE = 48000


class Playback:
    """Two s16le mono queues (speech, music) mixed on demand. Thread-safe."""

    def __init__(self, duck_gain: float = 0.15):
        self._speech: deque[bytes] = deque()
        self._music: deque[bytes] = deque()
        self._lock = threading.Lock()
        self.volume = 0.5
        self.duck_gain = duck_gain
        self.ducked = False
        self.speech_bytes = 0
        self.music_bytes = 0
        self.speech_streams = 0

    def push(self, channel: str, pcm: bytes) -> None:
        with self._lock:
            (self._speech if channel == "speech" else self._music).append(pcm)
            if channel == "speech":
                self.speech_bytes += len(pcm)
            else:
                self.music_bytes += len(pcm)

    def flush(self, channel: str) -> None:
        with self._lock:
            (self._speech if channel == "speech" else self._music).clear()

    def speaking(self) -> bool:
        with self._lock:
            return bool(self._speech)

    @staticmethod
    def _take(q: deque[bytes], n: int) -> bytes:
        out = bytearray()
        while q and len(out) < n:
            head = q[0]
            need = n - len(out)
            if len(head) <= need:
                out += q.popleft()
            else:
                out += head[:need]
                q[0] = head[need:]
        return bytes(out)

    def read(self, n_bytes: int) -> bytes:
        """Mixed output for the next ``n_bytes`` (zero-padded)."""
        import numpy as np

        with self._lock:
            speech = self._take(self._speech, n_bytes)
            music = self._take(self._music, n_bytes)
        mix = np.zeros(n_bytes // 2, dtype=np.float32)
        if music:
            m = np.frombuffer(music, dtype=np.int16).astype(np.float32)
            gain = np.full(len(m), self.duck_gain if self.ducked else 1.0, dtype=np.float32)
            gain[:len(speech) // 2] = self.duck_gain  # duck only underneath speech
            mix[:len(m)] += m * gain
        if speech:
            s = np.frombuffer(speech, dtype=np.int16).astype(np.float32)
            mix[:len(s)] += s
        mix *= self.volume * 2  # volume 50 % = unity gain
        return np.clip(mix, -32768, 32767).astype(np.int16).tobytes()


class NullAudio:
    """No audio hardware. Microphone frames come from a WAV file, playback is recorded."""

    def __init__(self, mic_wav: Path | None = None, realtime: bool = True):
        self.playback = Playback()
        self._mic_pcm = b""
        if mic_wav:
            with wave.open(str(mic_wav), "rb") as w:
                if w.getframerate() != MIC_RATE or w.getnchannels() != 1 or w.getsampwidth() != 2:
                    raise ValueError("mic WAV must be 16 kHz mono 16-bit")
                self._mic_pcm = w.readframes(w.getnframes())
        self.realtime = realtime
        self._on_mic: Callable[[bytes], None] | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def start(self, on_mic: Callable[[bytes], None]) -> None:
        self._on_mic = on_mic
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        step = MIC_FRAME_SAMPLES * 2
        pos = 0
        silence = bytes(step)
        while not self._stop.is_set():
            if pos < len(self._mic_pcm):
                chunk = self._mic_pcm[pos:pos + step].ljust(step, b"\0")
                pos += step
            else:
                chunk = silence
            if self._on_mic:
                self._on_mic(chunk)
            # drain playback at real-time speed so "speaking" ends
            self.playback.read(int(SPEAKER_RATE * 0.08) * 2)
            if self.realtime:
                time.sleep(0.08)

    def stop(self) -> None:
        self._stop.set()


class SoundDeviceAudio:  # pragma: no cover - needs real audio hardware
    def __init__(self, input_device: str | int | None = None, output_device: str | int | None = None,
                 mic: bool = True, speaker: bool = True):
        try:
            import sounddevice  # noqa: F401
        except ImportError as exc:
            raise SystemExit("Audio needs the sounddevice package: pip install 'jarvis-os[device-audio]'") from exc
        self.playback = Playback()
        self.input_device, self.output_device = input_device, output_device
        self.mic, self.speaker = mic, speaker
        self._streams: list = []

    def start(self, on_mic: Callable[[bytes], None]) -> None:
        import sounddevice as sd

        if self.mic:
            def mic_cb(indata, frames, _t, status):
                on_mic(bytes(indata))

            s = sd.RawInputStream(samplerate=MIC_RATE, channels=1, dtype="int16", blocksize=MIC_FRAME_SAMPLES,
                                  device=self.input_device, callback=mic_cb)
            s.start()
            self._streams.append(s)
        if self.speaker:
            def out_cb(outdata, frames, _t, status):
                outdata[:] = self.playback.read(frames * 2)

            o = sd.RawOutputStream(samplerate=SPEAKER_RATE, channels=1, dtype="int16", blocksize=2400,
                                   device=self.output_device, callback=out_cb)
            o.start()
            self._streams.append(o)

    def stop(self) -> None:
        for s in self._streams:
            s.stop()
            s.close()
        self._streams.clear()
