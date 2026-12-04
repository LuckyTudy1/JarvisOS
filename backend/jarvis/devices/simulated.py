"""A software device used by the test-suite and by the Control Centre's simulator.

Everything it does is recorded so behaviour can be asserted: LED states, audio played,
volume changes. It is always labelled "simulated" in the dashboard so it is never mistaken
for real hardware.
"""

from __future__ import annotations

import inspect
from typing import Any

from ..voice.audio import AudioClip
from ..voice.leds import LedAnimation
from .base import DeviceConnection


class SimulatedDevice(DeviceConnection):
    link = "simulated"

    def __init__(self, device_id: str = "simulator", name: str = "Simulator", room: str | None = "Virtual",
                 capabilities: set[str] | None = None):
        super().__init__(device_id, name, room,
                         capabilities or {"mic", "speaker", "leds", "buttons", "volume", "music_channel"})
        self.led_history: list[str] = []
        self.status_history: list[str] = []
        self.audio_log: list[dict[str, Any]] = []
        self.events: list[tuple[str, Any]] = []
        self.software_version = "simulated"

    async def play_audio(self, clip: AudioClip, channel: str = "speech") -> None:
        self.audio_log.append({"channel": channel, "seconds": round(clip.seconds, 3), "rate": clip.rate,
                               "bytes": len(clip.pcm)})

    async def stop_audio(self, channel: str = "all") -> None:
        self.events.append(("stop_audio", channel))

    async def set_led(self, anim: LedAnimation) -> None:
        self.led_state = anim.state
        self.led_history.append(anim.state)

    async def show_status(self, text: str) -> None:
        await super().show_status(text)
        self.status_history.append(text)

    async def start_listening(self) -> None:
        await super().start_listening()
        self.events.append(("mic_start", None))

    async def stop_listening(self) -> None:
        await super().stop_listening()
        self.events.append(("mic_stop", None))

    async def set_volume(self, level: int) -> None:
        await super().set_volume(level)
        self.events.append(("volume", self.volume))

    async def duck(self, on: bool) -> None:
        self.events.append(("duck", on))

    # ------------------------------------------------------------------ test helpers
    async def press(self, button: str, **details: Any) -> None:
        if self.on_button:
            res = self.on_button(button, details)
            if inspect.isawaitable(res):
                await res

    async def wake(self, score: float = 0.9) -> None:
        if self.on_wake:
            res = self.on_wake(score)
            if inspect.isawaitable(res):
                await res

    async def send_audio(self, pcm16k: bytes, chunk: int = 3200) -> None:
        for i in range(0, len(pcm16k), chunk):
            if self.on_audio:
                res = self.on_audio(pcm16k[i:i + chunk])
                if inspect.isawaitable(res):
                    await res
