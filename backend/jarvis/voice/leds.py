"""LED ring states -> device-neutral animation descriptions.

The Echo Dot's 12-LED ring is driven by the EchoMuse daemon's ``led_anim`` command (patterns
off/solid/spin/rotate/pulse/meter). Other devices map the same descriptions to whatever they
have (the native agent prints them or drives a NeoPixel ring; the simulator records them).
"""

from __future__ import annotations

from dataclasses import dataclass

# Short text for devices with a display ("display" capability), by LED state. Others show nothing.
STATUS_TEXT = {"processing": "Thinking…"}

STATES = ("standby", "wake", "listening", "processing", "speaking", "music", "notification", "alarm", "success",
          "error", "muted", "updating", "training", "offline")


@dataclass
class LedAnimation:
    state: str
    pattern: str            # off | solid | spin | rotate | pulse | meter (follows speaker level) | progress
    colours: list[tuple[int, int, int]]
    period_ms: int = 1000
    ttl_seconds: int = 0    # 0 = until replaced
    progress: float | None = None  # 0..1 for the progress pattern

    def to_echomuse(self, listening: bool = False) -> dict:
        if self.pattern == "progress":
            # EchoMuse has no progress animation: light N of the 12 LEDs individually.
            lit = round(max(0.0, min(1.0, self.progress or 0.0)) * 12)
            r, g, b = self.colours[0]
            return {"type": "leds", "listening": listening,
                    "leds": [{"id": i, "r": r if i < lit else 0, "g": g if i < lit else 0, "b": b if i < lit else 0}
                             for i in range(12)]}
        anim: dict = {"pattern": self.pattern, "colors": [list(c) for c in self.colours], "periodMs": self.period_ms,
                      "listening": listening}
        if self.ttl_seconds:
            anim["ttlSec"] = self.ttl_seconds
        return {"type": "led_anim", "anim": anim}


def hex_to_rgb(value: str, brightness: float = 1.0) -> tuple[int, int, int]:
    v = value.lstrip("#")
    r, g, b = int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)
    return (int(r * brightness), int(g * brightness), int(b * brightness))


def animation_for(state: str, colours: dict[str, str], brightness: float = 0.7,
                  progress: float | None = None, music_animation: bool = False) -> LedAnimation:
    c = lambda name, default: hex_to_rgb(colours.get(name, default), brightness)  # noqa: E731
    if state == "standby":
        return LedAnimation(state, "off", [(0, 0, 0)])
    if state == "wake":
        return LedAnimation(state, "solid", [c("wake", "#0050ff")], ttl_seconds=8)
    if state == "listening":
        return LedAnimation(state, "spin", [c("listening", "#00e5ff"), c("wake", "#0050ff")], period_ms=900)
    if state == "processing":  # "Thinking…": a purple pulse
        return LedAnimation(state, "pulse", [c("processing", "#a020f0")], period_ms=700)
    if state == "speaking":
        return LedAnimation(state, "rotate", [c("speaking", "#00e5ff"), c("wake", "#0050ff")], period_ms=1400)
    if state == "music":
        # "meter" makes brightness follow the music on EchoMuse; otherwise a slow dim pulse
        return LedAnimation(state, "meter" if music_animation else "pulse", [c("music", "#103050")], period_ms=3000)
    if state == "notification":
        return LedAnimation(state, "pulse", [c("notification", "#ffc400")], period_ms=1500)
    if state == "alarm":
        return LedAnimation(state, "pulse", [c("notification", "#ffc400")], period_ms=600)
    if state == "success":
        return LedAnimation(state, "solid", [c("success", "#00c853")], ttl_seconds=2)
    if state == "error":
        return LedAnimation(state, "solid", [c("error", "#ff1744")], ttl_seconds=3)
    if state == "muted":
        return LedAnimation(state, "solid", [c("muted", "#ff0000")])
    if state == "updating":
        return LedAnimation(state, "progress", [c("updating", "#7c4dff")], progress=progress or 0.0)
    if state == "training":
        return LedAnimation(state, "pulse", [c("training", "#c8d2ff")], period_ms=1800)  # soft white: purple is thinking
    if state == "offline":
        return LedAnimation(state, "pulse", [c("offline", "#ffab00")], period_ms=2500)
    raise ValueError(f"unknown LED state {state}")
