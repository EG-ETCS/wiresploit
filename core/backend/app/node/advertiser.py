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

log = logging.getLogger(__name__)


class CoreAdvertiser:
    """Registers and removes Core's mDNS service record."""

    def __init__(
        self,
        core_id: str,
        api_port: int,
        events_port: int,
        zeroconf_factory=AsyncZeroconf,
    ) -> None:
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
        addresses = [
            ip.ip
            for adapter in ifaddr.get_adapters()
            for ip in adapter.ips
            if ip.is_IPv4 and not ip.ip.startswith("127.")
        ]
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
