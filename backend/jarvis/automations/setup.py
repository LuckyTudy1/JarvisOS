"""Registers the routine engine with the runtime."""

from __future__ import annotations

from .engine import AutomationEngine


def setup(rt) -> None:
    rt.automations = AutomationEngine(rt)
    rt.extensions["automations"] = rt.automations
    rt.supervisor.add(rt.automations)
