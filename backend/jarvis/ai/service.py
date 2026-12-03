"""AI service: model registry, routing levels, spend guard, usage accounting and the Claude call.

Routing levels (see docs/architecture.md):
  1  local    - deterministic intents handled by skills; Claude is not called at all
  2  default  - ordinary questions -> the configured default model (newest Haiku unless changed)
  3  advanced - only when the user asks ("use Sonnet for this")
  4  deep     - only when the user asks ("use Opus", "think deeply about this")
JARVIS never escalates to a more expensive model on its own.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from ..db import iso, utcnow
from ..paths import bundled_config_dir
from ..security.auth import SYSTEM, Principal
from .persona import build_system_prompt
from .providers.base import AIRequest, AIResponse, LanguageModelProvider, ProviderError, TextCallback, ToolCall
from .registry import ModelRegistry, ModelSpec, RegistryError
from .tools import ToolRegistry

log = logging.getLogger("jarvis.ai")

LEVEL_NAMES = {2: "default", 3: "advanced", 4: "deep"}
FAMILY_LEVEL = {"haiku": 2, "sonnet": 3, "opus": 4}
DISCOVERED_KEY = ("ai", "discovered_models")


@dataclass
class RouteDecision:
    level: int
    model: ModelSpec
    effort: str | None
    max_tokens: int
    timeout: float
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {"level": self.level, "model": self.model.id, "display_name": self.model.display_name,
                "effort": self.effort, "max_tokens": self.max_tokens, "reason": self.reason}


class AIUnavailable(Exception):
    pass


class AIService:
    def __init__(self, rt, provider: LanguageModelProvider):
        self.rt = rt
        self.provider = provider
        self.tools = ToolRegistry(rt.approvals, rt.audit)
        self.registry = self._load_registry()
        self.last_route: RouteDecision | None = None
        self._lock = asyncio.Semaphore(2)

    # ------------------------------------------------------------------ registry
    def _models_path(self):
        custom = self.rt.config.ai.models_file
        if custom:
            from pathlib import Path

            return Path(custom)
        user = self.rt.paths.data / "models.yaml"
        return user if user.exists() else bundled_config_dir() / "models.yaml"

    def _load_registry(self) -> ModelRegistry:
        discovered = None
        row = self.rt.db.query_one("SELECT value FROM kv WHERE namespace=? AND key=?", DISCOVERED_KEY)
        if row and row["value"]:
            try:
                discovered = json.loads(row["value"])
            except ValueError:
                discovered = None
        return ModelRegistry(self._models_path(), discovered)

    async def discover_models(self) -> list[str]:
        """Ask the Models API which Claude models this key can use and add new ones."""
        infos = await self.provider.list_models()
        slim = [{k: i.get(k) for k in ("id", "display_name", "created_at", "max_input_tokens", "max_tokens",
                                        "lifecycle", "capabilities")} for i in infos]
        self.rt.db.execute(
            "INSERT INTO kv(namespace, key, value, updated_at) VALUES (?,?,?,?) "
            "ON CONFLICT(namespace, key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (*DISCOVERED_KEY, json.dumps(slim), iso(utcnow())))
        added = self.registry.merge_discovered(slim)
        await self.rt.events.publish("ai.models_updated", {"added": added, "total": len(self.registry.models())})
        return added

    # ------------------------------------------------------------------ status
    def available(self) -> tuple[bool, str]:
        cfg = self.rt.config.ai
        if not cfg.enabled:
            return False, "Claude is switched off in settings."
        ok, reason = self.provider.available()
        if not ok:
            return False, reason
        if cfg.monthly_spend_limit_usd <= 0:
            return False, "The monthly Claude spending limit is set to zero."
        if self.month_spend() >= cfg.monthly_spend_limit_usd:
            return False, (f"This month's Claude spending limit of ${cfg.monthly_spend_limit_usd:.2f} has been "
                           "reached. The owner can raise it in the Control Centre.")
        return True, reason

    def default_model(self) -> ModelSpec:
        try:
            return self.registry.resolve(self.rt.config.ai.default_model)
        except RegistryError:
            log.warning("configured default model %r unknown; using latest Haiku", self.rt.config.ai.default_model)
            return self.registry.latest("haiku")

    def month_spend(self) -> float:
        start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        val = self.rt.db.scalar("SELECT COALESCE(SUM(cost_usd), 0) FROM ai_usage WHERE ts >= ?", (iso(start),))
        return float(val or 0)

    def usage_summary(self, days: int = 31) -> dict[str, Any]:
        rows = self.rt.db.query(
            "SELECT model, COUNT(*) AS requests, SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS "
            "output_tokens, SUM(cost_usd) AS cost_usd, AVG(latency_ms) AS avg_latency_ms FROM ai_usage "
            "WHERE ts >= ? GROUP BY model ORDER BY requests DESC", (iso(utcnow() - timedelta(days=days)),))
        return {"by_model": rows, "month_spend_usd": round(self.month_spend(), 4),
                "monthly_limit_usd": self.rt.config.ai.monthly_spend_limit_usd,
                "note": "Costs are estimates from token counts and the prices in models.yaml."}

    def status_summary(self) -> dict[str, Any]:
        ok, reason = self.available()
        try:
            default = self.default_model().id
        except RegistryError:
            default = None
        return {"provider": self.provider.name, "available": ok, "reason": reason, "default_model": default,
                "credential_source": getattr(self.provider, "credential_source", lambda: None)(),
                "month_spend_usd": round(self.month_spend(), 4),
                "monthly_limit_usd": self.rt.config.ai.monthly_spend_limit_usd,
                "last_route": self.last_route.to_dict() if self.last_route else None}

    def status_line(self) -> str:
        ok, reason = self.available()
        if ok:
            return f"Claude: connected · default {self.default_model().display_name}"
        return f"Claude: not available — {reason}"

    def diagnostics(self) -> list[dict[str, Any]]:
        ok, reason = self.available()
        return [{"check": "claude provider", "ok": ok or "credential" in reason.lower(), "detail": reason}]

    # ------------------------------------------------------------------ routing
    def route(self, family: str | None = None, deep: bool = False) -> RouteDecision:
        if deep and not family:
            family = "opus"
        if family:
            level = FAMILY_LEVEL[family]
            model = self.registry.latest(family)
            reason = "requested by the user"
        else:
            model = self.default_model()
            level = 2
            reason = "default"
        settings = self.registry.level_settings(LEVEL_NAMES[level])
        effort = settings.get("effort") if model.effort_levels else None
        if deep and effort and "high" in model.effort_levels:
            effort = "high"
        if effort and model.effort_levels and effort not in model.effort_levels:
            effort = model.default_effort
        max_tokens = int(settings.get("max_tokens", 4096))
        if model.max_output_tokens:
            max_tokens = min(max_tokens, model.max_output_tokens)
        base_timeout = self.rt.config.ai.request_timeout_seconds
        timeout = base_timeout * {2: 1, 3: 2, 4: 4}[level]
        return RouteDecision(level, model, effort, max_tokens, timeout, reason)

    # ------------------------------------------------------------------ ask
    async def ask(self, text: str, *, history: list[dict[str, str]] | None = None, family: str | None = None,
                  deep: bool = False, principal: Principal = SYSTEM, voice: bool = True,
                  on_text: TextCallback | None = None) -> tuple[AIResponse, RouteDecision]:
        ok, reason = self.available()
        if not ok:
            raise AIUnavailable(reason)
        decision = self.route(family, deep)
        self.last_route = decision
        cfg = self.rt.config
        from zoneinfo import ZoneInfo

        now = datetime.now(ZoneInfo(cfg.general.timezone))
        memories = [m["text"] for m in self.rt.conversations.memories(20)] if hasattr(self.rt, "conversations") else []
        use_tools = cfg.ai.allow_tools and cfg.ai.max_tool_iterations > 0
        tool_defs = self.tools.definitions_for(principal) if use_tools else []
        system = build_system_prompt(
            name=cfg.general.assistant_name, location=f"{cfg.general.location.name}, {cfg.general.location.country_code}",
            now=now, response_length=cfg.voice.response_length, personality=cfg.voice.personality,
            speaker=principal.username if principal.kind == "user" else None, memories=memories, voice=voice,
            tools_available=bool(tool_defs))
        messages = list(history or []) + [{"role": "user", "content": text}]
        request = AIRequest(model=decision.model.id, system=system, messages=messages,
                            max_tokens=decision.max_tokens, effort=decision.effort,
                            thinking=decision.model.thinking, tools=tool_defs, timeout=decision.timeout,
                            max_tool_iterations=cfg.ai.max_tool_iterations)

        async def run_tool(call: ToolCall):
            return await self.tools.execute(call, principal)

        async with self._lock:
            try:
                response = await self.provider.complete(request, on_text=on_text, run_tool=run_tool)
            except ProviderError as exc:
                await self.rt.events.publish("ai.error", {"kind": exc.kind, "message": str(exc),
                                                          "model": decision.model.id})
                raise
        cost = decision.model.estimate_cost(response.input_tokens, response.output_tokens)
        self.rt.db.insert("ai_usage", {"ts": utcnow(), "model": response.model or decision.model.id,
                                       "input_tokens": response.input_tokens, "output_tokens": response.output_tokens,
                                       "cost_usd": cost, "latency_ms": response.latency_ms})
        await self.rt.events.publish("ai.response", {"model": response.model, "level": decision.level,
                                                     "latency_ms": response.latency_ms, "refused": response.refused,
                                                     "tools": response.tool_calls})
        return response, decision

    async def close(self) -> None:
        await self.provider.close()
