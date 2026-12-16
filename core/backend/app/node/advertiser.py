"""Advertise Core on the local network by mDNS so Nodes can find it.

Service type ``_wiresploit-core._tcp.local.``. The TXT record carries the
``core_id``, the API version and the port of Fluent Bit's HTTP input.
"""
from __future__ import annotations

import logging

import ifaddr
from zeroconf import ServiceInfo
from zeroconf.asyncio import AsyncZeroconf

SERVICE_TYPE = "_wiresploit-core._tcp.local."
API_VERSION = "v1"

# Interfaces that only a container host or a VM bridge has: a Node on the LAN
# cannot reach an address on them.
VIRTUAL_PREFIXES = ("docker", "br-", "veth", "virbr")

log = logging.getLogger(__name__)


def advertised_addresses(adapters, only: list[str] | None = None) -> list[str]:
    """The IPv4 addresses to put in the service record.

    Loopback and the addresses of virtual interfaces (docker, br-, veth,
    virbr) are left out. ``only`` (WIRESPLOIT_MDNS_INTERFACES) names the
    interfaces to use instead; an empty or missing list means every real one.
    """
    addresses = []
    for adapter in adapters:
        name = adapter.name
        if only:
            if name not in only:
                continue
        elif name.startswith(VIRTUAL_PREFIXES):
            continue
        addresses.extend(
            ip.ip
            for ip in adapter.ips
            if ip.is_IPv4 and not ip.ip.startswith("127.")
        )
    return addresses


class CoreAdvertiser:
    """Registers and removes Core's mDNS service record."""

    def __init__(
        self,
        core_id: str,
        api_port: int,
        events_port: int,
        zeroconf_factory=AsyncZeroconf,
        interfaces: list[str] | None = None,
        adapters=ifaddr.get_adapters,
    ) -> None:
        self._interfaces = interfaces
        self._adapters = adapters
        self._core_id = core_id
        self._api_port = api_port
        self._events_port = events_port
        self._zeroconf_factory = zeroconf_factory
        self._zeroconf = None
        self._info: ServiceInfo | None = None

    def service_info(self, addresses: list[str] | None = None) -> ServiceInfo:
        """Build the service record. ``addresses`` are IPv4 strings, if known."""
        short = self._core_id[:8]
        return ServiceInfo(
            SERVICE_TYPE,
            f"Wiresploit Core {short}.{SERVICE_TYPE}",
            port=self._api_port,
            properties={
                "core_id": self._core_id,
                "api": API_VERSION,
                "events": str(self._events_port),
            },
            server=f"wiresploit-core-{short}.local.",
            parsed_addresses=addresses or None,
        )

    async def start(self) -> None:
        """Register the service. Does nothing when already started."""
        if self._zeroconf is not None:
            return
        # zeroconf picks the interfaces; the local addresses go in the record.
        addresses = advertised_addresses(self._adapters(), self._interfaces)
        self._info = self.service_info(addresses)
        zeroconf = self._zeroconf_factory()
        try:
            await zeroconf.async_register_service(self._info)
        except BaseException:
            self._info = None
            await zeroconf.async_close()
            raise
        self._zeroconf = zeroconf
        log.info("mDNS advertising %s on port %d", SERVICE_TYPE, self._api_port)

    async def stop(self) -> None:
        """Unregister the service and close zeroconf. Safe to call twice."""
        if self._zeroconf is None:
            return
        zeroconf, info = self._zeroconf, self._info
        self._zeroconf = self._info = None
        await zeroconf.async_unregister_service(info)
        await zeroconf.async_close()
