"""Skill framework: a skill handles one or more intents and returns a Reply."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from collections.abc import Awaitable, Callable

if TYPE_CHECKING:  # pragma: no cover
    from ..conversation import Conversation
    from ..nlu.parser import Intent
    from ..security.auth import Principal


@dataclass
class Reply:
    speech: str
    intent: str | None = None
    action: str | None = None          # side-channel for the voice pipeline (e.g. training.start)
    data: dict[str, Any] = field(default_factory=dict)
    expect_follow_up: bool = False
    error: bool = False
    level: int = 1                     # routing level that produced the answer
    model: str | None = None
    streamed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"speech": self.speech, "intent": self.intent, "action": self.action, "data": self.data,
                "expect_follow_up": self.expect_follow_up, "error": self.error, "level": self.level,
                "model": self.model}


@dataclass
class SkillContext:
    rt: Any
    intent: "Intent"
    text: str
    principal: "Principal"
    conversation: "Conversation"
    device_id: str | None
    source: str                        # voice | text | api | routine
    on_text: Callable[[str], Awaitable[None] | None] | None = None

    @property
    def slots(self) -> dict[str, Any]:
        return self.intent.slots

    @property
    def tz(self):
        from zoneinfo import ZoneInfo

        return ZoneInfo(self.rt.config.general.timezone)

    def now(self):
        from datetime import datetime

        return datetime.now(self.tz)


Handler = Callable[[SkillContext], Awaitable[Reply]]


@dataclass
class SkillEntry:
    intent: str
    handler: Handler
    permission: str
    source: str = "core"


REGISTRY: dict[str, SkillEntry] = {}


def skill(*intents: str, permission: str = "voice.use"):
    def deco(fn: Handler) -> Handler:
        for name in intents:
            REGISTRY[name] = SkillEntry(name, fn, permission)
        return fn
    return deco


def load_builtin_skills() -> dict[str, SkillEntry]:
    from . import assistant_control, core, home, info, media, scheduling  # noqa: F401 - registration side effects

    return REGISTRY
