"""Wires feature subsystems into the runtime.

Kept separate from ``runtime.py`` so the core container stays small and each feature can be
added (or replaced) in one place.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from .runtime import JarvisRuntime


def assemble(rt: "JarvisRuntime") -> None:
    from .terminal import Terminal

    rt.terminal = Terminal(rt)
