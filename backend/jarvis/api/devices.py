"""Device registry and the software simulator."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..devices.simulated import SimulatedDevice
from ..runtime import JarvisRuntime
from ..security.auth import Principal
from ..security.speech_privacy import hide_voice_info, sees_speech
from .deps import get_runtime, require, require_reauth

router = APIRouter(prefix="/api/v1/devices", tags=["devices"])


@router.get("")
def list_devices(rt: JarvisRuntime = Depends(get_runtime), principal: Principal = Depends(require("devices.read"))):
    rows = rt.devices.known()
    if not sees_speech(principal):
        for r in rows:
            r["voice"] = hide_voice_info(r.get("voice"))
    return rows


class DeviceUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=60)
    room: str | None = Field(None, max_length=60)
    approved: bool | None = None
    # this device's wake-word sensitivity; send null to go back to the default
    wake_threshold: float | None = Field(None, ge=0.05, le=0.99)
    password: str | None = None  # approving a device needs a fresh password or PIN
    pin: str | None = None


@router.patch("/{device_id}")
async def update_device(device_id: str, body: DeviceUpdate, rt: JarvisRuntime = Depends(get_runtime),
                        p: Principal = Depends(require("devices.manage"))):
    if not rt.db.query_one("SELECT id FROM devices WHERE id = ?", (device_id,)):
        raise HTTPException(404, "no such device")
    if body.approved:
        # An approved device's microphone feeds JARVIS and its speaker plays answers, so letting one
        # in is confirmed like any other permission change. Revoking needs no confirmation.
        require_reauth(rt, p, body.password, body.pin)
    rt.devices.rename(device_id, body.name, body.room)
    if "wake_threshold" in body.model_fields_set:
        await rt.devices.set_wake_threshold(device_id, body.wake_threshold)
    if body.approved is not None:
        rt.devices.approve(device_id, body.approved)
    rt.audit.record(p.username, "device.update", device_id, "ok",
                    body.model_dump(exclude_none=True, exclude={"password", "pin"}))
    return {"ok": True}


@router.delete("/{device_id}")
async def forget_device(device_id: str, rt: JarvisRuntime = Depends(get_runtime),
                        p: Principal = Depends(require("devices.manage"))):
    await rt.devices.forget(device_id)
    rt.audit.record(p.username, "device.forget", device_id, "ok")
    return {"ok": True}


@router.post("/{device_id}/token")
def issue_token(device_id: str, rt: JarvisRuntime = Depends(get_runtime),
                p: Principal = Depends(require("devices.manage"))):
    """Issue a per-device Echo Link token. It is shown once; only its hash is kept.

    Install it in the EchoMuse daemon's credential file on the device, or in the file
    ``jarvis-device --token-file`` reads (``/var/lib/jarvis-device/token`` when installed). After the device has presented it once, it can no longer
    connect without it.
    """
    hub = getattr(rt, "echolink", None)
    if hub is None:
        raise HTTPException(503, "Echo Link is not available")
    try:
        token = hub.issue_token(device_id)
    except KeyError:
        raise HTTPException(404, "no such device") from None
    rt.audit.record(p.username, "device.token_issued", device_id, "ok")
    return {"device_id": device_id, "token": token,
            "note": "Shown once. Store it on the device; JARVIS keeps only a hash."}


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
def simulator_state(rt: JarvisRuntime = Depends(get_runtime), principal: Principal = Depends(require("devices.read"))):
    dev = rt.devices.get("simulator")
    if dev is None:
        return {"attached": False}  # a normal state, polled by the dashboard: not an error
    pipe = rt.devices.pipeline("simulator")
    return dev.info() | {"attached": True, "led_history": dev.led_history[-30:], "audio_log": dev.audio_log[-30:],
                         "voice": (pipe.info() if sees_speech(principal) else hide_voice_info(pipe.info())) if pipe else None}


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
