"""Find Core on the local network by mDNS.

Module: core_finder
Purpose: Browse for Core's ``_wiresploit-core._tcp.local.`` service, keep the
    Cores seen as CoreRecord values, and let the agent look one up by core_id.
Owner: node

Core's TXT record carries ``core_id``, ``api`` (``v1``) and ``events`` (the
port of Fluent Bit's HTTP input). Records are kept by service name behind a
lock; zeroconf calls the listener methods from its own thread.
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from zeroconf import ServiceBrowser, Zeroconf

LOG = logging.getLogger("node_agent.core_finder")

SERVICE_TYPE = "_wiresploit-core._tcp.local."
API_VERSION = "v1"
LOOKUP_TIMEOUT_MS = 3000


@dataclass(frozen=True)
class CoreRecord:
    """One Core: its id, its API address and, if known, its events address.

    ``core_id`` is ``""`` for a Core given by CORE_URL, until it first replies.
    """

    core_id: str
    url: str
    events_url: str | None = None


def _txt(info, key):
    value = (info.properties or {}).get(key.encode())
    return value.decode("utf-8", "replace") if value is not None else None


def record_from_info(info) -> CoreRecord | None:
    """Make a CoreRecord from a resolved ServiceInfo, or None if unusable."""
    core_id = _txt(info, "core_id")
    if not core_id or _txt(info, "api") != API_VERSION:
        return None
    addresses = info.parsed_addresses()
    # Prefer IPv4: it is what the other Node services use.
    ipv4 = [a for a in addresses if ":" not in a]
    host = (ipv4 or addresses or [None])[0]
    if host is None or not info.port:
        return None
    if ":" in host:
        host = f"[{host}]"
    events_url = None
    events = _txt(info, "events")
    if events and events.isdigit():
        events_url = f"http://{host}:{events}"
    return CoreRecord(
        core_id=core_id, url=f"http://{host}:{info.port}", events_url=events_url
    )


def fixed_core(core_url: str) -> CoreRecord:
    """The Core named by the CORE_URL setting. Its core_id is not known yet."""
    return CoreRecord(core_id="", url=core_url.rstrip("/"), events_url=None)


class CoreFinder:
    """Browses mDNS for Cores. Also the ServiceBrowser listener."""

    def __init__(self, zeroconf_factory=Zeroconf, clock=time.monotonic):
        self._zeroconf_factory = zeroconf_factory
        self._clock = clock
        self._browser_factory = ServiceBrowser
        self._lock = threading.Lock()
        self._records = {}  # service name -> (CoreRecord, time last added)
        self._zeroconf = None
        self._browser = None
        self.on_change: Callable[[], None] | None = None

    def start(self) -> None:
        """Start browsing. Does nothing when already started."""
        if self._zeroconf is not None:
            return
        self._zeroconf = self._zeroconf_factory()
        self._browser = self._browser_factory(self._zeroconf, SERVICE_TYPE, self)

    def stop(self) -> None:
        """Stop browsing and close zeroconf. Safe to call twice."""
        zeroconf, browser = self._zeroconf, self._browser
        self._zeroconf = self._browser = None
        if browser is not None:
            browser.cancel()
        if zeroconf is not None:
            zeroconf.close()

    def cores(self) -> list:
        """Every Core seen, the most recently added or updated first."""
        with self._lock:
            ordered = sorted(
                self._records.values(), key=lambda item: item[1], reverse=True
            )
        return [record for record, _ in ordered]

    def find(self, core_id: str) -> CoreRecord | None:
        """The record for ``core_id``, or None. Never returns another Core."""
        for record in self.cores():
            if record.core_id == core_id:
                return record
        return None

    # ServiceBrowser listener interface.
    def add_service(self, zc, type_, name) -> None:
        self._store(zc, type_, name)

    def update_service(self, zc, type_, name) -> None:
        self._store(zc, type_, name)

    def remove_service(self, zc, type_, name) -> None:
        with self._lock:
            removed = self._records.pop(name, None)
        if removed is not None:
            self._notify()

    def _store(self, zc, type_, name) -> None:
        info = zc.get_service_info(type_, name, LOOKUP_TIMEOUT_MS)
        if info is None:
            return  # lookup timed out: keep what we know
        record = record_from_info(info)
        with self._lock:
            if record is None:
                changed = self._records.pop(name, None) is not None
            else:
                self._records[name] = (record, self._clock())
                changed = True
        if changed:
            self._notify()

    def _notify(self) -> None:
        callback = self.on_change
        if callback is None:
            return
        try:
            callback()
        except Exception:  # a bad callback must not stop discovery
            LOG.exception("on_change callback failed")
