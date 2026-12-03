"""Temporary conversations and explicit memories.

Conversations live only in memory and expire after ``conversation.timeout_seconds`` of
inactivity (default two minutes) or ``max_turns`` exchanges. Nothing is written to disk unless
the user explicitly asks JARVIS to remember something; those memories go to the ``memories``
table where the owner can list, export and delete them.
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from .db import Database, iso, utcnow

# Memories are shared by the household and sent to Claude as context, so JARVIS refuses to keep
# passwords, PINs or card details. (It never asks for them either.)
SECRET_MEMORY_REPLY = ("I won't remember passwords, PINs or card details: memories are shared with the household "
                       "and sent to Claude. Keep those in a password manager.")
_SECRET_WORDS = re.compile(
    r"\b(?:pass ?words?|pass ?codes?|pass ?phrases?|security codes?|cvv|cvc|account numbers?|sort codes?|"
    r"pin (?:numbers?|codes?)|log ?in details|credentials)\b.{0,40}?(?:\bis\b|\bare\b|:|=)", re.IGNORECASE)
_PIN = re.compile(r"\bpin\s*(?:is|:|=)\s*\d", re.IGNORECASE)
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")


class SecretMemory(ValueError):
    """Refused: the text looks like a password, PIN or card number."""


def looks_like_a_secret(text: str) -> bool:
    return bool(_SECRET_WORDS.search(text) or _PIN.search(text) or _CARD.search(text))


@dataclass
class Turn:
    role: str  # "user" | "assistant"
    text: str
    ts: float = field(default_factory=time.time)
    model: str | None = None


@dataclass
class Conversation:
    key: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    turns: list[Turn] = field(default_factory=list)
    created: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)
    model_override: str | None = None  # family chosen "from now on" for this conversation
    pending: dict[str, Any] | None = None  # e.g. a confirmation the assistant is waiting for
    last_response: str | None = None

    def add(self, role: str, text: str, model: str | None = None) -> None:
        self.turns.append(Turn(role, text, model=model))
        self.last_active = time.time()

    def history(self, max_turns: int) -> list[dict[str, str]]:
        """Plain-text message history for the Claude API (user/assistant alternation enforced)."""
        msgs: list[dict[str, str]] = []
        for t in self.turns[-max_turns * 2:]:
            if msgs and msgs[-1]["role"] == t.role:
                msgs[-1]["content"] += "\n" + t.text
            else:
                msgs.append({"role": t.role, "content": t.text})
        while msgs and msgs[0]["role"] != "user":
            msgs.pop(0)
        return msgs

    def last_user_text(self) -> str | None:
        for t in reversed(self.turns):
            if t.role == "user":
                return t.text
        return None

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "key": self.key, "turns": [{"role": t.role, "text": t.text, "ts": t.ts,
                                                             "model": t.model} for t in self.turns],
                "created": self.created, "last_active": self.last_active, "model_override": self.model_override}


class ConversationManager:
    def __init__(self, db: Database, config_getter):
        self.db = db
        self._config = config_getter
        self._conversations: dict[str, Conversation] = {}

    @property
    def timeout(self) -> float:
        return float(self._config().conversation.timeout_seconds)

    @property
    def max_turns(self) -> int:
        return self._config().conversation.max_turns

    def _expired(self, c: Conversation) -> bool:
        return time.time() - c.last_active > self.timeout

    def get(self, key: str) -> Conversation:
        c = self._conversations.get(key)
        if c is None or self._expired(c) or len(c.turns) >= self.max_turns * 2:
            last = c.last_response if c and not self._expired(c) else None
            c = Conversation(key)
            c.last_response = last
            self._conversations[key] = c
        return c

    def peek(self, key: str) -> Conversation | None:
        c = self._conversations.get(key)
        return None if c is None or self._expired(c) else c

    def forget(self, key: str) -> bool:
        return self._conversations.pop(key, None) is not None

    def forget_all(self) -> int:
        n = len(self._conversations)
        self._conversations.clear()
        return n

    def active(self) -> list[Conversation]:
        self.purge()
        return list(self._conversations.values())

    def purge(self) -> None:
        for k in [k for k, c in self._conversations.items() if self._expired(c)]:
            del self._conversations[k]

    # ------------------------------------------------------------------ memories (explicit only)
    def remember(self, text: str, source: str = "voice", user_id: int | None = None) -> int:
        text = text.strip()
        if not text:
            raise ValueError("nothing to remember")
        if looks_like_a_secret(text):
            raise SecretMemory(SECRET_MEMORY_REPLY)
        return self.db.insert("memories", {"ts": utcnow(), "text": text[:1000], "source": source, "user_id": user_id})

    def memories(self, limit: int = 100) -> list[dict[str, Any]]:
        return self.db.query("SELECT id, ts, text, source, user_id FROM memories ORDER BY id DESC LIMIT ?", (limit,))

    def forget_memory(self, memory_id: int) -> bool:
        return self.db.execute("DELETE FROM memories WHERE id = ?", (memory_id,)).rowcount > 0

    def clear_memories(self) -> int:
        return self.db.execute("DELETE FROM memories").rowcount

    def status_summary(self) -> dict[str, Any]:
        return {"active_conversations": len(self.active()), "memories": self.db.scalar("SELECT COUNT(*) FROM memories"),
                "timeout_seconds": self.timeout, "updated": iso(utcnow())}
