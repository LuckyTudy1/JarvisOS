"""Terminal commands for the assistant features (scheduler, AI, voice, devices, music, info)."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from .nlu.numbers import speak_duration
from .terminal import Command, CommandResult, TerminalError, _table

if TYPE_CHECKING:  # pragma: no cover
    from .terminal import Terminal


def _schedule_rows(items) -> list[dict]:
    rows = []
    for i in items:
        d = i.to_dict()
        rows.append({"id": i.id, "kind": i.kind, "name": i.name or "", "message": (i.message or "")[:30],
                     "state": i.state, "due (local)": (d["local_due"] or "")[:16].replace("T", " "),
                     "left": speak_duration(d["remaining_seconds"]) if d["remaining_seconds"] is not None else "",
                     "repeat": (i.recurrence or {}).get("type", "")})
    return rows


def register_feature_commands(t: "Terminal") -> None:
    # ------------------------------------------------------------------ scheduler
    def lister(kind: str):
        async def handler(rt, p, a, o):
            items = rt.scheduler.list(kind, include_finished="all" in o)
            if not items:
                return CommandResult([], f"No {kind}s.")
            return CommandResult([i.to_dict() for i in items], _table(_schedule_rows(items)))
        return handler

    for kind in ("timer", "alarm", "reminder"):
        t.register(Command(f"{kind}s list", f"List active {kind}s", lister(kind), "terminal.use",
                           usage=f"{kind}s list [--all]", category="scheduler"))

    async def schedule_cancel(rt, p, a, o):
        if not a or not a[0].isdigit():
            raise TerminalError("usage: schedules cancel <id>")
        item = rt.scheduler.cancel(int(a[0]))
        rt.audit.record(p.username, "schedule.cancel", str(item.id), "ok")
        return CommandResult(item.to_dict(), f"Cancelled {item.kind} {item.id}.")

    t.register(Command("schedules cancel", "Cancel a timer, alarm or reminder by id", schedule_cancel,
                       "scheduler.use", usage="schedules cancel <id>", category="scheduler"))

    # ------------------------------------------------------------------ AI models
    async def models_list(rt, p, a, o):
        default = rt.ai.default_model().id
        rows = [{"id": m.id, "family": m.family, "tier": m.tier, "released": m.released, "thinking": m.thinking,
                 "source": m.source, "default": "yes" if m.id == default else ""} for m in rt.ai.registry.models()]
        return CommandResult(rows, _table(rows))

    async def models_current(rt, p, a, o):
        ok, reason = rt.ai.available()
        m = rt.ai.default_model()
        data = {"default_model": m.id, "display_name": m.display_name, "alias": rt.config.ai.default_model,
                "available": ok, "reason": reason,
                "last_route": rt.ai.last_route.to_dict() if rt.ai.last_route else None}
        text = f"Default: {m.display_name} ({m.id}, from '{rt.config.ai.default_model}')\n"
        text += f"Claude available: {'yes' if ok else 'no'} — {reason}"
        if rt.ai.last_route:
            r = rt.ai.last_route
            text += f"\nLast request: level {r.level}, {r.model.id}, effort {r.effort}"
        return CommandResult(data, text)

    async def models_discover(rt, p, a, o):
        try:
            added = await rt.ai.discover_models()
        except Exception as exc:  # noqa: BLE001
            return CommandResult({"error": str(exc)}, f"Discovery failed: {exc}", ok=False)
        return CommandResult({"added": added}, f"Discovery complete. New models: {', '.join(added) or 'none'}.")

    async def ai_usage(rt, p, a, o):
        u = rt.ai.usage_summary()
        rows = [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in u["by_model"]]
        text = (_table(rows) + "\n\n" if rows else "No Claude requests in the last 31 days.\n")
        text += f"Estimated spend this month: ${u['month_spend_usd']:.4f} of ${u['monthly_limit_usd']:.2f} limit."
        return CommandResult(u, text)

    t.register(Command("models list", "List known Claude models", models_list, category="ai"))
    t.register(Command("models current", "Show the default Claude model and routing", models_current, category="ai"))
    t.register(Command("models discover", "Ask the Anthropic Models API for new Claude models", models_discover,
                       "ai.configure", category="ai"))
    t.register(Command("ai usage", "Claude usage and estimated cost", ai_usage, category="ai"))

    # ------------------------------------------------------------------ assistant
    async def ask(rt, p, a, o):
        text = " ".join(a).strip()
        if not text:
            raise TerminalError('usage: ask "<what to ask Jarvis>"')
        reply = await rt.assistant.handle(text, principal=p, source="text", conversation_key=f"terminal:{p.username}")
        meta = f"[{reply.intent or 'ai'} · level {reply.level}{' · ' + reply.model if reply.model else ''}]"
        return CommandResult(reply.to_dict(), f"{reply.speech or '(done)'}\n{meta}", ok=not reply.error)

    t.register(Command("ask", "Ask Jarvis something, exactly as if spoken", ask, "voice.use",
                       usage='ask "set a timer for 5 minutes"', category="assistant",
                       examples=['ask "what\'s the weather tomorrow"', 'ask "use Sonnet for this: explain DNS"']))

    async def memory_list(rt, p, a, o):
        mems = rt.conversations.memories()
        return CommandResult(mems, _table(mems) if mems else "Nothing saved.")

    t.register(Command("memory list", "List information Jarvis was explicitly asked to remember", memory_list,
                       "memories.manage", category="assistant"))

    # ------------------------------------------------------------------ voice
    async def voice_status(rt, p, a, o):
        st = rt.voice.status_summary()
        rows = [{"engine": k, "using": v.get("engine") or "-", "ok": "yes" if v.get("ok") else "no",
                 "detail": v.get("detail", "")} for k, v in st["engines"].items()]
        text = _table(rows) if rows else "Voice engines are not loaded yet."
        if not st["speech_output"]:
            text += "\nNote: speech output is unavailable; JARVIS will only play tones."
        return CommandResult(st, text)

    async def voice_test(rt, p, a, o):
        """Loop-back self-test: synthesise a phrase, then recognise it. Measures the engines, not a microphone."""
        from .voice.audio import MIC_RATE
        from .voice.training import TEST_PHRASES, word_error_rate

        phrase = " ".join(a) or TEST_PHRASES[0]
        t0 = time.perf_counter()
        clip = await rt.voice.synthesize(phrase)
        tts_ms = (time.perf_counter() - t0) * 1000
        data = {"phrase": phrase, "tts_engine": rt.voice.tts.name, "tts_ms": round(tts_ms),
                "audio_seconds": round(clip.seconds, 2)}
        if not rt.voice.tts.is_speech:
            data["note"] = "No speech synthesiser is available, so a recognition loop-back test is not possible."
            return CommandResult(data, data["note"], ok=False)
        if rt.voice.stt is None:
            data["note"] = "Speech recognition is unavailable."
            return CommandResult(data, f"Synthesised in {tts_ms:.0f} ms. {data['note']}", ok=False)
        pcm = clip.resampled(MIC_RATE).pcm
        tr = await rt.voice.transcribe(pcm)
        data.update(asr_engine=rt.voice.stt.name, asr_ms=tr.latency_ms, heard=tr.text,
                    confidence=round(tr.confidence, 3), wer=round(word_error_rate(phrase, tr.text), 3))
        text = (f"Said:  {phrase}\nHeard: {tr.text}\nWER {data['wer']:.0%} · TTS {tts_ms:.0f} ms "
                f"({clip.seconds:.1f}s audio) · ASR {tr.latency_ms} ms\n"
                "(Synthetic loop-back test of the engines on this host; it does not test a real microphone.)")
        return CommandResult(data, text)

    async def voice_train(rt, p, a, o):
        s = rt.training.stats()
        acc = f"{s['accuracy_percent']}%" if s["accuracy_percent"] is not None else "n/a"
        wer = f"{s['word_error_rate']:.1%}" if s["word_error_rate"] is not None else "n/a"
        text = (f"Training examples: {s['examples']} (confirmed {s['confirmed']}, corrected {s['corrected']})\n"
                f"Accuracy: {acc} · word error rate: {wer}\nCorrections: {s['corrections']} · vocabulary: "
                f"{s['vocabulary']}\nTo train, say \"Jarvis, start voice training\" to a device, or correct "
                f"transcripts on the Control Centre's Voice page.\n{s['note']}")
        return CommandResult(s, text)

    t.register(Command("voice status", "Speech engine status", voice_status, category="voice"))
    t.register(Command("voice test", "Synthesise a phrase and recognise it (engine loop-back test)", voice_test,
                       "voice.train", usage="voice test [phrase]", category="voice"))
    t.register(Command("voice train", "Voice training statistics and how to train", voice_train, category="voice"))

    # ------------------------------------------------------------------ devices
    async def devices_list(rt, p, a, o):
        rows = [{"id": d["id"], "name": d["name"], "room": d["room"] or "", "link": d["link"],
                 "online": "yes" if d["online"] else "no", "approved": "yes" if d["approved"] else "no",
                 "version": d["software_version"] or ""} for d in rt.devices.known()]
        return CommandResult(rows, _table(rows) if rows else "No devices have connected yet.")

    t.register(Command("devices list", "List JARVIS devices", devices_list, "devices.read", category="devices"))

    # ------------------------------------------------------------------ info & music
    async def weather(rt, p, a, o):
        res = await rt.weather.answer(o.get("day", "today"), "general", " ".join(a) or None)
        return CommandResult(res, f"{res['speech']}\n({res['attribution']})")

    async def news(rt, p, a, o):
        res = await rt.news.briefing(a[0] if a else "general", int(o.get("count", 5)))
        lines = [f"- {h['title']} ({h['source']})" for h in res["headlines"]]
        return CommandResult(res, "\n".join(lines))

    async def music_status(rt, p, a, o):
        st = rt.music.status_summary()
        cur = st["current"]
        text = f"Music: {st['state']}" + (f" — {cur['title']} ({cur['source']})" if cur else "")
        if not st["ffmpeg"]:
            text += "\nffmpeg is not installed: playback is unavailable."
        return CommandResult(st, text)

    async def music_stop(rt, p, a, o):
        await rt.music.stop()
        return CommandResult({"state": "stopped"}, "Music stopped.")

    t.register(Command("weather", "Weather forecast", weather, usage="weather [place] [--day=tomorrow]",
                       category="info"))
    t.register(Command("news", "Latest headlines", news, usage="news [general|uk|world|technology|ai|gaming|sport|"
                       "science] [--count=5]", category="info"))
    t.register(Command("music status", "Music player status", music_status, category="music"))
    t.register(Command("music stop", "Stop music", music_stop, "music.control", category="music"))
