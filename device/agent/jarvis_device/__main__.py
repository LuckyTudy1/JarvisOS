"""``jarvis-device`` command line."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import socket
import sys
import uuid
from pathlib import Path

from .agent import AgentConfig, DeviceAgent
from .audio import list_devices, sound_device

# A service sets JARVIS_DEVICE_DIR (systemd StateDirectory); interactive use keeps it in ~/.config.
STATE_DIR = Path(os.environ.get("JARVIS_DEVICE_DIR") or Path.home() / ".config" / "jarvis-device")
ID_FILE = STATE_DIR / "device_id"
KEYS = {"": "action", "a": "action", "+": "volume_up", "=": "volume_up", "-": "volume_down", "m": "mute"}


def stable_device_id() -> str:
    if ID_FILE.exists():
        return ID_FILE.read_text().strip()
    ID_FILE.parent.mkdir(parents=True, exist_ok=True)
    did = f"agent-{socket.gethostname().split('.')[0].lower()[:20]}-{uuid.uuid4().hex[:6]}"
    ID_FILE.write_text(did)
    return did


def discover(timeout: float = 5.0) -> str | None:
    """Find JARVIS via mDNS (_emcontroller._tcp)."""
    try:
        from zeroconf import ServiceBrowser, Zeroconf
    except ImportError:
        return None
    found: list[str] = []
    zc = Zeroconf()

    class Listener:
        def add_service(self, zc_, type_, name):
            info = zc_.get_service_info(type_, name, 2000)
            if info and info.parsed_addresses():
                scheme = "wss" if (info.properties or {}).get(b"tls") == b"1" else "ws"
                found.append(f"{scheme}://{info.parsed_addresses()[0]}:{info.port}")

        def update_service(self, *a):
            pass

        def remove_service(self, *a):
            pass

    ServiceBrowser(zc, "_emcontroller._tcp.local.", Listener())
    import time

    end = time.time() + timeout
    while not found and time.time() < end:
        time.sleep(0.2)
    zc.close()
    return found[0] if found else None


def local_jarvis(port: int = 8780, timeout: float = 1.0) -> str | None:
    """JARVIS on this same computer, for when mDNS finds nothing (a firewall, or no multicast)."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return f"ws://127.0.0.1:{port}"
    except OSError:
        return None


async def keyboard(agent: DeviceAgent) -> None:  # pragma: no cover - interactive
    """Keys typed in a terminal act as the device's buttons. Only used when stdin is a terminal:
    under systemd stdin is /dev/null, and reading it must not stop the agent."""
    loop = asyncio.get_running_loop()
    print("Keys: Enter = action button, + / - = volume, m = mute, q = quit")
    while True:
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if line == "":  # end of input: no more keys, but keep running
            return
        key = line.strip().lower()
        if key == "q":
            raise SystemExit(0)
        if key in KEYS:
            await agent.press(KEYS[key])


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - interactive
    p = argparse.ArgumentParser(prog="jarvis-device", description="Use this computer as a JARVIS microphone/speaker")
    p.add_argument("--controller", help="ws://host:port of JARVIS, or wss:// with HTTPS (default: discover with mDNS)")
    p.add_argument("--cafile", help="with wss://: the certificate JARVIS uses, if it isn't trusted system-wide")
    p.add_argument("--name", default=socket.gethostname().split(".")[0], help="name shown in the Control Centre")
    p.add_argument("--device-id", help="stable device id (default: generated once and stored)")
    p.add_argument("--token-file", type=Path, help="file holding the token issued in the Control Centre")
    p.add_argument("--no-mic", action="store_true")
    p.add_argument("--no-speaker", action="store_true")
    p.add_argument("--input-device", type=sound_device,
                   help="microphone: a number from --list-devices, or part of its name (default: the system's)")
    p.add_argument("--output-device", type=sound_device,
                   help="speaker: a number from --list-devices, or part of its name (default: the system's)")
    p.add_argument("--list-devices", action="store_true", help="list this computer's microphones and speakers, then stop")
    p.add_argument("--null-audio", action="store_true", help="no audio hardware (testing)")
    p.add_argument("--mic-wav", type=Path, help="with --null-audio: 16 kHz mono WAV used as microphone input")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")

    if args.list_devices:
        try:
            print(list_devices())
        except ImportError:
            print("Listing sound devices needs the sounddevice package: pip install 'jarvis-os[device-audio]'")
            return 1
        return 0

    controller = args.controller or discover() or local_jarvis()
    if not controller:
        print("Could not find JARVIS on the network. Pass --controller ws://<jarvis-host>:8780")
        return 2
    # A missing token file is normal before the device has been approved and issued one.
    token = args.token_file.read_text().strip() if args.token_file and args.token_file.exists() else None
    cfg = AgentConfig(controller=controller, device_id=args.device_id or stable_device_id(), name=args.name,
                      token=token, mic=not args.no_mic, speaker=not args.no_speaker, cafile=args.cafile)
    if args.null_audio:
        from .audio import NullAudio

        audio = NullAudio(args.mic_wav)
    else:
        from .audio import SoundDeviceAudio

        audio = SoundDeviceAudio(args.input_device, args.output_device, cfg.mic, cfg.speaker)
    agent = DeviceAgent(cfg, audio)
    print(f"Connecting to {controller} as {cfg.device_id} ...")

    async def amain():
        kb = asyncio.create_task(keyboard(agent)) if sys.stdin is not None and sys.stdin.isatty() else None
        try:
            await agent.run_forever()
        finally:
            if kb is not None:
                kb.cancel()

    try:
        asyncio.run(amain())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
