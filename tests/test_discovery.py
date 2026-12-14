"""mDNS advertisement (jarvis/discovery.py) on a computer whose network comes and goes.

A Raspberry Pi left running restarts after a power cut, usually before the router has given it
an address, and a router can hand out a different address later. These tests use a stand-in
for zeroconf and for the computer's addresses, so they send nothing on the network.
"""

from __future__ import annotations

import asyncio
import socket
from types import SimpleNamespace

import pytest

from jarvis import discovery
from jarvis.discovery import CONTROLLER_TYPE, JARVIS_TYPE, MdnsService


class FakeZeroconf:
    """Records what JARVIS registers; can fail the way zeroconf does when the network is not ready."""

    instances: list[FakeZeroconf] = []
    failures = 0

    def __init__(self):
        if FakeZeroconf.failures:
            FakeZeroconf.failures -= 1
            raise OSError(19, "No such device")
        self.registered: list = []
        self.closed = False
        FakeZeroconf.instances.append(self)

    async def async_register_service(self, info, allow_name_change=False):
        self.registered.append(info)

    async def async_unregister_service(self, info):
        self.registered.remove(info)

    async def async_close(self):
        self.closed = True


@pytest.fixture
def net(monkeypatch):
    """The computer's current local addresses; change ``net.addresses`` to move it."""
    state = SimpleNamespace(addresses=[])
    FakeZeroconf.instances, FakeZeroconf.failures = [], 0
    monkeypatch.setattr("zeroconf.asyncio.AsyncZeroconf", FakeZeroconf)
    monkeypatch.setattr(discovery, "lan_addresses", lambda: list(state.addresses))
    monkeypatch.setattr(discovery, "RECHECK_SECONDS", 0.01)
    return state


def runtime(host="0.0.0.0"):
    server = SimpleNamespace(mdns=True, host=host, hostname="jarvis", port=8780, tls_certfile=None)
    return SimpleNamespace(config=SimpleNamespace(server=server, devices=SimpleNamespace(echolink_enabled=True)),
                           enable_network_services=True, listen_port=None, echolink_tls_port=None)


def advertised(zc: FakeZeroconf) -> dict[str, list[str]]:
    return {info.type: [socket.inet_ntoa(a) for a in info.addresses] for info in zc.registered}


async def until(check, timeout=2.0):
    end = asyncio.get_running_loop().time() + timeout
    while not check():
        assert asyncio.get_running_loop().time() < end, "timed out"
        await asyncio.sleep(0.005)


async def test_starts_before_the_router_then_advertises_once_it_has_an_address(net):
    svc = MdnsService(runtime())
    await svc.start()
    assert svc.detail == "waiting for a local network address"
    assert FakeZeroconf.instances == []

    task = asyncio.create_task(svc.run())
    try:
        await asyncio.sleep(0.05)
        assert FakeZeroconf.instances == []  # still no address: nothing to advertise
        net.addresses = ["192.168.1.40"]
        await until(lambda: FakeZeroconf.instances)
        assert advertised(FakeZeroconf.instances[0]) == {JARVIS_TYPE: ["192.168.1.40"], CONTROLLER_TYPE: ["192.168.1.40"]}
        assert svc.detail.startswith("advertising jarvis.local. on 192.168.1.40")
    finally:
        task.cancel()
        await svc.stop()


async def test_a_new_address_from_the_router_replaces_the_old_one(net):
    net.addresses = ["192.168.1.40"]
    svc = MdnsService(runtime())
    await svc.start()
    first = FakeZeroconf.instances[0]

    task = asyncio.create_task(svc.run())
    try:
        net.addresses = ["192.168.1.77"]
        await until(lambda: len(FakeZeroconf.instances) == 2)
        assert first.closed and first.registered == []  # the old address is withdrawn
        assert advertised(FakeZeroconf.instances[1])[CONTROLLER_TYPE] == ["192.168.1.77"]
    finally:
        task.cancel()
        await svc.stop()
    assert FakeZeroconf.instances[1].closed


async def test_a_network_error_is_retried_instead_of_crashing_the_service(net):
    net.addresses = ["192.168.1.40"]
    FakeZeroconf.failures = 2
    svc = MdnsService(runtime())
    await svc.start()  # must not raise: the supervisor would give up on mDNS after a few crashes
    assert svc.detail.startswith("could not advertise yet")

    task = asyncio.create_task(svc.run())
    try:
        await until(lambda: FakeZeroconf.instances)
        assert advertised(FakeZeroconf.instances[0])[JARVIS_TYPE] == ["192.168.1.40"]
        assert svc.detail.startswith("advertising")
    finally:
        task.cancel()
        await svc.stop()


async def test_nothing_is_advertised_when_bound_to_this_computer_only(net):
    net.addresses = ["192.168.1.40"]
    svc = MdnsService(runtime(host="127.0.0.1"))
    await svc.start()
    task = asyncio.create_task(svc.run())
    await asyncio.sleep(0.05)
    task.cancel()
    assert FakeZeroconf.instances == []
    assert svc.detail.startswith("not advertised")
