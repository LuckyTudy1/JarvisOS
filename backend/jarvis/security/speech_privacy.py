"""Who may read what was said to JARVIS and what it said back.

Transcripts and spoken replies can contain private things: a calendar or email summary read
aloud, a reminder's wording, a question someone asked. Only owners and admins, who run the
system, see that text in the live event stream, the event history, voice status and the device
list. Everyone else sees that something was said, not what.
"""

from __future__ import annotations

from typing import Any

from .auth import Principal

HIDDEN = "(hidden)"
# event topic -> fields holding speech text
SPEECH_EVENT_FIELDS: dict[str, tuple[str, ...]] = {
    "voice.transcript": ("text",),
    "voice.say": ("text",),
}


def sees_speech(principal: Principal) -> bool:
    return principal.role in ("owner", "admin")


def hide_example_speech(example: dict[str, Any]) -> dict[str, Any]:
    """A voice training example with what was recognised and confirmed hidden."""
    return {**example, **{k: HIDDEN for k in ("recognised", "confirmed") if example.get(k)}}


def hide_event_speech(event: dict[str, Any]) -> dict[str, Any]:
    fields = SPEECH_EVENT_FIELDS.get(event.get("topic", ""))
    data = event.get("data")
    if not fields or not isinstance(data, dict):
        return event
    return {**event, "data": {k: (HIDDEN if k in fields and v else v) for k, v in data.items()}}


def hide_voice_info(info: dict[str, Any] | None) -> dict[str, Any] | None:
    if info and info.get("last_transcript"):
        return {**info, "last_transcript": HIDDEN}
    return info
