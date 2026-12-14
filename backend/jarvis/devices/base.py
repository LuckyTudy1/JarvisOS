"""Device abstraction: anything with a microphone and/or speaker that JARVIS talks to.

Implementations: ``echolink`` (an Echo Dot running emOS + the EchoMuse device daemon),
``native`` (the ``jarvis-device`` agent on a PC or Raspberry Pi), and ``simulated`` (tests and
the Control Centre's simulator). The voice pipeline only uses this interface.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import Any
from collections.abc import Awaitable, Callable

from ..voice.audio import AudioClip
from ..voice.leds import LedAnimation

AudioHandler = Callable[[bytes], Awaitable[None] | None]
WakeHandler = Callable[[float], Awaitable[None] | None]
ButtonHandler = Callable[[str, dict], Awaitable[None] | None]


class DeviceConnection(ABC):
    link = "base"

    def __init__(self, device_id: str, name: str, room: str | None = None, capabilities: set[str] | None = None):
        self.id = device_id
        self.name = name
        self.room = room
        self.capabilities = set(capabilities or ())
        self.online = True
        self.volume = 50
        self.muted = False
        self.listening = False
        self.connected_at = time.time()
        self.last_seen = time.time()
        self.led_state = "standby"
        self.status_text = ""  # "Thinking…" while JARVIS works out an answer; shown by devices with a display
        self.hardware: dict[str, Any] = {}
        self.software_version: str | None = None
        # set by the device manager
        self.on_audio: AudioHandler | None = None
        self.on_wake: WakeHandler | None = None
        self.on_button: ButtonHandler | None = None
        self.on_state: Callable[[], Any] | None = None
        self.on_listen_end: Callable[[bool], Any] | None = None
        self.presented_token: str | None = None

    # capabilities (strings): mic, speaker, leds, wake_on_device, buttons, music_channel, volume, display
    def has(self, cap: str) -> bool:
        return cap in self.capabilities

    @abstractmethod
    async def play_audio(self, clip: AudioClip, channel: str = "speech") -> None:
        """Queue audio for playback. ``channel`` is speech (TTS/cues) or music."""

    @abstractmethod
    async def stop_audio(self, channel: str = "all") -> None:
        ...

    @abstractmethod
    async def set_led(self, anim: LedAnimation) -> None:
        ...

    async def show_status(self, text: str) -> None:
        """Short status text ("Thinking…", or "" to clear). Links send it on to devices with a display."""
        self.status_text = text

    async def end_stream(self, channel: str = "music") -> None:
        """Marks the end of a continuous stream (music) on links that need it."""
        return None

    async def start_listening(self) -> None:
        self.listening = True

    async def stop_listening(self) -> None:
        self.listening = False

    async def decline_wake(self, reason: str = "declined") -> None:
        """A wake this device reported won't be answered (busy, muted, or another device won).
        An Echo Dot listening privately stops sending audio; other devices need do nothing."""
        return None

    async def set_volume(self, level: int) -> None:
        self.volume = max(0, min(100, int(level)))

    async def duck(self, on: bool) -> None:
        return None

    async def identify(self) -> None:
        return None

    async def close(self) -> None:
        self.online = False

    def info(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "room": self.room, "link": self.link, "online": self.online,
                "capabilities": sorted(self.capabilities), "volume": self.volume, "muted": self.muted,
                "listening": self.listening, "led_state": self.led_state, "status_text": self.status_text,
                "connected_at": self.connected_at,
                "last_seen": self.last_seen, "hardware": self.hardware, "software_version": self.software_version}
