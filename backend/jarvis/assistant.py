"""The assistant: text in, reply out.

    text -> pending dialogue (slot filling / confirmations)
         -> Level 1: deterministic intent parser + local skill   (no network, no Claude)
         -> Level 2-4: Claude, only for what the parser cannot handle or when asked
         -> honest fallback when Claude is unavailable

Used identically by the voice pipeline, the Control Centre, the CLI and routines.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any
from zoneinfo import ZoneInfo

from .ai.local import LocalModelError
from .ai.local import classify as classify_question
from .ai.providers.base import ProviderError
from .ai.service import AIUnavailable
from .db import utcnow
from .nlu.numbers import parse_duration, parse_time
from .nlu.parser import Intent, IntentParser, normalise
from .security.auth import SYSTEM, Principal
from .integrations.search import SearchError
from .skills.base import Reply, SkillContext, load_builtin_skills

# Questions that a reference look-up can answer when Claude isn't available.
_FACT_QUESTION = re.compile(r"^(?:who (?:is|was|were|are)|what (?:is|was|are|were)(?: an?| the)?|"
                            r"tell me about|where is) (?P<topic>[a-z0-9][a-z0-9 '.-]*?)$")
_PERSONAL = re.compile(r"\b(?:my|me|i|our|we|your|you|it|this|that|today|tomorrow|tonight|now)\b")

log = logging.getLogger("jarvis.assistant")

YES_WORDS = {"yes", "yeah", "yep", "yes please", "correct", "do it", "go ahead", "confirm", "sure", "ok", "okay"}
NO_WORDS = {"no", "nope", "no thanks", "cancel", "don't", "do not", "stop", "never mind", "nevermind"}


class Assistant:
    def __init__(self, rt):
        self.rt = rt
        self.parser = IntentParser(lambda: self._now())
        self.skills = load_builtin_skills()

    def _now(self):
        from datetime import datetime

        return datetime.now(ZoneInfo(self.rt.config.general.timezone))

    # ------------------------------------------------------------------ entry point
    async def handle(self, text: str, *, device_id: str | None = None, principal: Principal = SYSTEM,
                     source: str = "text", on_text=None, conversation_key: str | None = None) -> Reply:
        started = time.monotonic()
        text = (text or "").strip()[:2000]
        key = conversation_key or device_id or f"user:{principal.username}"
        conv = self.rt.conversations.get(key)
        if not principal.can("voice.use"):
            return Reply("You don't have permission to use the assistant.", error=True)
        reply = await self._pending(text, conv, principal, device_id, source, on_text)
        if reply is None:
            intent = self.parser.parse(text)
            reply = await self._dispatch(intent, text, conv, principal, device_id, source, on_text)
        if reply.speech and reply.intent not in ("control.repeat",):
            conv.last_response = reply.speech
        if text:
            conv.add("user", text)
        if reply.speech:
            conv.add("assistant", reply.speech, reply.model)
        ms = int((time.monotonic() - started) * 1000)
        reply.data.setdefault("latency_ms", ms)
        self._record(text, reply, device_id, principal, source)
        return reply

    # ------------------------------------------------------------------ dispatch
    async def _dispatch(self, intent: Intent | None, text: str, conv, principal: Principal, device_id: str | None,
                        source: str, on_text) -> Reply:
        if intent is None:
            ctx = SkillContext(self.rt, Intent("ai.ask", {}, text), text, principal, conv, device_id, source, on_text)
            if conv.model_override:
                return await self.ask_ai(ctx, text, family=conv.model_override)
            return await self.ask_ai(ctx, text)
        entry = self.skills.get(intent.name)
        if entry is None:
            plugin = getattr(self.rt, "plugins", None)
            if plugin is not None and intent.source != "core":
                ctx = SkillContext(self.rt, intent, text, principal, conv, device_id, source, on_text)
                res = await plugin.handle_intent(ctx)
                if res is not None:
                    res.intent = intent.name
                    return res
            return Reply("Sorry, I can't do that yet.", intent=intent.name)
        if not principal.can(entry.permission):
            if entry.permission in ("calendar.read", "email.read") and principal.kind == "voice":
                return Reply("For privacy, I don't read calendar or email details aloud to anyone who asks. The owner "
                             "can allow it in the Control Centre, or you can check there.", intent=intent.name)
            return Reply("Sorry, you're not allowed to do that.", intent=intent.name, error=True)
        ctx = SkillContext(self.rt, intent, text, principal, conv, device_id, source, on_text)
        try:
            reply = await entry.handler(ctx)
        except Exception:  # noqa: BLE001 - a failing skill must not crash the assistant
            log.exception("skill %s failed", intent.name)
            reply = Reply("Sorry, something went wrong doing that.", error=True)
        reply.intent = reply.intent or intent.name
        return reply

    # ------------------------------------------------------------------ dialogue state
    async def _pending(self, text: str, conv, principal, device_id, source, on_text) -> Reply | None:
        pending = conv.pending
        if not pending:
            return None
        norm = normalise(text)
        conv.pending = None
        kind = pending.get("type")
        if kind == "confirm":
            if norm in YES_WORDS or norm.startswith("yes"):
                return await self._confirmed(pending, conv, principal, device_id, source)
            if norm in NO_WORDS or norm.startswith("no"):
                return Reply("Okay, I won't.", intent="confirm.no")
            return None  # not an answer: treat as a new request
        if kind == "ai_next":
            if norm in NO_WORDS:
                return Reply("Okay.", intent="control.cancel")
            ctx = SkillContext(self.rt, Intent("ai.ask", {}, text), text, principal, conv, device_id, source, on_text)
            return await self.ask_ai(ctx, text, family=pending.get("family"), deep=pending.get("deep", False))
        if kind == "slot":
            if norm in NO_WORDS:
                return Reply("Okay.", intent="control.cancel")
            intent_name = pending["intent"]
            slots: dict[str, Any] = {k: v for k, v in pending.items() if k not in ("type", "intent", "slot")}
            slot = pending["slot"]
            now = self._now()
            if slot == "when":
                prefer = "morning" if intent_name == "alarm.set" else "next"
                ts = parse_time(text if any(c.isdigit() for c in text) or " " in text else f"at {text}", now, prefer)
                if ts is None:
                    ts = parse_time(f"at {norm}", now, prefer)
                if ts is None and intent_name == "reminder.set":
                    secs = parse_duration(norm)
                    if secs:
                        from datetime import timedelta

                        ts_when = now + timedelta(seconds=secs)
                        slots["when"] = ts_when
                if ts is not None:
                    slots["when"] = ts.when
                if "when" not in slots:
                    if intent_name == "alarm.cancel":
                        return None
                    conv.pending = pending
                    return Reply("Sorry, what time?", expect_follow_up=True, intent=intent_name)
            elif slot == "name":
                words = [w for w in norm.split() if w not in ("the", "my", "one", "timer", "please", "a", "an")]
                slots["name"] = " ".join(words) or norm
            elif slot == "fact":
                slots["fact"] = text.strip()
            return await self._dispatch(Intent(intent_name, slots, text), text, conv, principal, device_id, source,
                                        on_text)
        return None

    async def _confirmed(self, pending: dict, conv, principal, device_id, source) -> Reply:
        action = pending.get("action")
        ctx = SkillContext(self.rt, Intent("confirm.yes", {}, "yes"), "yes", principal, conv, device_id, source)
        if action == "model.set_default":
            from .skills.assistant_control import apply_default_model

            return await apply_default_model(ctx, pending["family"])
        if action == "memory.clear":
            n = self.rt.conversations.clear_memories()
            self.rt.audit.record(principal.username, "memory.clear", None, "ok", {"count": n, "via": source})
            return Reply(f"Done. I've deleted {n} saved item{'s' if n != 1 else ''}.")
        return Reply("Okay.")

    # ------------------------------------------------------------------ Claude
    async def ask_ai(self, ctx: SkillContext, question: str, family: str | None = None, deep: bool = False) -> Reply:
        """A question the built-in skills can't answer.

        Basic questions go to the local AI model on this computer. Big jobs (essays, plans, code),
        and anything the person explicitly asks Claude for ("use Sonnet for this", "think hard
        about…"), go to Claude if it is connected. See ADR-0008.
        """
        ai = self.rt.ai
        local = self.rt.local_ai
        can_ask = ctx.principal.can("ai.use")
        kind, why = classify_question(question)
        asked_for_claude = family is not None or deep
        local_ok, local_reason = local.available()
        ok, reason = ai.available()
        local_error = None
        if can_ask and local_ok and not asked_for_claude and (kind == "basic" or not ok):
            if kind == "basic" or self.rt.config.ai.local.answer_big_questions:
                reply, local_error = await self._ask_local(ctx, question, big=kind == "big")
                if reply is not None:
                    return reply
            else:
                return Reply("That's a bigger job than my local AI model can do well, and Claude isn't connected. "
                             "Try asking it as a shorter question.", intent="ai.ask",
                             data={"question_kind": kind, "why": why, "ai_unavailable": reason})
        if not ok or not can_ask:
            found = await self._look_up_instead(question)
            if found is not None:
                return found
            if not can_ask:
                return Reply("Sorry, you're not allowed to ask me questions like that.", error=True, intent="ai.ask")
            if asked_for_claude:
                return Reply("Claude isn't available. " + reason, intent="ai.ask", data={"ai_unavailable": reason})
            if local_error:  # the local model was tried and failed: say why, not that Claude is missing
                return Reply(local_error, error=True, intent="ai.local", data={"ai_unavailable": reason})
            return Reply("I can't answer that with my built-in skills, and Claude isn't available. " + reason,
                         intent="ai.ask", data={"ai_unavailable": reason, "local_ai": local_reason})
        history = ctx.conversation.history(self.rt.config.conversation.max_turns)
        try:
            resp, route = await ai.ask(question, history=history, family=family, deep=deep, principal=ctx.principal,
                                       voice=ctx.source == "voice", on_text=ctx.on_text)
        except AIUnavailable as exc:
            return Reply(str(exc), intent="ai.ask")
        except ProviderError as exc:
            return Reply(str(exc), error=True, intent="ai.ask", data={"error_kind": exc.kind})
        text = resp.text.strip()
        if resp.refused:
            text = text or "Sorry, I can't help with that."
        elif not text:
            text = "Sorry, I didn't get an answer to that."
        if resp.truncated:
            text += " I've had to cut that short."
        return Reply(text, intent="ai.ask", level=route.level, model=resp.model,
                     data={"route": route.to_dict(), "tokens": {"input": resp.input_tokens, "output": resp.output_tokens},
                           "refused": resp.refused, "tools": resp.tool_calls})

    async def _ask_local(self, ctx: SkillContext, question: str, big: bool = False) -> tuple[Reply | None, str | None]:
        """Answer with the local model: (reply, None), or (None, a spoken error) if it failed, so the
        caller can try Claude instead."""
        history = ctx.conversation.history(self.rt.config.conversation.max_turns)
        speaker = ctx.principal.username if ctx.principal.kind == "user" else None
        try:
            ans = await self.rt.local_ai.answer(question, history=history, voice=ctx.source == "voice",
                                                speaker=speaker, on_text=ctx.on_text)
        except LocalModelError as exc:
            log.warning("local AI couldn't answer: %s", exc)
            return None, str(exc)
        text = ans.text or "Sorry, I don't have an answer to that."
        if big:
            text = "That's a big question for my local model, so treat this as a rough answer. " + text
        data = {"local_model": ans.model, "latency_ms": ans.latency_ms, "first_words_ms": ans.first_words_ms,
                "tokens": {"input": ans.prompt_tokens, "output": ans.answer_tokens}, "truncated": ans.truncated}
        if ans.reference:
            data["reference"] = ans.reference
            data["attribution"] = f"read {ans.reference.get('source') or 'Wikipedia'}: {ans.reference.get('title')}"
        return Reply(text, intent="ai.local", level=1, model=ans.model, data=data), None

    async def _look_up_instead(self, question: str) -> Reply | None:
        """Without Claude, a plain "who was / what is" question is looked up (Wikipedia, then
        DuckDuckGo), and the answer says where it came from. Anything else still needs Claude."""
        m = _FACT_QUESTION.match(normalise(question))
        if not m or not self.rt.config.integrations.search_enabled:
            return None
        topic = m.group("topic").strip()
        if len(topic.split()) > 6 or _PERSONAL.search(topic):
            return None
        try:
            res = await self.rt.search.lookup(topic)
        except SearchError:
            return None
        if not res.get("found"):
            return None
        return Reply(res["speech"], intent="search.query",
                     data={"fallback": "claude_unavailable", **{k: res.get(k) for k in ("title", "url", "source")}})

    # ------------------------------------------------------------------ research tasks
    def start_research(self, topic: str, principal: Principal, device_id: str | None) -> str:
        rt = self.rt

        async def body(task) -> dict[str, Any]:
            await task.progress(0.1, "Searching Wikipedia")
            found = await rt.search.lookup(topic)
            sources = [found] if found.get("found") else []
            ok, _ = rt.ai.available()
            if not ok:
                await task.progress(1.0, "Done (Claude unavailable: Wikipedia summary only)")
                summary = found["speech"] if sources else f"I couldn't find anything about {topic}."
                return {"summary": summary, "sources": sources, "model": None}
            await task.progress(0.4, "Asking Claude to write a summary")
            material = ""
            if sources:
                from .ai.tools import wrap_untrusted

                material = "\n\n" + wrap_untrusted("wikipedia", found.get("extract", ""))
            resp, route = await rt.ai.ask(
                f"Research task: give a concise, well-organised briefing on: {topic}. Use the reference material if "
                f"it is relevant, say where facts come from, and say plainly what you are unsure of.{material}",
                principal=principal, voice=False)
            await task.progress(1.0, "Done")
            return {"summary": resp.text, "sources": sources, "model": resp.model}

        task_id = rt.tasks.submit("research", f"Research: {topic}", body, created_by=principal.username)

        async def announce(event) -> None:
            if event.data.get("id") != task_id or event.data.get("status") not in ("completed", "failed"):
                return
            unsubscribe()
            msg = f"Your research on {topic} is ready in the Control Centre." if event.data["status"] == "completed" \
                else f"Sorry, the research on {topic} failed."
            await rt.devices.announce(msg, device_id)

        unsubscribe = rt.events.subscribe("task.updated", announce)
        return task_id

    # ------------------------------------------------------------------ activity log
    def _record(self, text: str, reply: Reply, device_id: str | None, principal: Principal, source: str) -> None:
        cfg = self.rt.config
        self.rt.events.publish_nowait("assistant.reply", {"device_id": device_id, "source": source,
                                                          "intent": reply.intent, "level": reply.level,
                                                          "model": reply.model, "error": reply.error})
        if not cfg.privacy.record_activity:
            return
        summary = f"[{source}] {reply.intent or 'unknown'}" + (f" via {reply.model}" if reply.model else "")
        self.rt.db.insert("activity", {"ts": utcnow(), "kind": "assistant", "summary": summary, "device_id": device_id})
