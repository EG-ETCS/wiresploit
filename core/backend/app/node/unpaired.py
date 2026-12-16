"""Nodes that announced themselves and are not paired yet.

A Node sends ``POST /api/v1/nodes/announce`` every 5 s while it has no
pairing. An entry expires 30 s after its last announce, so a Node that was
unplugged leaves the "Not paired" list by itself. The list is in memory only
and holds at most 256 Nodes (the one heard longest ago is dropped).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

TTL_S = 30.0
MAX_ENTRIES = 256


class UnpairedNodes:
    """The unpaired Nodes seen in the last ``ttl_s`` seconds."""

    def __init__(
        self,
        ttl_s: float = TTL_S,
        clock: Callable[[], float] = time.monotonic,
        max_entries: int = MAX_ENTRIES,
    ):
        self._ttl_s = ttl_s
        self._clock = clock
        self._seen: dict[str, dict[str, Any]] = {}
        self._max_entries = max_entries

    def announce(self, node_id: str, name: str, address: str) -> None:
        """Add a Node or refresh its entry. At the size limit the entry heard
        longest ago is dropped."""
        self._expire()
        self._seen.pop(node_id, None)  # a refresh moves it to the newest place
        while len(self._seen) >= self._max_entries:
            del self._seen[next(iter(self._seen))]
        self._seen[node_id] = {
            "node_id": node_id,
            "name": name,
            "address": address,
            "at": self._clock(),
        }

    def list(self) -> list[dict[str, Any]]:
        """Return the live entries with ``seen_s_ago``, oldest announce last."""
        self._expire()
        now = self._clock()
        return [
            {
                "node_id": e["node_id"],
                "name": e["name"],
                "address": e["address"],
                "seen_s_ago": round(now - e["at"], 1),
            }
            for e in self._seen.values()
        ]

    def get(self, node_id: str) -> dict[str, Any] | None:
        """Return the entry for ``node_id``, or None when absent or expired."""
        self._expire()
        entry = self._seen.get(node_id)
        if entry is None:
            return None
        return {
            "node_id": entry["node_id"],
            "name": entry["name"],
            "address": entry["address"],
            "seen_s_ago": round(self._clock() - entry["at"], 1),
        }

    def remove(self, node_id: str) -> None:
        """Forget a Node, for example once it is paired."""
        self._seen.pop(node_id, None)

    def _expire(self) -> None:
        now = self._clock()
        for node_id in [
            n for n, e in self._seen.items() if now - e["at"] > self._ttl_s
        ]:
            del self._seen[node_id]
