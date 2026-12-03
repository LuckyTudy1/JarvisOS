"""Registers the Echo Link hub and mDNS advertisement with the runtime."""

from __future__ import annotations

from ..discovery import MdnsService
from .echolink import EchoLinkHub


def setup(rt) -> None:
    rt.echolink = EchoLinkHub(rt)
    rt.extensions["echolink"] = rt.echolink
    rt.supervisor.add(MdnsService(rt))
