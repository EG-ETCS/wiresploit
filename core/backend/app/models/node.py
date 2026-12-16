"""Node: what the session and node modules share about a node."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from pydantic import BaseModel


@dataclass(frozen=True, slots=True)
class NodeTarget:
    """A configured node and where to reach its Node Agent."""

    node_id: str
    address: str  # base URL, e.g. http://10.0.0.11:9000
    # The Node's own token; None means the shared one. Not in repr: logs show targets.
    token: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class NodeResult:
    """How one node answered one command."""

    node_id: str
    ok: bool
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"node_id": self.node_id, "ok": self.ok, "error": self.error}


class NodeState(str, Enum):
    """Where a node is, as far as the Core knows.

    online     configured, no session info sent yet (or the last session ended)
    ready      accepted the session + DUT info of session_id
    recording  accepted start for session_id
    error      the last command failed; see error

    Today these come only from the answers to the Core's own commands, because
    nodes do not report anything yet. When nodes send acks and heartbeats, the
    Node Router records them through NodeService.record() and the UI shows them
    without any other change.
    """

    ONLINE = "online"
    READY = "ready"
    RECORDING = "recording"
    ERROR = "error"


class NodeStatus(BaseModel):
    node_id: str
    state: NodeState
    session_id: str | None = None
    error: str | None = None
    capabilities: list[dict[str, Any]] | None = None
    capabilities_rev: str | None = None
