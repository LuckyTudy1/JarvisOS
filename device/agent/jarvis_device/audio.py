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


def device_error(what: str, device: str | int | None, exc: Exception) -> str:
    """The message shown when the microphone or speaker can't be opened."""
    which = f"the {what} {device!r}" if device is not None else f"this computer's default {what}"
    return (f"Couldn't open {which}: {exc}\n"
            "See this computer's sound devices with: jarvis-device --list-devices")


def sound_device(value: str | None) -> str | int | None:
    """--input-device / --output-device: a number from --list-devices, or part of a device's name."""
    if value is None or not value.strip():
        return None
    value = value.strip()
    return int(value) if value.isdigit() else value


def describe_devices(devices: list[dict], hostapis: list[dict], default_in: int, default_out: int) -> str:
    """The text ``jarvis-device --list-devices`` prints, from sounddevice's device list."""

    def section(title: str, channels_key: str, default: int) -> list[str]:
        lines = [title]
        found = False
        for i, d in enumerate(devices):
            if d.get(channels_key, 0) <= 0:
                continue
            found = True
            api = hostapis[d["hostapi"]]["name"] if 0 <= d.get("hostapi", -1) < len(hostapis) else ""
            mark = "*" if i == default else " "
            lines.append(f"  {mark} {i:>3}  {d['name']}" + (f"  ({api})" if api else ""))
        if not found:
            lines.append("      (none found)")
        return lines

    out = ["Sound devices on this computer. * marks the one jarvis-device uses unless you choose another.", ""]
    out += section("Microphones (--input-device):", "max_input_channels", default_in)
    out.append("")
    out += section("Speakers (--output-device):", "max_output_channels", default_out)
    out += ["",
            "Choose one with its number or part of its name, for example --output-device 3.",
            "A Bluetooth speaker, such as an Amazon Echo, is listed by name on Windows and macOS. On Linux",
            "it usually isn't: connect it, make it the computer's sound output in the sound settings, and",
            "leave --output-device out (the default follows the sound settings)."]
    return "\n".join(out)


def list_devices(sd=None) -> str:
    """Describe the microphones and speakers sounddevice can see."""
    if sd is None:
        import sounddevice as sd
    devices = [dict(d) for d in sd.query_devices()]
    hostapis = [dict(h) for h in sd.query_hostapis()]
    # PortAudio's default devices (-1 when there is none)
    default_in, default_out = (x if isinstance(x, int) else -1 for x in sd.default.device)
    return describe_devices(devices, hostapis, default_in, default_out)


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

        def mic_cb(indata, frames, _t, status):
            on_mic(bytes(indata))

        def out_cb(outdata, frames, _t, status):
            outdata[:] = self.playback.read(frames * 2)

        opening = ""
        try:
            if self.mic:
                opening = "microphone"
                s = sd.RawInputStream(samplerate=MIC_RATE, channels=1, dtype="int16", blocksize=MIC_FRAME_SAMPLES,
                                      device=self.input_device, callback=mic_cb)
                s.start()
                self._streams.append(s)
            if self.speaker:
                # The output stream runs all the time (silence when idle), which also keeps a
                # Bluetooth speaker from dropping the start of each reply.
                opening = "speaker"
                o = sd.RawOutputStream(samplerate=SPEAKER_RATE, channels=1, dtype="int16", blocksize=2400,
                                       device=self.output_device, callback=out_cb)
                o.start()
                self._streams.append(o)
        except (ValueError, sd.PortAudioError) as exc:
            self.stop()
            raise SystemExit(device_error(opening, self.input_device if opening == "microphone" else self.output_device,
                                          exc)) from exc

    def stop(self) -> None:
        for s in self._streams:
            s.stop()
            s.close()
        self._streams.clear()
