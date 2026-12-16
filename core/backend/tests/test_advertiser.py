"""Tests for the mDNS advertiser, with a fake zeroconf so no packet is sent."""
import asyncio

from app.node.advertiser import CoreAdvertiser

CORE_ID = "0b9c1c1e-5f0a-4f55-9d57-0a1b2c3d4e5f"


class FakeZeroconf:
    def __init__(self):
        self.calls = []

    async def async_register_service(self, info, *args, **kwargs):
        self.calls.append(("register", info))

    async def async_unregister_service(self, info):
        self.calls.append(("unregister", info))

    async def async_close(self):
        self.calls.append(("close", None))


def make(events_port=9880):
    fake = FakeZeroconf()
    return CoreAdvertiser(CORE_ID, 8000, events_port, zeroconf_factory=lambda: fake), fake


def test_service_info_fields():
    advertiser, _ = make(9880)
    info = advertiser.service_info()
    assert info.type == "_wiresploit-core._tcp.local."
    assert info.name == "Wiresploit Core 0b9c1c1e._wiresploit-core._tcp.local."
    assert info.port == 8000
    assert info.properties[b"core_id"] == CORE_ID.encode()
    assert info.properties[b"api"] == b"v1"
    assert info.properties[b"events"] == b"9880"


def test_start_registers_and_stop_unregisters():
    advertiser, fake = make()

    async def run():
        await advertiser.start()
        assert [c[0] for c in fake.calls] == ["register"]
        await advertiser.stop()

    asyncio.run(run())
    assert [c[0] for c in fake.calls] == ["register", "unregister", "close"]


def test_stop_without_start_does_nothing():
    advertiser, fake = make()
    asyncio.run(advertiser.stop())
    assert fake.calls == []


def test_failed_registration_closes_and_can_retry():
    fake = FakeZeroconf()
    attempts = []

    async def failing_register(info, *args, **kwargs):
        attempts.append(info)
        if len(attempts) == 1:
            raise OSError("no multicast interface")

    fake.async_register_service = failing_register
    advertiser = CoreAdvertiser(CORE_ID, 8000, 9880, zeroconf_factory=lambda: fake)

    async def run():
        try:
            await advertiser.start()
        except OSError:
            pass
        else:
            raise AssertionError("start() should raise")
        assert fake.calls == [("close", None)]
        await advertiser.start()

    asyncio.run(run())
    assert len(attempts) == 2
