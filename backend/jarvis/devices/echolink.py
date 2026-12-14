"""Echo Link: the EchoMuse device<->controller wire contract, implemented by JARVIS.

An Echo Dot (2nd gen) running emOS + the unmodified EchoMuse device daemon finds JARVIS over
mDNS (``_emcontroller._tcp``) and dials out on two WebSockets:

* ``/control`` - JSON text: ``register`` -> ``ack``/``pending``/``refused``; buttons, mute,
  volume and wake reports from the device; LEDs, mic start/stop, volume, duck, identify and
  flushes from JARVIS.
* ``/data`` - binary frames, first byte = type, namespaced by direction:
  device->JARVIS ``0x01`` mic PCM ``[0x01][seq u16 BE][s16le 16 kHz mono]``, ``0x04`` VAD end,
  ``0x05`` no speech, ``0x07`` session audio ``[0x07][session u32][seq u16][pcm]``;
  JARVIS->device ``0x02`` speaker PCM, ``0x03`` speaker EOS, ``0x04`` music PCM, ``0x05``
  music EOS (music only when the device announces ``audio_mix``).

Written against EchoMuse commit 044c34f (December 2026). The contract has no version number;
negotiation is by capability strings, and unknown messages, fields and frame codes are
ignored in both directions, as upstream requires. JARVIS announces no optional controller
features, so devices stay on the baseline paths.

The ``jarvis-device`` agent (a PC or Raspberry Pi microphone/speaker) speaks the same
contract, so there is one device protocol. It identifies itself with ``board: jarvis-agent``.

Admission (mirrors EchoMuse's link authentication):
* clients must come from an allowed (local) network;
* a wrong ``X-EM-Token`` is always refused; a device that has presented its token once may
  never connect without it again;
* a token JARVIS didn't issue (an EchoMuse controller's) is ignored until the device is admitted,
  then remembered, so the device can't be impersonated afterwards;
* an unknown device is recorded and told ``pending`` until the owner approves it in the
  Control Centre (unless ``devices.require_approval`` is false); nothing it sends is processed;
* with ``devices.require_token`` a device must also present the token JARVIS issued to it;
* ``/data`` is accepted only from the address of a live, admitted ``/control`` link.

Devices holding EchoMuse credentials dial only ``wss://``: see ``echolink_tls.py``. Re-checked
against EchoMuse ``45263e3`` (14 December 2026): its only contract change since ``044c34f`` is the
optional ``playback_started`` message (capability ``playback_start``), which JARVIS ignores.

Not implemented (deliberately): the ``/shell`` root-shell plane, Wi-Fi changes, BLE proxying
and Sendspin. JARVIS never needs root access to the device.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
import secrets
import struct
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..db import loads
from ..security.network import client_allowed
from ..voice.audio import AudioClip
from ..voice.leds import LedAnimation
from .base import DeviceConnection

log = logging.getLogger("jarvis.devices.echolink")
router = APIRouter(tags=["echo-link"])

# device -> controller frame codes
MIC_PCM, VAD_END, NO_SPEECH, SESSION_AUDIO = 0x01, 0x04, 0x05, 0x07
# controller -> device frame codes
SPEAKER_PCM, SPEAKER_EOS, MUSIC_PCM, MUSIC_EOS = 0x02, 0x03, 0x04, 0x05

BUTTON_CODES = {138: "action", 115: "volume_up", 114: "volume_down", 113: "mute"}
CONTROLLER_FEATURES: list[str] = []  # no optional features: devices use the baseline paths
SPEAKER_RATE = 48000                 # upstream-reported: speaker plane is 48 kHz mono S16_LE
CHUNK_SAMPLES = 4800                 # 100 ms per frame
MAX_CONTROL_BYTES = 64 * 1024
MAX_DATA_BYTES = 256 * 1024


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def link_kind(register: dict[str, Any]) -> str:
    return "native" if register.get("board") == "jarvis-agent" else "echolink"


# ---------------------------------------------------------------------------- connection
class EchoLinkConnection(DeviceConnection):
    """One device speaking the EchoMuse contract."""

    def __init__(self, hub: "EchoLinkHub", control: WebSocket, register: dict[str, Any], peer: str):
        self.hub = hub
        self.control = control
        self.data: WebSocket | None = None
        self.peer = peer
        self.register = register
        self.raw_caps = {str(c) for c in register.get("capabilities") or []}
        self.link = link_kind(register)
        name = "Echo Dot" if self.link == "echolink" else (register.get("name") or "JARVIS device")
        super().__init__(str(register["device_id"]), name, None, self._map_caps())
        self.software_version = str(register.get("version") or "") or None
        self.hardware = {k: register.get(k) for k in ("board", "base_os", "kernel_arch", "kernel_release",
                                                      "boot_reason", "emmc") if register.get(k) is not None}
        self.hardware["peer"] = peer
        self.speaker_rate = int(register.get("speaker_rate") or hub.rt.config.devices.speaker_rate)
        self.stats: dict[str, Any] = {}
        self.mic_frames = 0
        self.mic_gaps = 0
        self._last_seq: int | None = None
        self._send_lock = asyncio.Lock()
        self._data_lock = asyncio.Lock()
        self._generation = {"speech": 0, "music": 0}
        self._mic_on = False
        self.closed = asyncio.Event()

    # ------------------------------------------------------------------ capabilities
    def _map_caps(self) -> set[str]:
        caps = set()
        raw = self.raw_caps
        if "mic" in raw:
            caps.add("mic")
        if "speaker" in raw:
            caps |= {"speaker", "volume"}
        if raw & {"leds", "led_anim"}:
            caps.add("leds")
        if "buttons" in raw:
            caps.add("buttons")
        if "display" in raw:  # jarvis-device's terminal, or a screen; EchoMuse doesn't declare it
            caps.add("display")
        if "audio_mix" in raw:
            caps.add("music_channel")
        if "aec_hw_ref" in raw:
            caps.add("aec")  # the device cancels its own playback, so barge-in wakes are safe
        if "oww_trigger" in raw and self.hub.rt.config.voice.wake.engine == "device":
            caps.add("wake_on_device")
        return caps

    @property
    def host_wake(self) -> bool:
        """True when JARVIS runs the wake word on this device's continuous microphone stream."""
        return ("mic" in self.capabilities and "wake_on_device" not in self.capabilities
                and self.hub.rt.config.voice.wake.engine not in ("device", "disabled"))

    # ------------------------------------------------------------------ control plane
    async def send(self, msg: dict[str, Any]) -> None:
        async with self._send_lock:
            with contextlib.suppress(Exception):
                await self.control.send_text(json.dumps(msg, separators=(",", ":")))

    async def on_control(self, msg: dict[str, Any]) -> None:
        self.last_seen = time.time()
        kind = msg.get("type")
        if kind == "button":
            code = msg.get("clickType")
            button = BUTTON_CODES.get(code) if isinstance(code, int) else None
            if button is None or msg.get("down") is False:
                return  # act on press; releases and unknown buttons are ignored
            details = {"code": code, "held_ms": msg.get("heldMs")}
            if button == "mute" and "muted" in msg:
                details["muted"] = bool(msg["muted"])
            await _call(self.on_button, button, details)
        elif kind == "mute_state":
            muted = bool(msg.get("muted"))
            if muted != self.muted:
                await _call(self.on_button, "mute", {"muted": muted, "reported": True})
        elif kind == "volume_state":
            level = msg.get("level")
            if isinstance(level, (int, float)):
                self.volume = max(0, min(100, int(level)))
                self.hub.rt.events.publish_nowait("device.volume", {"device_id": self.id, "level": self.volume})
        elif kind == "oww_wake":
            score = msg.get("score")
            await _call(self.on_wake, float(score) if isinstance(score, (int, float)) else 1.0)
        elif kind == "stats":
            self.stats = {k: v for k, v in msg.items() if k != "type"}
        elif kind == "listen_end":
            await _call(self.on_listen_end, msg.get("reason") == "no_speech")
        elif kind == "log":
            log.debug("device %s: [%s] %s", self.id, str(msg.get("level"))[:10], str(msg.get("message"))[:300])
        elif kind == "pair_request":
            self.hub.rt.events.publish_nowait("device.pair_request", {"id": self.id, "name": self.name})
        # everything else (ambient_light, ble_*, wifi_*, sendspin_*, playback_stats, pong) is ignored

    # ------------------------------------------------------------------ data plane
    def attach_data(self, ws: WebSocket) -> None:
        self.data = ws

    async def on_data(self, frame: bytes) -> None:
        if not frame:
            return
        code = frame[0]
        if code == MIC_PCM and len(frame) > 3:
            seq = struct.unpack(">H", frame[1:3])[0]
            if self._last_seq is not None and seq != (self._last_seq + 1) & 0xFFFF:
                self.mic_gaps += 1
            self._last_seq = seq
            self.mic_frames += 1
            await _call(self.on_audio, frame[3:])
        elif code == SESSION_AUDIO and len(frame) > 7:
            self.mic_frames += 1
            await _call(self.on_audio, frame[7:])
        elif code == VAD_END:
            await _call(self.on_listen_end, False)
        elif code == NO_SPEECH:
            await _call(self.on_listen_end, True)
        # BLE frames (0x06, 0x08) and unknown codes are ignored

    async def _send_frames(self, code: int, pcm: bytes, channel: str) -> bool:
        if self.data is None:
            return False
        gen = self._generation[channel]
        step = CHUNK_SAMPLES * 2
        for i in range(0, len(pcm), step):
            if self._generation[channel] != gen:
                return False
            async with self._data_lock:
                try:
                    await self.data.send_bytes(bytes([code]) + pcm[i:i + step])
                except Exception:  # noqa: BLE001 - link dropped; the control loop cleans up
                    return False
        return True

    async def _send_marker(self, code: int) -> None:
        if self.data is None:
            return
        async with self._data_lock:
            with contextlib.suppress(Exception):
                await self.data.send_bytes(bytes([code]))

    # ------------------------------------------------------------------ DeviceConnection
    async def play_audio(self, clip: AudioClip, channel: str = "speech") -> None:
        if "speaker" not in self.capabilities:
            return
        pcm = clip.resampled(self.speaker_rate).pcm
        music = channel == "music" and "music_channel" in self.capabilities
        if music:
            await self._send_frames(MUSIC_PCM, pcm, "music")  # continuous stream; EOS via end_stream
        else:
            if await self._send_frames(SPEAKER_PCM, pcm, "speech"):
                await self._send_marker(SPEAKER_EOS)

    async def end_stream(self, channel: str = "music") -> None:
        if channel == "music" and "music_channel" in self.capabilities:
            await self._send_marker(MUSIC_EOS)

    async def stop_audio(self, channel: str = "all") -> None:
        if channel in ("speech", "all"):
            self._generation["speech"] += 1
            await self.send({"type": "speaker_flush"})
        if channel in ("music", "all"):
            self._generation["music"] += 1
            if "music_channel" in self.capabilities:
                await self.send({"type": "music_flush"})
            else:
                await self.send({"type": "speaker_flush"})

    async def set_led(self, anim: LedAnimation) -> None:
        self.led_state = anim.state
        if "leds" in self.capabilities:
            await self.send(anim.to_echomuse(listening=self.listening))

    async def show_status(self, text: str) -> None:
        await super().show_status(text)
        if "display" in self.capabilities:
            await self.send({"type": "display", "text": text})

    async def start_listening(self) -> None:
        await super().start_listening()
        if "mic" in self.capabilities and not self._mic_on:
            await self.send({"type": "mic_start"})
            self._mic_on = True

    async def stop_listening(self) -> None:
        await super().stop_listening()
        if self._mic_on and not self.host_wake:
            await self.send({"type": "mic_stop"})  # host wake keeps the stream open
            self._mic_on = False

    async def open_wake_stream(self) -> None:
        """With host-side wake detection the microphone streams continuously (ungated)."""
        if self.host_wake and not self._mic_on:
            await self.send({"type": "mic_start"})
            self._mic_on = True

    async def set_volume(self, level: int) -> None:
        await super().set_volume(level)
        await self.send({"type": "volume_set", "level": self.volume})

    async def duck(self, on: bool) -> None:
        if "music_channel" in self.capabilities:
            await self.send({"type": "duck", "on": bool(on)})

    async def identify(self) -> None:
        await self.send({"type": "identify"})

    async def close(self) -> None:
        await super().close()
        for ws in (self.data, self.control):
            if ws is not None:
                with contextlib.suppress(Exception):
                    await ws.close()
        self.closed.set()

    def info(self) -> dict[str, Any]:
        out = super().info()
        out.update({"device_capabilities": sorted(self.raw_caps), "mic_frames": self.mic_frames,
                    "mic_gaps": self.mic_gaps, "data_plane": self.data is not None, "stats": self.stats,
                    "authenticated": self.hub.token_state(self.id).get("presented", False)})
        return out


async def _call(fn, *args) -> None:
    if fn is None:
        return
    res = fn(*args)
    if asyncio.iscoroutine(res):
        await res


# ---------------------------------------------------------------------------- hub
class EchoLinkHub:
    """Admission, pairing and the live link table."""

    def __init__(self, rt):
        self.rt = rt
        self.links: dict[str, EchoLinkConnection] = {}      # admitted, attached to a voice pipeline
        self.pending: dict[str, EchoLinkConnection] = {}    # waiting for owner approval
        rt.events.subscribe("device.approved", self._on_approved)

    # ------------------------------------------------------------------ tokens
    def token_state(self, device_id: str) -> dict[str, Any]:
        row = self.rt.db.query_one("SELECT token_hash, settings FROM devices WHERE id = ?", (device_id,))
        if not row:
            return {}
        settings = loads(row["settings"], {}) or {}
        return {"hash": row["token_hash"], "presented": bool(settings.get("token_presented"))}

    def issue_token(self, device_id: str) -> str:
        """A fresh per-device token. Shown once; only its hash is stored."""
        token = new_token()
        row = self.rt.db.query_one("SELECT settings FROM devices WHERE id = ?", (device_id,))
        if row is None:
            raise KeyError(device_id)
        settings = loads(row["settings"], {}) or {}
        settings["token_presented"] = False
        self.rt.db.update("devices", "id", device_id, {"token_hash": hash_token(token),
                                                       "settings": json.dumps(settings)})
        return token

    def _mark_presented(self, device_id: str) -> None:
        row = self.rt.db.query_one("SELECT settings FROM devices WHERE id = ?", (device_id,))
        settings = loads(row["settings"], {}) if row else {}
        if not (settings or {}).get("token_presented"):
            settings = dict(settings or {})
            settings["token_presented"] = True
            self.rt.db.update("devices", "id", device_id, {"settings": json.dumps(settings)})

    def decide(self, device_id: str, token: str | None) -> str:
        """``accept`` | ``pending`` | ``refuse`` for a registering device."""
        state = self.token_state(device_id)
        stored = state.get("hash")
        token_ok = False
        if token and stored:
            if not hmac.compare_digest(hash_token(token), stored):
                return "refuse"
            token_ok = True
        elif stored and not token and state.get("presented"):
            return "refuse"  # it has proven it holds the token; a tokenless dial is an impostor
        # a token for a device JARVIS issued none to is ignored, as upstream does
        if self.rt.config.devices.require_token and not token_ok:
            return "pending"  # visible in the Control Centre (to issue a token) but never admitted
        if not self.rt.devices.is_approved(device_id):
            if self.rt.config.devices.require_approval:
                return "pending"
        return "accept"

    # ------------------------------------------------------------------ links
    async def admit(self, conn: EchoLinkConnection) -> None:
        self.pending.pop(conn.id, None)
        old = self.links.get(conn.id)
        if old is not None and old is not conn:
            await old.close()
        self.links[conn.id] = conn
        await conn.send({"type": "ack", "device_id": conn.id, "features": CONTROLLER_FEATURES,
                         "time_ms": int(time.time() * 1000)})
        await self.push_config(conn)
        pipe = await self.rt.devices.attach(conn, approved=True)
        conn.on_listen_end = pipe.on_device_endpoint
        if conn.presented_token and not self.token_state(conn.id).get("hash"):
            self.adopt_token(conn.id, conn.presented_token)
        await conn.open_wake_stream()

    def adopt_token(self, device_id: str, token: str) -> None:
        """Remember the token an admitted device presented when JARVIS had issued it none, such as
        the one an EchoMuse controller gave an Echo Dot. Admission needed the owner's approval
        (unless they turned approval off), and from now on the device can't connect without it."""
        row = self.rt.db.query_one("SELECT settings FROM devices WHERE id = ?", (device_id,))
        if row is None:
            return
        settings = loads(row["settings"], {}) or {}
        settings["token_presented"] = True
        self.rt.db.update("devices", "id", device_id, {"token_hash": hash_token(token),
                                                       "settings": json.dumps(settings)})
        log.info("device %s: remembered the link token it presented", device_id)

    async def push_config(self, conn: EchoLinkConnection) -> None:
        w = self.rt.config.voice.wake
        if "wake_on_device" in getattr(conn, "capabilities", ()):
            own = self.rt.devices.wake_threshold(conn.id)
            await conn.send({"type": "config", "owwOnDevice": True,
                             "owwThreshold": own if own is not None else w.threshold,
                             "owwMinFrames": w.min_frames})

    async def _on_approved(self, event) -> None:
        conn = self.pending.get(event.data.get("id"))
        if conn is not None and event.data.get("approved"):
            decision = self.decide(conn.id, conn.presented_token)
            if decision == "accept":
                await self.admit(conn)

    async def drop(self, conn: EchoLinkConnection) -> None:
        if self.pending.get(conn.id) is conn:
            del self.pending[conn.id]
        if self.links.get(conn.id) is conn:
            del self.links[conn.id]
            await self.rt.devices.detach(conn)
        conn.closed.set()

    def find_for_data(self, peer: str, device_id: str | None) -> EchoLinkConnection | None:
        if device_id:
            conn = self.links.get(device_id)
            return conn if conn and conn.peer == peer else None
        matches = [c for c in self.links.values() if c.peer == peer]
        return matches[0] if len(matches) == 1 else None

    def status_summary(self) -> dict[str, Any]:
        return {"linked": sorted(self.links), "pending": sorted(self.pending)}


def _peer(ws: WebSocket) -> str:
    return ws.client.host if ws.client else "?"


def _hub(ws: WebSocket) -> EchoLinkHub | None:
    rt = ws.app.state.runtime
    return getattr(rt, "echolink", None)


async def _receive_json(ws: WebSocket, timeout: float | None = None) -> dict[str, Any] | None:
    raw = await asyncio.wait_for(ws.receive_text(), timeout) if timeout else await ws.receive_text()
    if len(raw) > MAX_CONTROL_BYTES:
        return None
    try:
        msg = json.loads(raw)
    except ValueError:
        return None
    return msg if isinstance(msg, dict) else None


@router.websocket("/control")
async def control_plane(ws: WebSocket) -> None:
    hub = _hub(ws)
    rt = ws.app.state.runtime
    peer = _peer(ws)
    if hub is None or not rt.config.devices.echolink_enabled or not client_allowed(peer, rt.config.server.allow_networks):
        await ws.close(code=1008)
        return
    await ws.accept()
    token = ws.headers.get("x-em-token") or None
    try:
        register = await _receive_json(ws, timeout=15)
    except (TimeoutError, WebSocketDisconnect):
        with contextlib.suppress(Exception):
            await ws.close()
        return
    if not register or register.get("type") != "register" or not register.get("device_id"):
        await ws.close(code=1002)
        return
    register["device_id"] = str(register["device_id"])[:64]
    conn = EchoLinkConnection(hub, ws, register, peer)
    conn.presented_token = token
    decision = hub.decide(conn.id, token)
    if decision == "refuse":
        log.warning("refused device %s from %s (credentials)", conn.id, peer)
        rt.audit.record("echolink", "device.refused", conn.id, "denied", {"peer": peer})
        await conn.send({"type": "refused"})
        await ws.close(code=1008)
        return
    if token and hub.token_state(conn.id).get("hash"):
        hub._mark_presented(conn.id)
    if decision == "pending":
        rt.devices.record(conn, approved=False)
        hub.pending[conn.id] = conn
        await conn.send({"type": "pending", **({"pairing": True} if register.get("pairing") else {})})
        rt.events.publish_nowait("device.pending", {"id": conn.id, "name": conn.name, "peer": peer,
                                                    "link": conn.link})
        log.info("device %s from %s is waiting for approval", conn.id, peer)
    else:
        await hub.admit(conn)
    try:
        while True:
            msg = await _receive_json(ws)
            if msg is None:
                continue
            if hub.links.get(conn.id) is conn:
                await conn.on_control(msg)
            else:
                conn.last_seen = time.time()  # pending: nothing is processed
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001
        log.exception("control link for %s failed", conn.id)
    finally:
        await hub.drop(conn)
        if conn.data is not None:
            with contextlib.suppress(Exception):
                await conn.data.close()


@router.websocket("/data")
async def data_plane(ws: WebSocket) -> None:
    hub = _hub(ws)
    peer = _peer(ws)
    if hub is None:
        await ws.close(code=1008)
        return
    device_id = ws.headers.get("x-em-device-id") or ws.query_params.get("device_id")
    conn = None
    for _ in range(20):  # the device may dial /data a moment before /control is admitted
        conn = hub.find_for_data(peer, device_id)
        if conn is not None:
            break
        await asyncio.sleep(0.1)
    token = ws.headers.get("x-em-token")
    if conn is None or (token and conn.presented_token and not hmac.compare_digest(token, conn.presented_token)):
        await ws.close(code=1008)
        return
    await ws.accept()
    conn.attach_data(ws)
    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            frame = msg.get("bytes")
            if frame and len(frame) <= MAX_DATA_BYTES:
                await conn.on_data(frame)
    except WebSocketDisconnect:
        pass
    finally:
        if conn.data is ws:
            conn.data = None
