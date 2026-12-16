"""Paired Nodes: their tokens and LED colours, kept in the data folder.

The file is JSON, ``{"version": 1, "nodes": [...]}``, mode 600, and is
replaced atomically so a crash never leaves a half-written file.
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

PALETTE: tuple[str, ...] = (
    "red",
    "green",
    "blue",
    "yellow",
    "cyan",
    "magenta",
    "orange",
    "purple",
)
FILE_VERSION = 1
TOUCH_SAVE_INTERVAL_S = 30.0


def utc_now() -> str:
    """Return the current time as an ISO 8601 UTC string."""
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class PairedNode:
    """One paired Node."""

    node_id: str
    name: str
    address: str
    token: str = field(repr=False)
    led_color: str
    paired_at: str
    last_seen: str


def pick_color(paired: list[PairedNode]) -> str:
    """Return the first palette colour no Node uses.

    When all colours are taken, return the colour of the Node that has been
    offline the longest (oldest ``last_seen``).
    """
    used = {node.led_color for node in paired}
    for color in PALETTE:
        if color not in used:
            return color
    oldest = min(paired, key=lambda node: node.last_seen)
    return oldest.led_color


class PairingStore:
    """The paired Nodes, loaded from and saved to one JSON file."""

    def __init__(
        self,
        path: Path,
        clock: Callable[[], str] = utc_now,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._path = Path(path)
        self._clock = clock
        self._monotonic = monotonic
        self._lock = threading.Lock()
        self._nodes: dict[str, PairedNode] = {}
        self._last_save = float("-inf")
        self._load()

    def get(self, node_id: str) -> PairedNode | None:
        """Return the paired Node with ``node_id``, or None."""
        with self._lock:
            return self._nodes.get(node_id)

    def all(self) -> list[PairedNode]:
        """Return every paired Node."""
        with self._lock:
            return list(self._nodes.values())

    def by_token(self, token: str) -> PairedNode | None:
        """Return the paired Node that owns ``token``, or None."""
        with self._lock:
            found = None
            for node in self._nodes.values():
                # No early exit: every token is compared.
                if hmac.compare_digest(node.token.encode(), token.encode()):
                    found = node
            return found

    def add(
        self,
        node_id: str,
        name: str,
        address: str,
        token: str | None = None,
        led_color: str | None = None,
    ) -> PairedNode:
        """Pair a Node and save.

        The token and LED colour are made here unless the caller already sent
        them to the Node and passes the same values.
        """
        with self._lock:
            now = self._clock()
            node = PairedNode(
                node_id=node_id,
                name=name,
                address=address,
                token=token or secrets.token_urlsafe(32),
                led_color=led_color
                or pick_color(
                    [n for n in self._nodes.values() if n.node_id != node_id]
                ),
                paired_at=now,
                last_seen=now,
            )
            previous = self._nodes.get(node_id)
            self._nodes[node_id] = node
            try:
                self._save()
            except OSError:
                if previous is None:
                    del self._nodes[node_id]
                else:
                    self._nodes[node_id] = previous
                raise
            return node

    def touch(self, node_id: str, address: str | None = None) -> None:
        """Record a heartbeat: update ``last_seen`` and move the address.

        The file is saved at most once every 30 s, unless the address changed.
        """
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                return
            moved = address is not None and address != node.address
            updated = replace(node, last_seen=self._clock())
            if moved:
                updated = replace(updated, address=address)
            self._nodes[node_id] = updated
            if moved or self._monotonic() - self._last_save >= TOUCH_SAVE_INTERVAL_S:
                self._save()

    def remove(self, node_id: str) -> bool:
        """Unpair a Node. Return False when it was not paired."""
        with self._lock:
            if node_id not in self._nodes:
                return False
            previous = self._nodes.pop(node_id)
            try:
                self._save()
            except OSError:
                self._nodes[node_id] = previous
                raise
            return True

    def _load(self) -> None:
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        data = json.loads(raw)
        for entry in data.get("nodes", []):
            node = PairedNode(**entry)
            self._nodes[node.node_id] = node

    def _save(self) -> None:
        """Write the file through a temp file in the same folder."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": FILE_VERSION,
            "nodes": [asdict(node) for node in self._nodes.values()],
        }
        fd, temp_name = tempfile.mkstemp(
            dir=self._path.parent, prefix=self._path.name + ".", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp_name, 0o600)
            os.replace(temp_name, self._path)
        except BaseException:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass
            raise
        self._last_save = self._monotonic()
