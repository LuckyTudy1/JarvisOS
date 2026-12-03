"""Claude model registry.

Model identifiers are data (``config/models.yaml`` plus models discovered from the Anthropic
Models API), never hard-coded in routing logic. Aliases of the form ``latest:<family>``
resolve to the newest model of that family, so when Anthropic releases a new Haiku and it is
discovered (or added to the YAML), JARVIS uses it without a code change.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger("jarvis.ai.registry")

FAMILY_RE = re.compile(r"^claude-(?P<family>haiku|sonnet|opus)-")


@dataclass
class ModelSpec:
    id: str
    family: str
    display_name: str
    released: str = ""
    context_tokens: int | None = None
    max_output_tokens: int | None = None
    price_in: float | None = None   # USD per million input tokens (informational)
    price_out: float | None = None
    thinking: str = "none"          # "adaptive" | "none"
    effort_levels: list[str] = field(default_factory=list)
    default_effort: str | None = None
    source: str = "config"          # "config" | "discovered"
    lifecycle: str = "active"

    @property
    def tier(self) -> int:
        return {"haiku": 2, "sonnet": 3, "opus": 4}.get(self.family, 2)

    def estimate_cost(self, input_tokens: int, output_tokens: int) -> float:
        if self.price_in is None or self.price_out is None:
            return 0.0
        return (input_tokens * self.price_in + output_tokens * self.price_out) / 1_000_000

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {"tier": self.tier}


class RegistryError(Exception):
    pass


class ModelRegistry:
    def __init__(self, path: Path, discovered: list[dict] | None = None):
        self.path = path
        self.families: dict[str, dict] = {}
        self.roles: dict[str, str] = {}
        self.levels: dict[str, dict] = {}
        self._models: dict[str, ModelSpec] = {}
        self.load()
        if discovered:
            self.merge_discovered(discovered)

    def load(self) -> None:
        raw = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        self.families = raw.get("families") or {}
        self.roles = raw.get("roles") or {}
        self.levels = raw.get("levels") or {}
        self._models = {}
        for m in raw.get("models") or []:
            req = m.get("request") or {}
            price = m.get("price_usd_per_mtok") or {}
            spec = ModelSpec(
                id=m["id"], family=m["family"], display_name=m.get("display_name", m["id"]),
                released=str(m.get("released", "")), context_tokens=m.get("context_tokens"),
                max_output_tokens=m.get("max_output_tokens"), price_in=price.get("input"),
                price_out=price.get("output"), thinking=req.get("thinking", "none"),
                effort_levels=list(req.get("effort_levels") or []), default_effort=req.get("default_effort"),
            )
            self._models[spec.id] = spec

    def merge_discovered(self, infos: list[dict]) -> list[str]:
        """Add models returned by the Models API that the YAML does not know about yet.

        Request options for an unknown model are derived from its advertised capabilities;
        prices are left unknown (shown as such in the dashboard)."""
        added = []
        for info in infos:
            mid = info.get("id", "")
            fam = FAMILY_RE.match(mid)
            if not fam:
                continue
            if mid in self._models:
                spec = self._models[mid]
                spec.lifecycle = info.get("lifecycle") or spec.lifecycle
                continue
            caps = info.get("capabilities") or {}
            thinking = "adaptive" if _cap_supported(caps.get("thinking"), "adaptive") else "none"
            effort = _effort_levels(caps.get("effort"))
            spec = ModelSpec(
                id=mid, family=fam.group("family"), display_name=info.get("display_name") or mid,
                released=str(info.get("created_at") or "")[:10], context_tokens=info.get("max_input_tokens"),
                max_output_tokens=info.get("max_tokens"), thinking=thinking, effort_levels=effort,
                default_effort="medium" if "medium" in effort else None, source="discovered",
                lifecycle=info.get("lifecycle") or "active",
            )
            self._models[mid] = spec
            added.append(mid)
        if added:
            log.info("discovered new Claude models: %s", ", ".join(added))
        return added

    # ------------------------------------------------------------------ lookup
    def models(self) -> list[ModelSpec]:
        return sorted(self._models.values(), key=lambda m: (m.tier, m.released, m.id), reverse=True)

    def get(self, model_id: str) -> ModelSpec | None:
        return self._models.get(model_id)

    def latest(self, family: str) -> ModelSpec:
        candidates = [m for m in self._models.values() if m.family == family and m.lifecycle != "retired"]
        if not candidates:
            raise RegistryError(f"no Claude {family} model is registered")
        active = [m for m in candidates if m.lifecycle == "active"] or candidates
        return max(active, key=lambda m: (m.released, _version_key(m.id)))

    def resolve(self, ref: str) -> ModelSpec:
        """Resolve a model id, ``latest:<family>``, a bare family name, or a role name."""
        ref = (ref or "").strip()
        if ref in self.roles and ref not in self._models:
            ref = self.roles[ref]
        if ref.startswith("latest:"):
            return self.latest(ref.split(":", 1)[1])
        if ref in ("haiku", "sonnet", "opus"):
            return self.latest(ref)
        spec = self._models.get(ref)
        if spec is None:
            raise RegistryError(f"unknown model '{ref}'")
        return spec

    def level_settings(self, level_name: str) -> dict[str, Any]:
        return dict(self.levels.get(level_name) or {})


def _cap_supported(cap: Any, sub: str | None = None) -> bool:
    """Capabilities as returned by the Models API, e.g.
    ``{"supported": true, "types": {"adaptive": {"supported": true}, ...}}``."""
    if not isinstance(cap, dict) or not cap.get("supported"):
        return False
    if sub is None:
        return True
    types = cap.get("types") or {}
    entry = types.get(sub) if isinstance(types, dict) else None
    return bool(entry.get("supported")) if isinstance(entry, dict) else False


def _effort_levels(cap: Any) -> list[str]:
    if not cap:
        return []
    if isinstance(cap, dict):
        order = ["low", "medium", "high", "xhigh", "max"]
        levels = [k for k in order if isinstance(cap.get(k), dict) and cap[k].get("supported")]
        return levels or (["low", "medium", "high"] if cap.get("supported") else [])
    return []


def _version_key(model_id: str) -> tuple:
    nums = re.findall(r"\d+", model_id)
    return tuple(int(n) for n in nums[:2] if len(n) < 4)


def serialise_model_infos(infos: list[Any]) -> str:
    out = []
    for i in infos:
        d = i.model_dump(mode="json") if hasattr(i, "model_dump") else dict(i)
        out.append({k: d.get(k) for k in ("id", "display_name", "created_at", "max_input_tokens", "max_tokens",
                                          "lifecycle", "capabilities")})
    return json.dumps(out)
