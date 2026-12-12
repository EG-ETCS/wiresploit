"""Session: its models and its index schema.

A session is one recording, from Start to Stop:

    configured --start--> running --stop--> stopped
        \\
         `-- replaced by a newer setup before it started --> cancelled
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from app.ids import ID_PATTERN
from app.models.dut import NAME_MAX, Dut
from app.models.node import NodeStatus

# Elasticsearch index and its schema. A session document holds exactly these
# fields ("strict": anything else is refused). The DUT's details live in
# wiresploit-dut (linked by dut_id); the nodes are not stored at all.
SESSION_INDEX = "wiresploit-session"
SESSION_MAPPINGS = {
    "dynamic": "strict",
    "properties": {
        "analyst": {"type": "keyword"},
        "dut_id": {"type": "keyword"},
        "ended_at": {"type": "date_nanos"},       # set when Stop is pressed
        "event_count": {"type": "long"},          # counted in wiresploit-event ~12 s after Stop
        "name": {"type": "text"},
        "performance": {"type": "flattened"},     # {} for now
        "session_id": {"type": "keyword"},
        "started_at": {"type": "date_nanos"},     # set when Start is pressed
        "status": {"type": "keyword"},
    },
}


class SessionStatus(str, Enum):
    CONFIGURED = "configured"
    RUNNING = "running"
    STOPPED = "stopped"
    CANCELLED = "cancelled"


OPEN_STATUSES = (SessionStatus.CONFIGURED, SessionStatus.RUNNING)


class SessionInput(BaseModel):
    """Body of POST /sessions. The Core makes the session_id."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=NAME_MAX)
    # Required: every session records who ran it (blank or spaces are refused).
    analyst: str = Field(min_length=1, max_length=NAME_MAX)
    dut_id: str = Field(pattern=ID_PATTERN)


class SessionNode(BaseModel):
    node_id: str
    address: str


class SessionRecord(BaseModel):
    """One document in wiresploit-session, field for field the index schema."""

    session_id: str
    name: str
    analyst: str
    dut_id: str
    status: SessionStatus
    started_at: datetime | None = None
    ended_at: datetime | None = None
    event_count: int | None = None
    performance: dict = Field(default_factory=dict)

    def node_payload(self) -> dict:
        """The session block of the JSON sent to every node."""
        return {"session_id": self.session_id, "name": self.name, "analyst": self.analyst}


class Session(SessionRecord):
    """A session as the API returns it: the stored record, plus its DUT (read
    from wiresploit-dut) and its nodes: the ones sent Start, recording or
    being tried again (kept by the Backend in memory, never stored)."""

    dut: Dut
    nodes: list[SessionNode] = []


class CurrentSession(BaseModel):
    """GET /sessions/current: the session (if any) and every configured node's state."""

    session: Session | None
    nodes: list[NodeStatus]


class NodeResultOut(BaseModel):
    node_id: str
    ok: bool
    error: str | None = None


class SessionSetup(BaseModel):
    """POST /sessions: the saved session and how each node took its info."""

    session: Session
    nodes: list[NodeResultOut]


class SessionEvents(BaseModel):
    """GET /sessions/{id}/events: the session's events stored so far, in time
    order, in the same form as the live stream. truncated: there are more
    than were returned (only the first are returned)."""

    session_id: str
    events: list[dict]
    truncated: bool


class StopResult(BaseModel):
    session: Session
    nodes: list[NodeResultOut]


# --- Stored sessions (File > Open session) ------------------------------------------


class StoredSession(SessionRecord):
    """GET /sessions: one completed session (stopped, events counted).

    It comes with its DUT; dut is null if its DUT document is gone.
    """

    dut: Dut | None


class SummaryBus(BaseModel):
    """One bus of a Node in a session summary, with the protocols seen on it."""

    # "" for events recorded without a bus name
    bus_name: str
    protocols: list[str]


class SummaryNode(BaseModel):
    """One Node in a session summary, with its buses."""

    node_id: str
    buses: list[SummaryBus]


class SessionSummary(BaseModel):
    """GET /sessions/{id}/summary: the Nodes and buses that recorded a session.

    Worked out from the session's events, since the Nodes are never stored.
    bus_errors: events whose decode had an error (psf.error true).
    """

    session_id: str
    capture_nodes: list[SummaryNode]
    bus_errors: int


class EventPage(BaseModel):
    """GET /sessions/{id}/events/page: one page of a session's events.

    The events are in time order. previous / next are cursors for the pages
    before and after this one; null when there is none. total: how many
    stored events match (the whole session when not filtered), copies of a
    resent event included.
    """

    session_id: str
    events: list[dict]
    previous: str | None
    next: str | None
    total: int


class EventTypeCount(BaseModel):
    """One event type of a session and how many events it has."""

    event_type: str
    count: int


class EventTypeCounts(BaseModel):
    """GET /sessions/{id}/event-types: the event types a session has.

    With how many events of each, so the filter offers only what is there.
    """

    session_id: str
    event_types: list[EventTypeCount]


class DeleteResult(BaseModel):
    """DELETE /sessions/{id}: the session record is gone, and so are its events."""

    session_id: str
    deleted_events: int


@dataclass(frozen=True)
class EventFilter:
    """Which of a session's events a page or a count takes (C-18).

    Attributes:
        event_types: Only these types; None for all, empty for none.
        exclude_types: None of these types (the web application's filter:
            the types turned off).
    """

    event_types: tuple[str, ...] | None = None
    exclude_types: tuple[str, ...] = ()


@dataclass(frozen=True)
class PageRequest:
    """Which page of a session's events to read (C-17).

    With no position (after, before or is_newest_page) it is the first page.

    Attributes:
        size: The most events in the page.
        after: Sort position to continue after (a decoded cursor).
        before: Sort position to read back from (a decoded cursor).
        is_newest_page: Read the newest page.
        event_filter: Which event types to take.
    """

    size: int
    after: list | None = None
    before: list | None = None
    is_newest_page: bool = False
    event_filter: EventFilter = field(default_factory=EventFilter)
