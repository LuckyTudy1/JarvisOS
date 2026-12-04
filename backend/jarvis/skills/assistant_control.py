"""Model routing commands, conversation/memory control, background tasks and voice training."""

from __future__ import annotations

from ..conversation import SecretMemory
from .base import Reply, SkillContext, skill

FAMILY_NAMES = {"haiku": "Haiku", "sonnet": "Sonnet", "opus": "Opus"}


def _model_name(ctx: SkillContext, family: str) -> str:
    try:
        return ctx.rt.ai.registry.latest(family).display_name
    except Exception:  # noqa: BLE001
        return f"Claude {FAMILY_NAMES.get(family, family)}"


@skill("model.use", "model.deep", permission="ai.use")
async def model_use(ctx: SkillContext) -> Reply:
    family = ctx.slots.get("family") or "opus"
    query = ctx.slots.get("query")
    deep = ctx.intent.name == "model.deep"
    name = _model_name(ctx, family)
    ok, reason = ctx.rt.ai.available()
    if not ok:
        return Reply(f"I can't use {name} right now. {reason}", error=True)
    if ctx.slots.get("permanent"):
        ctx.conversation.model_override = family
        return Reply(f"Okay, I'll use {name} for the rest of this conversation.")
    if query:
        return await ctx.rt.assistant.ask_ai(ctx, query, family=family, deep=deep)
    ctx.conversation.pending = {"type": "ai_next", "family": family, "deep": deep}
    if deep:
        return Reply(f"Okay, I'll think carefully about it with {name}. What's the question?", expect_follow_up=True)
    return Reply(f"Okay, what would you like to ask {name}?", expect_follow_up=True)


@skill("model.reset", permission="ai.use")
async def model_reset(ctx: SkillContext) -> Reply:
    ctx.conversation.model_override = None
    ctx.conversation.pending = None
    return Reply(f"Switched back to {ctx.rt.ai.default_model().display_name}.")


@skill("model.query")
async def model_query(ctx: SkillContext) -> Reply:
    ai = ctx.rt.ai
    ok, reason = ai.available()
    local_ok, _ = ctx.rt.local_ai.available()
    local = f"my local model, {ctx.rt.local_ai.display_name()}, which runs on this computer"
    if not ok:
        if local_ok:
            return Reply(f"Everyday questions are answered by {local}. Claude isn't connected, so bigger jobs like "
                         "essays and plans aren't available.")
        return Reply(f"I'm only using my built-in skills at the moment. {reason}")
    cur = ctx.conversation.model_override
    default = ai.default_model()
    if cur:
        return Reply(f"For this conversation I'm using {_model_name(ctx, cur)}. My default is {default.display_name}.")
    last = ai.last_route
    extra = ""
    if last and last.level > 2:
        extra = f" Your last question used {last.model.display_name} because you asked for it."
    if local_ok:
        return Reply(f"Everyday questions are answered by {local}, and bigger jobs go to {default.display_name}. "
                     f"Simple commands are handled by my built-in skills.{extra}")
    return Reply(f"I'm using {default.display_name} by default, and simple commands are handled locally "
                 f"without Claude.{extra}")


@skill("model.set_default", permission="ai.use")
async def model_set_default(ctx: SkillContext) -> Reply:
    family = ctx.slots.get("family")
    if not family:
        return Reply("Which model should be the default: Haiku, Sonnet or Opus?")
    target = ctx.rt.ai.registry.latest(family)
    current = ctx.rt.ai.default_model()
    if target.id == current.id:
        return Reply(f"{target.display_name} is already the default.")
    warning = " It costs more per question than Haiku." if family != "haiku" else ""
    ctx.conversation.pending = {"type": "confirm", "action": "model.set_default", "family": family}
    return Reply(f"Change the default model from {current.display_name} to {target.display_name}?{warning} "
                 "Say yes to confirm.", expect_follow_up=True)


async def apply_default_model(ctx: SkillContext, family: str) -> Reply:
    rt = ctx.rt
    target = rt.ai.registry.latest(family)
    alias = f"latest:{family}"
    if ctx.principal.can("ai.configure"):
        rt.config_manager.update("ai.default_model", alias)
        rt.audit.record(ctx.principal.username, "ai.default_model", alias, "ok", {"via": ctx.source})
        return Reply(f"Done. {target.display_name} is now the default model.")

    def run() -> str:
        rt.config_manager.update("ai.default_model", alias)
        return alias

    approval = rt.approvals.request(action="ai.default_model", summary=f"Change the default Claude model to "
                                    f"{target.display_name} (requested by voice)", requested_by=ctx.principal.username,
                                    execute=run, details={"model": alias})
    return Reply("Changing the default model needs the owner's approval. I've sent the request to the Control "
                 "Centre.", data={"approval_id": approval.id})


@skill("conversation.forget", "conversation.new")
async def conversation_forget(ctx: SkillContext) -> Reply:
    ctx.rt.conversations.forget(ctx.conversation.key)
    ctx.conversation.turns.clear()
    ctx.conversation.model_override = None
    if ctx.intent.name == "conversation.new":
        return Reply("Okay, fresh start.")
    return Reply("Okay, I've forgotten this conversation.")


@skill("memory.save")
async def memory_save(ctx: SkillContext) -> Reply:
    fact = ctx.slots.get("fact")
    if not fact:
        last = ctx.conversation.last_response
        if last and ctx.conversation.turns:
            fact = last
        else:
            ctx.conversation.pending = {"type": "slot", "intent": "memory.save", "slot": "fact"}
            return Reply("What would you like me to remember?", expect_follow_up=True)
    try:
        ctx.rt.conversations.remember(fact, source=ctx.source)
    except SecretMemory as exc:
        return Reply(str(exc))
    return Reply("Okay, I'll remember that. You can see or delete saved information in the Control Centre.")


@skill("memory.list")
async def memory_list(ctx: SkillContext) -> Reply:
    mems = ctx.rt.conversations.memories(10)
    if not mems:
        return Reply("I haven't saved anything. Conversations are temporary unless you ask me to remember something.")
    if ctx.principal.kind == "voice" and not ctx.rt.config.security.voice_personal_data:
        return Reply(f"I've saved {len(mems)} thing{'s' if len(mems) != 1 else ''}. For privacy, you can review them "
                     "in the Control Centre.")
    items = "; ".join(m["text"] for m in mems[:5])
    return Reply(f"I've saved {len(mems)} thing{'s' if len(mems) != 1 else ''}: {items}.")


@skill("memory.clear")
async def memory_clear(ctx: SkillContext) -> Reply:
    ctx.conversation.pending = {"type": "confirm", "action": "memory.clear"}
    return Reply("Delete everything I've saved? Say yes to confirm.", expect_follow_up=True)


# ---------------------------------------------------------------------------- tasks
@skill("tasks.list", permission="tasks.use")
async def tasks_list(ctx: SkillContext) -> Reply:
    active = ctx.rt.tasks.list(active_only=True)
    if not active:
        return Reply("No background tasks are running.")
    parts = [f"{t['title']}, {int(t['progress'] * 100)} percent" + (f" ({t['message']})" if t.get("message") else "")
             for t in active]
    return Reply(f"{len(active)} task{'s' if len(active) > 1 else ''} running: " + "; ".join(parts) + ".")


@skill("tasks.status", permission="tasks.use")
async def tasks_status(ctx: SkillContext) -> Reply:
    name = (ctx.slots.get("name") or "").lower()
    tasks = ctx.rt.tasks.list()
    match = next((t for t in tasks if name and name in t["title"].lower()), tasks[0] if tasks else None)
    if not match:
        return Reply("I can't find that task.")
    if match["status"] == "completed":
        return Reply(f"Yes, {match['title']} has finished." + (" The result is in the Control Centre." if
                                                                match.get("result") else ""))
    if match["status"] in ("failed", "cancelled", "interrupted"):
        return Reply(f"{match['title']} {match['status']}." + (f" {match['error']}" if match.get("error") else ""))
    return Reply(f"{match['title']} is {int(match['progress'] * 100)} percent done" +
                 (f": {match['message']}." if match.get("message") else "."))


@skill("tasks.cancel", permission="tasks.use")
async def tasks_cancel(ctx: SkillContext) -> Reply:
    active = ctx.rt.tasks.list(active_only=True)
    if not active:
        return Reply("No background tasks are running.")
    await ctx.rt.tasks.cancel(active[0]["id"])
    return Reply(f"Cancelled {active[0]['title']}.")


@skill("research.start", permission="tasks.use")
async def research(ctx: SkillContext) -> Reply:
    topic = ctx.slots["topic"].strip()
    task_id = ctx.rt.assistant.start_research(topic, ctx.principal, ctx.device_id)
    ok, _ = ctx.rt.ai.available()
    how = "I'll look it up and summarise it with Claude" if ok else \
        "Claude isn't connected, so I'll gather what Wikipedia has"
    return Reply(f"Okay, I've started researching {topic}. {how}, and let you know when it's ready.",
                 data={"task_id": task_id})


# ---------------------------------------------------------------------------- training
@skill("training.start", permission="voice.train")
async def training_start(ctx: SkillContext) -> Reply:
    if ctx.source != "voice":
        return Reply("Voice training happens through a JARVIS device. Say 'Jarvis, start voice training' to one, "
                     "or use the training page in the Control Centre to correct transcripts by hand.")
    return Reply("Voice training started. Say any command and I'll tell you what I heard. Say 'stop voice "
                 "training' when you're done.", action="training.start")


@skill("training.stop", permission="voice.train")
async def training_stop(ctx: SkillContext) -> Reply:
    stats = ctx.rt.training.stats()
    if not ctx.rt.config.voice.training_completed and stats["examples"] >= 5:
        ctx.rt.config_manager.update("voice.training_completed", True)
    if ctx.rt.config.voice.initial_training:  # first-run training happens once; asking starts it again
        ctx.rt.config_manager.update("voice.initial_training", False)
    acc = f" Accuracy so far is {stats['accuracy_percent']} percent." if stats["accuracy_percent"] is not None else ""
    return Reply(f"Voice training finished.{acc}", action="training.stop")
