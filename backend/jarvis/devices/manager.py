"""Device registry, multi-room wake arbitration and alert routing."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from ..db import utcnow
from ..security.auth import Principal
from ..security.rbac import VOICE_ROLE
from ..voice.pipeline import VoicePipeline
from .base import DeviceConnection

log = logging.getLogger("jarvis.devices")


class DeviceManager:
    def __init__(self, rt):
        self.rt = rt
        self.connections: dict[str, DeviceConnection] = {}
        self.pipelines: dict[str, VoicePipeline] = {}
        self._pending_wakes: list[tuple[DeviceConnection, float, str]] = []
        self._arbitration: asyncio.Task | None = None
        self._settings_cache: dict[str, float | None] = {}
        for topic in ("timer.finished", "alarm.ringing", "reminder.due", "alarm.stopped", "schedule.missed"):
            rt.events.subscribe(topic, self._on_schedule_event)

    # ------------------------------------------------------------------ registry (database)
    def known(self) -> list[dict[str, Any]]:
        rows = self.rt.db.query("SELECT id, name, room, link, approved, software_version, hardware, capabilities, "
                                "settings, first_seen, last_seen FROM devices ORDER BY name")
        for r in rows:
            for k in ("hardware", "capabilities", "settings"):
                r[k] = json.loads(r[k]) if r[k] else None
            conn = self.connections.get(r["id"])
            r["online"] = bool(conn and conn.online)
            r["live"] = conn.info() if conn else None
            r["voice"] = self.pipelines[r["id"]].info() if r["id"] in self.pipelines else None
        return rows

    def record(self, conn: DeviceConnection, approved: bool) -> dict[str, Any]:
        row = self.rt.db.query_one("SELECT * FROM devices WHERE id = ?", (conn.id,))
        now = utcnow()
        values = {"software_version": conn.software_version, "hardware": json.dumps(conn.hardware),
                  "capabilities": json.dumps(sorted(conn.capabilities)), "last_seen": now, "link": conn.link}
        if row:
            self.rt.db.update("devices", "id", conn.id, values)
            conn.name = row["name"] or conn.name
            conn.room = row["room"] or conn.room
            return self.rt.db.query_one("SELECT * FROM devices WHERE id = ?", (conn.id,))
        self.rt.db.insert("devices", {"id": conn.id, "name": conn.name, "room": conn.room, "approved": approved,
                                      "first_seen": now, **values})
        self.rt.events.publish_nowait("device.discovered", {"id": conn.id, "name": conn.name, "link": conn.link})
        return self.rt.db.query_one("SELECT * FROM devices WHERE id = ?", (conn.id,))

    def is_approved(self, device_id: str) -> bool:
        row = self.rt.db.query_one("SELECT approved FROM devices WHERE id = ?", (device_id,))
        return bool(row and row["approved"])

    def approve(self, device_id: str, approved: bool = True) -> None:
        self.rt.db.update("devices", "id", device_id, {"approved": approved})
        self.rt.events.publish_nowait("device.approved", {"id": device_id, "approved": approved}, "devices")

    # ------------------------------------------------------------------ per-device settings
    def settings(self, device_id: str) -> dict[str, Any]:
        row = self.rt.db.query_one("SELECT settings FROM devices WHERE id = ?", (device_id,))
        try:
            return json.loads(row["settings"]) if row and row["settings"] else {}
        except ValueError:
            return {}

    def wake_threshold(self, device_id: str) -> float | None:
        """This device's own wake-word sensitivity, or None to use the default."""
        if device_id not in self._settings_cache:
            value = self.settings(device_id).get("wake_threshold")
            self._settings_cache[device_id] = float(value) if isinstance(value, (int, float)) else None
        return self._settings_cache[device_id]

    async def set_wake_threshold(self, device_id: str, threshold: float | None) -> None:
        settings = self.settings(device_id)
        if threshold is None:
            settings.pop("wake_threshold", None)
        else:
            settings["wake_threshold"] = round(float(threshold), 3)
        self.rt.db.update("devices", "id", device_id, {"settings": json.dumps(settings) if settings else None})
        self._settings_cache.pop(device_id, None)  # the device's wake detector is rebuilt on its next frame
        conn = self.connections.get(device_id)
        hub = getattr(self.rt, "echolink", None)
        if conn is not None and hub is not None and hasattr(hub, "push_config"):
            await hub.push_config(conn)  # an Echo Dot that detects the wake word itself gets the new value

    def rename(self, device_id: str, name: str | None = None, room: str | None = None) -> None:
        values: dict[str, Any] = {}
        if name:
            values["name"] = name.strip()[:60]
        if room is not None:
            values["room"] = room.strip()[:60] or None
        if values:
            self.rt.db.update("devices", "id", device_id, values)
        conn = self.connections.get(device_id)
        if conn:
            conn.name = values.get("name", conn.name)
            conn.room = values.get("room", conn.room)

    async def forget(self, device_id: str) -> None:
        conn = self.connections.get(device_id)
        if conn:
            await self.detach(conn)
            await conn.close()
        self.rt.db.execute("DELETE FROM devices WHERE id = ?", (device_id,))
        self._settings_cache.pop(device_id, None)

    # ------------------------------------------------------------------ live connections
    async def attach(self, conn: DeviceConnection, approved: bool = True) -> VoicePipeline:
        self.record(conn, approved)
        old = self.connections.get(conn.id)
        if old is not None and old is not conn:
            await self.detach(old)
        self.connections[conn.id] = conn
        pipe = VoicePipeline(self.rt, conn)
        self.pipelines[conn.id] = pipe
        conn.on_audio = pipe.on_audio
        conn.on_wake = lambda score, c=conn: self.report_wake(c, score, "device")
        conn.on_button = pipe.on_button
        conn.on_listen_end = pipe.on_device_endpoint
        conn.online = True
        await pipe.led("muted" if conn.muted else "standby")
        await self.rt.events.publish("device.connected", conn.info(), source="devices")
        log.info("device %s (%s via %s) connected", conn.name, conn.id, conn.link)
        return pipe

    async def detach(self, conn: DeviceConnection) -> None:
        if self.connections.get(conn.id) is conn:
            del self.connections[conn.id]
            self.pipelines.pop(conn.id, None)
            conn.online = False
            self.rt.db.update("devices", "id", conn.id, {"last_seen": utcnow()})
            await self.rt.events.publish("device.disconnected", {"id": conn.id, "name": conn.name}, source="devices")

    def get(self, device_id: str) -> DeviceConnection | None:
        return self.connections.get(device_id)

    def pipeline(self, device_id: str | None) -> VoicePipeline | None:
        if device_id and device_id in self.pipelines:
            return self.pipelines[device_id]
        return None

    def speakers(self) -> list[VoicePipeline]:
        return [p for p in self.pipelines.values() if p.device.online and p.device.has("speaker")]

    def voice_principal(self, conn: DeviceConnection) -> Principal:
        role = VOICE_ROLE + ("+personal" if self.rt.config.security.voice_personal_data else "")
        return Principal(user_id=None, username=f"voice@{conn.name}", role=role, kind="voice")

    # ------------------------------------------------------------------ wake arbitration
    async def report_wake(self, conn: DeviceConnection, score: float, source: str) -> None:
        """Several devices in earshot may hear the same wake word; only the best one answers."""
        window = self.rt.config.devices.arbitration_window_ms / 1000
        if window <= 0 or len(self.pipelines) <= 1:
            await self._answer(conn, score, source)
            return
        self._pending_wakes.append((conn, score, source))
        if self._arbitration is None or self._arbitration.done():
            self._arbitration = asyncio.create_task(self._arbitrate(window))

    async def _arbitrate(self, window: float) -> None:
        await asyncio.sleep(window)
        wakes, self._pending_wakes = self._pending_wakes, []
        if not wakes:
            return
        conn, score, source = max(wakes, key=lambda w: w[1])
        if len(wakes) > 1:
            log.info("wake arbitration: %s won (%.2f) over %s", conn.name, score,
                     ", ".join(f"{c.name} {s:.2f}" for c, s, _ in wakes if c is not conn))
        for other, _, _ in wakes:
            if other is not conn:
                await other.decline_wake("ceded")
        await self._answer(conn, score, source)

    async def _answer(self, conn: DeviceConnection, score: float, source: str) -> None:
        pipe = self.pipelines.get(conn.id)
        if not (pipe and await pipe.on_wake(score, source)):
            await conn.decline_wake("busy")

    # ------------------------------------------------------------------ alerts
    def _targets(self, device_id: str | None) -> list[VoicePipeline]:
        if device_id and device_id in self.pipelines:
            return [self.pipelines[device_id]]
        return self.speakers()

    async def _on_schedule_event(self, event) -> None:
        data = event.data
        if event.topic in ("timer.finished", "alarm.ringing"):
            for p in self._targets(data.get("device_id")):
                asyncio.create_task(p.ring(data))
        elif event.topic == "alarm.stopped":
            for p in self.pipelines.values():
                await p.stop_ringing(data["id"])
        elif event.topic == "reminder.due":
            text = f"Here's your reminder: {data.get('message') or 'you asked me to remind you'}."
            for p in self._targets(data.get("device_id")):
                asyncio.create_task(p.announce(text))
        elif event.topic == "schedule.missed":
            pass  # announced on the next interaction / startup summary

    async def announce(self, text: str, device_id: str | None = None, sound: str = "notification") -> int:
        targets = self._targets(device_id)
        for p in targets:
            asyncio.create_task(p.announce(text, sound))
        return len(targets)

    def status_summary(self) -> dict[str, Any]:
        online = [c.info() for c in self.connections.values() if c.online]
        return {"online": len(online), "known": self.rt.db.scalar("SELECT COUNT(*) FROM devices"),
                "devices": [{"id": d["id"], "name": d["name"], "link": d["link"], "led_state": d["led_state"]}
                            for d in online]}

    def status_line(self) -> str:
        names = ", ".join(f"{c.name} ({c.link})" for c in self.connections.values() if c.online) or "none"
        return f"Devices online: {names}"

    async def close(self) -> None:
        for conn in list(self.connections.values()):
            try:
                await conn.close()
            except Exception:  # noqa: BLE001
                pass
        self.connections.clear()
        self.pipelines.clear()

    def uptime(self, device_id: str) -> float | None:
        conn = self.connections.get(device_id)
        return time.time() - conn.connected_at if conn else None
