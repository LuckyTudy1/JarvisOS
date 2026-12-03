"""Device registry and the software simulator."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..devices.simulated import SimulatedDevice
from ..runtime import JarvisRuntime
from ..security.auth import Principal
from .deps import get_runtime, require

router = APIRouter(prefix="/api/v1/devices", tags=["devices"])


@router.get("")
def list_devices(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("devices.read"))):
    return rt.devices.known()


class DeviceUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=60)
    room: str | None = Field(None, max_length=60)
    approved: bool | None = None


@router.patch("/{device_id}")
def update_device(device_id: str, body: DeviceUpdate, rt: JarvisRuntime = Depends(get_runtime),
                  p: Principal = Depends(require("devices.manage"))):
    if not rt.db.query_one("SELECT id FROM devices WHERE id = ?", (device_id,)):
        raise HTTPException(404, "no such device")
    rt.devices.rename(device_id, body.name, body.room)
    if body.approved is not None:
        rt.devices.approve(device_id, body.approved)
    rt.audit.record(p.username, "device.update", device_id, "ok", body.model_dump(exclude_none=True))
    return {"ok": True}


@router.delete("/{device_id}")
async def forget_device(device_id: str, rt: JarvisRuntime = Depends(get_runtime),
                        p: Principal = Depends(require("devices.manage"))):
    await rt.devices.forget(device_id)
    rt.audit.record(p.username, "device.forget", device_id, "ok")
    return {"ok": True}


@router.post("/{device_id}/identify")
async def identify(device_id: str, rt: JarvisRuntime = Depends(get_runtime),
                   _: Principal = Depends(require("devices.manage"))):
    dev = rt.devices.get(device_id)
    if dev is None:
        raise HTTPException(404, "device not connected")
    await dev.identify()
    pipe = rt.devices.pipeline(device_id)
    if pipe:
        await pipe.play_cue("notification")
    return {"ok": True}


class AnnounceBody(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    device_id: str | None = None


@router.post("/announce")
async def announce(body: AnnounceBody, rt: JarvisRuntime = Depends(get_runtime),
                   p: Principal = Depends(require("devices.manage"))):
    n = await rt.devices.announce(body.text, body.device_id)
    rt.audit.record(p.username, "device.announce", body.device_id or "all", "ok")
    return {"devices": n}


# ---------------------------------------------------------------------------- simulator
@router.post("/simulator/attach")
async def attach_simulator(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("devices.manage"))):
    """Attach a software device so the assistant can be exercised without hardware."""
    if rt.devices.get("simulator") is None:
        await rt.devices.attach(SimulatedDevice())
    return rt.devices.get("simulator").info()


@router.get("/simulator")
def simulator_state(rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("devices.read"))):
    dev = rt.devices.get("simulator")
    if dev is None:
        raise HTTPException(404, "simulator not attached")
    pipe = rt.devices.pipeline("simulator")
    return dev.info() | {"led_history": dev.led_history[-30:], "audio_log": dev.audio_log[-30:],
                         "voice": pipe.info() if pipe else None}


class ButtonBody(BaseModel):
    button: str = Field(pattern="^(action|volume_up|volume_down|mute)$")


@router.post("/simulator/button")
async def simulator_button(body: ButtonBody, rt: JarvisRuntime = Depends(get_runtime),
                           _: Principal = Depends(require("devices.manage"))):
    dev = rt.devices.get("simulator")
    if dev is None:
        raise HTTPException(404, "simulator not attached")
    await dev.press(body.button)
    return dev.info()
