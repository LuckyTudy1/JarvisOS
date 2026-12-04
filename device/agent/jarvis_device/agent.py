"""Echo Link client: the device side of the EchoMuse wire contract."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import socket
import struct
from dataclasses import dataclass, field
from typing import Any

import websockets
from websockets.asyncio.client import connect

from . import __version__
from .audio import Playback

log = logging.getLogger("jarvis_device")

BUTTONS = {"action": 138, "volume_up": 115, "volume_down": 114, "mute": 113}
LED_STATE_GLYPH = {"off": "○", "solid": "●", "spin": "◐", "rotate": "◑", "pulse": "◉", "meter": "♪"}


@dataclass
class AgentConfig:
    controller: str                      # ws://host:port, or wss://host:port when JARVIS uses HTTPS
    device_id: str
    name: str = "JARVIS device"
    token: str | None = None
    cafile: str | None = None            # certificate (or CA) to trust for wss://, e.g. a self-signed one
    mic: bool = True
    speaker: bool = True
    show_leds: bool = True
    capabilities: list[str] = field(default_factory=list)

    def caps(self) -> list[str]:
        if self.capabilities:
            return self.capabilities
        caps = ["leds", "led_anim", "buttons", "display"]
        if self.mic:
            caps.append("mic")
        if self.speaker:
            caps += ["speaker", "audio_mix"]
        return caps


class DeviceAgent:
    def __init__(self, cfg: AgentConfig, audio):
        self.cfg = cfg
        self.audio = audio
        self.playback: Playback = audio.playback
        self.state = "disconnected"   # disconnected | pending | refused | linked
        self.mic_on = False
        self.muted = False
        self.volume = 50
        self.led: dict[str, Any] | None = None
        self.led_log: list[dict[str, Any]] = []
        self.display_text = ""
        self.received: list[dict[str, Any]] = []
        self._control = None
        self._data = None
        self._seq = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._mic_queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=50)
        self.linked = asyncio.Event()

    # ------------------------------------------------------------------ connection
    def _headers(self) -> dict[str, str]:
        h = {"X-EM-Device-Id": self.cfg.device_id}
        if self.cfg.token:
            h["X-EM-Token"] = self.cfg.token
        return h

    def register_message(self) -> dict[str, Any]:
        msg = {"type": "register", "device_id": self.cfg.device_id, "version": f"jarvis-device {__version__}",
               "capabilities": self.cfg.caps(), "board": "jarvis-agent", "base_os": "unknown",
               "name": self.cfg.name, "speaker_rate": 48000}
        with contextlib.suppress(OSError):
            ip = socket.gethostbyname(socket.gethostname())
            if not ip.startswith("127."):
                msg["ip"] = ip
        return msg

    async def run_forever(self) -> None:
        self._loop = asyncio.get_running_loop()
        self.audio.start(self._on_mic_frame)
        backoff = 1.0
        try:
            while True:
                try:
                    await self.run_once()
                    backoff = 1.0
                except (OSError, websockets.exceptions.WebSocketException) as exc:
                    log.warning("link to %s lost: %s", self.cfg.controller, exc)
                if self.state == "refused":
                    log.error("JARVIS refused this device's credentials. Check the token, then restart.")
                    return
                self.state = "disconnected"
                self.linked.clear()
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)
        finally:
            self.audio.stop()

    def _tls(self) -> dict:
        """With wss:// and --cafile, trust that certificate (system trust store otherwise)."""
        if self.cfg.controller.startswith("wss://") and self.cfg.cafile:
            import ssl

            return {"ssl": ssl.create_default_context(cafile=self.cfg.cafile)}
        return {}

    async def run_once(self) -> None:
        base = self.cfg.controller.rstrip("/")
        async with connect(f"{base}/control", additional_headers=self._headers(), ping_interval=20,
                           ping_timeout=30, max_size=2 ** 20, **self._tls()) as control:
            self._control = control
            await control.send(json.dumps(self.register_message()))
            data_task = asyncio.create_task(self._data_loop(base))
            sender = asyncio.create_task(self._mic_sender())
            try:
                async for raw in control:
                    if isinstance(raw, str):
                        await self.on_control(json.loads(raw))
            finally:
                data_task.cancel()
                sender.cancel()
                self._control = None

    async def _data_loop(self, base: str) -> None:
        await self.linked.wait()
        async with connect(f"{base}/data", additional_headers=self._headers(), ping_interval=20,
                           ping_timeout=30, max_size=2 ** 22, **self._tls()) as data:
            self._data = data
            try:
                async for frame in data:
                    if isinstance(frame, bytes):
                        self.on_data(frame)
            finally:
                self._data = None

    # ------------------------------------------------------------------ control
    async def on_control(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        self.received.append(msg)
        if kind == "ack":
            self.state = "linked"
            self.linked.set()
            log.info("linked to JARVIS as %s", self.cfg.device_id)
        elif kind == "pending":
            self.state = "pending"
            log.info("waiting for approval in the JARVIS Control Centre (device id %s)", self.cfg.device_id)
        elif kind == "refused":
            self.state = "refused"
        elif kind in ("leds", "led_anim"):
            self.led = msg
            self.led_log.append(msg)
            self._show()
        elif kind == "display":  # "Thinking…" while JARVIS works out an answer, "" when it's done
            self.display_text = str(msg.get("text") or "")[:80]
            self._show()
        elif kind == "mic_start":
            self.mic_on = True
        elif kind == "mic_stop":
            self.mic_on = False
        elif kind == "volume_set":
            self.set_volume(int(msg.get("level", self.volume)))
        elif kind == "duck":
            self.playback.ducked = bool(msg.get("on"))
        elif kind == "speaker_flush":
            self.playback.flush("speech")
        elif kind == "music_flush":
            self.playback.flush("music")
        elif kind == "identify":
            print("\n[JARVIS] identify: this is", self.cfg.name, flush=True)
        elif kind == "ping":
            await self.send({"type": "pong", "id": msg.get("id")})

    def _show(self) -> None:
        """One status line on the terminal: the light ring, then any status text."""
        if self.cfg.show_leds and self.led is not None:
            print(f"\r[LED] {describe_led(self.led)} {self.display_text:<12}    ", end="", flush=True)

    async def send(self, msg: dict[str, Any]) -> None:
        if self._control is not None:
            await self._control.send(json.dumps(msg))

    def set_volume(self, level: int) -> None:
        self.volume = max(0, min(100, level))
        self.playback.volume = self.volume / 100

    # ------------------------------------------------------------------ data
    def on_data(self, frame: bytes) -> None:
        code, payload = frame[0], frame[1:]
        if code == 0x02:
            self.playback.push("speech", payload)
        elif code == 0x03:
            self.playback.speech_streams += 1
        elif code == 0x04:
            self.playback.push("music", payload)
        # 0x05 music EOS needs no action; unknown codes are ignored

    def _on_mic_frame(self, pcm: bytes) -> None:
        """Called from the audio thread."""
        if not self.mic_on or self.muted or self._loop is None:
            return
        self._loop.call_soon_threadsafe(self._enqueue_mic, pcm)

    def _enqueue_mic(self, pcm: bytes) -> None:
        if self._mic_queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                self._mic_queue.get_nowait()
        self._mic_queue.put_nowait(pcm)

    async def _mic_sender(self) -> None:
        while True:
            pcm = await self._mic_queue.get()
            if self._data is None:
                continue
            self._seq = (self._seq + 1) & 0xFFFF
            with contextlib.suppress(Exception):
                await self._data.send(bytes([0x01]) + struct.pack(">H", self._seq) + pcm)

    # ------------------------------------------------------------------ buttons
    async def press(self, button: str) -> None:
        code = BUTTONS[button]
        if button == "mute":
            self.muted = not self.muted
            await self.send({"type": "button", "clickType": code, "down": True, "muted": self.muted})
            await self.send({"type": "mute_state", "muted": self.muted})
            return
        await self.send({"type": "button", "clickType": code, "down": True})


def describe_led(msg: dict[str, Any]) -> str:
    if msg.get("type") == "leds":
        lit = sum(1 for led in msg.get("leds", []) if led.get("r") or led.get("g") or led.get("b"))
        return f"progress {lit}/12"
    anim = msg.get("anim") or msg
    colours = anim.get("colors") or [[0, 0, 0]]
    r, g, b = colours[0]
    glyph = LED_STATE_GLYPH.get(anim.get("pattern"), "?")
    return f"{glyph} {anim.get('pattern')} \x1b[38;2;{r};{g};{b}m██\x1b[0m"
