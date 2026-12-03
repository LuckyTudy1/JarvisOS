"""Minimal client for the Wyoming protocol (Home Assistant / Rhasspy voice services).

Lets the heavy speech engines run as separate processes or on another machine
(``wyoming-faster-whisper`` :10300, ``wyoming-piper`` :10200, ``wyoming-openwakeword`` :10400).
Wire format per event: one JSON header line ``{"type", "data"?, "data_length"?,
"payload_length"?}\\n``, then ``data_length`` bytes of JSON data, then ``payload_length`` bytes.
Wyoming has no authentication: only point it at trusted hosts on your LAN.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse


@dataclass
class WyomingEvent:
    type: str
    data: dict[str, Any] = field(default_factory=dict)
    payload: bytes = b""


class WyomingClient:
    def __init__(self, uri: str, timeout: float = 15.0):
        u = urlparse(uri)
        if u.scheme != "tcp" or not u.hostname or not u.port:
            raise ValueError(f"Wyoming URI must look like tcp://host:port, got {uri!r}")
        self.host, self.port, self.timeout = u.hostname, u.port, timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None

    async def __aenter__(self) -> "WyomingClient":
        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), timeout=self.timeout)
        return self

    async def __aexit__(self, *exc) -> None:
        if self._writer:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass

    async def write(self, event: WyomingEvent) -> None:
        assert self._writer is not None
        data = json.dumps(event.data).encode() if event.data else b""
        header: dict[str, Any] = {"type": event.type}
        if data:
            header["data_length"] = len(data)
        if event.payload:
            header["payload_length"] = len(event.payload)
        self._writer.write(json.dumps(header).encode() + b"\n" + data + event.payload)
        await self._writer.drain()

    async def read(self) -> WyomingEvent:
        assert self._reader is not None
        line = await asyncio.wait_for(self._reader.readline(), timeout=self.timeout)
        if not line:
            raise ConnectionError("Wyoming server closed the connection")
        header = json.loads(line)
        data = dict(header.get("data") or {})
        if header.get("data_length"):
            data.update(json.loads(await self._reader.readexactly(header["data_length"])))
        payload = await self._reader.readexactly(header["payload_length"]) if header.get("payload_length") else b""
        return WyomingEvent(header["type"], data, payload)

    async def read_until(self, *types: str, limit: int = 10000) -> WyomingEvent:
        for _ in range(limit):
            ev = await self.read()
            if ev.type in types:
                return ev
        raise ConnectionError("expected Wyoming event not received")


async def wyoming_transcribe(uri: str, pcm16k: bytes, language: str = "en") -> str:
    async with WyomingClient(uri, timeout=60) as c:
        await c.write(WyomingEvent("transcribe", {"language": language}))
        fmt = {"rate": 16000, "width": 2, "channels": 1}
        await c.write(WyomingEvent("audio-start", fmt))
        chunk = 3200
        for i in range(0, len(pcm16k), chunk):
            await c.write(WyomingEvent("audio-chunk", fmt, pcm16k[i:i + chunk]))
        await c.write(WyomingEvent("audio-stop", {}))
        ev = await c.read_until("transcript")
        return str(ev.data.get("text", "")).strip()


async def wyoming_synthesize(uri: str, text: str, voice: str | None = None) -> tuple[bytes, int]:
    async with WyomingClient(uri, timeout=60) as c:
        data: dict[str, Any] = {"text": text}
        if voice:
            data["voice"] = {"name": voice}
        await c.write(WyomingEvent("synthesize", data))
        pcm = bytearray()
        rate = 22050
        while True:
            ev = await c.read()
            if ev.type == "audio-start":
                rate = int(ev.data.get("rate", rate))
            elif ev.type == "audio-chunk":
                rate = int(ev.data.get("rate", rate))
                if int(ev.data.get("width", 2)) != 2 or int(ev.data.get("channels", 1)) != 1:
                    raise ValueError("unsupported Wyoming audio format")
                pcm += ev.payload
            elif ev.type == "audio-stop":
                return bytes(pcm), rate


async def wyoming_describe(uri: str) -> dict[str, Any]:
    async with WyomingClient(uri, timeout=5) as c:
        await c.write(WyomingEvent("describe", {}))
        ev = await c.read_until("info")
        return ev.data
