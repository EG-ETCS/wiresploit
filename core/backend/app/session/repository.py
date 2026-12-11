"""Repositories of the session module, in Elasticsearch:
saved DUTs (wiresploit-dut), session records (wiresploit-session), and a
session's events (wiresploit-event, written by Fluent Bit): counted, read
whole or page by page, summarised, and deleted with their session. Core
never writes an event.

The Elasticsearch* classes are the real ones. The InMemory* classes have the
same methods and are used by the tests. Models and index schemas live in
app/models/.
"""

from __future__ import annotations

from typing import Protocol

from app.database import ElasticsearchStore
from app.session.event_search import build_search_plan, compile_search
from app.models.dut import DUT_INDEX, DUT_MAPPINGS, Dut
from app.models.event import EVENT_INDEX, iso_to_ns
from app.models.session import (
    OPEN_STATUSES,
    SESSION_INDEX,
    SESSION_MAPPINGS,
    EventFilter,
    SessionRecord,
    SessionStatus,
)

DUT_LIST_LIMIT = 1000
# Every event of the session, of any type.
NO_FILTER = EventFilter()
# {node_id: {bus_name: [protocol, ...]}}: what a session's events show.
NodeBuses = dict[str, dict[str, list[str]]]
OPEN_SESSION_LIMIT = 50
UNCOUNTED_SESSION_LIMIT = 50
# The most completed sessions File > Open session lists, newest first.
STORED_SESSION_LIMIT = 1000
# The most stored events returned for one session (the live timeline reloads
# them after a page reload); a longer session is cut here, keeping the first.
SESSION_EVENT_LIMIT = 100_000


# --- DUT ----------------------------------------------------------------------------

class DutRepository(Protocol):
    async def create(self, dut: Dut) -> bool: ...
    async def get(self, dut_id: str) -> Dut | None: ...
    async def list_all(self, limit: int = DUT_LIST_LIMIT) -> list[Dut]: ...


class ElasticsearchDutRepository:
    def __init__(self, store: ElasticsearchStore):
        self._store = store

    async def create(self, dut: Dut) -> bool:
        await self._store.ensure_index(DUT_INDEX, DUT_MAPPINGS)
        return await self._store.create(DUT_INDEX, dut.dut_id, dut.model_dump(mode="json"))

    async def get(self, dut_id: str) -> Dut | None:
        await self._store.ensure_index(DUT_INDEX, DUT_MAPPINGS)
        source = await self._store.get(DUT_INDEX, dut_id)
        return Dut.model_validate(source) if source else None

    async def list_all(self, limit: int = DUT_LIST_LIMIT) -> list[Dut]:
        """Read the newest saved DUTs, at most limit."""
        await self._store.ensure_index(DUT_INDEX, DUT_MAPPINGS)
        sources = await self._store.search(
            DUT_INDEX, {"match_all": {}}, [{"updated_at": "desc"}], limit
        )
        return [Dut.model_validate(source) for source in sources]


class InMemoryDutRepository:
    def __init__(self):
        self.items: dict[str, Dut] = {}

    async def create(self, dut: Dut) -> bool:
        if dut.dut_id in self.items:
            return False
        self.items[dut.dut_id] = dut
        return True

    async def get(self, dut_id: str) -> Dut | None:
        return self.items.get(dut_id)

    async def list_all(self, limit: int = DUT_LIST_LIMIT) -> list[Dut]:
        """Same as the Elasticsearch repository, in memory (tests)."""
        newest = sorted(
            self.items.values(), key=lambda dut: dut.updated_at, reverse=True
        )
        return newest[:limit]


# --- Session ------------------------------------------------------------------------

class SessionRepository(Protocol):
    async def create(self, session: SessionRecord) -> bool: ...
    async def save(self, session: SessionRecord) -> None: ...
    async def get(self, session_id: str) -> SessionRecord | None: ...
    async def find_open(self) -> list[SessionRecord]: ...
    async def find_uncounted(self) -> list[SessionRecord]: ...
    async def find_stored(self) -> list[SessionRecord]:
        """Completed sessions, newest first."""
        ...

    async def delete(self, session_id: str) -> bool:
        """Delete one session record; False if it was not there."""
        ...


def _build_stored_sessions_query() -> dict:
    """Completed sessions: stopped, and their events counted (C-07)."""
    return {
        "bool": {
            "filter": [
                {"term": {"status": SessionStatus.STOPPED.value}},
                {"exists": {"field": "event_count"}},
            ]
        }
    }


class ElasticsearchSessionRepository:
    def __init__(self, store: ElasticsearchStore):
        self._store = store

    async def create(self, session: SessionRecord) -> bool:
        await self._store.ensure_index(SESSION_INDEX, SESSION_MAPPINGS)
        return await self._store.create(
            SESSION_INDEX, session.session_id, session.model_dump(mode="json")
        )

    async def save(self, session: SessionRecord) -> None:
        await self._store.ensure_index(SESSION_INDEX, SESSION_MAPPINGS)
        await self._store.put(SESSION_INDEX, session.session_id, session.model_dump(mode="json"))

    async def get(self, session_id: str) -> SessionRecord | None:
        await self._store.ensure_index(SESSION_INDEX, SESSION_MAPPINGS)
        source = await self._store.get(SESSION_INDEX, session_id)
        return SessionRecord.model_validate(source) if source else None

    async def find_open(self) -> list[SessionRecord]:
        """Sessions set up or recording. The Session Service keeps at most one
        set up at a time, so there is nothing to order them by."""
        await self._store.ensure_index(SESSION_INDEX, SESSION_MAPPINGS)
        query = {"terms": {"status": [status.value for status in OPEN_STATUSES]}}
        sources = await self._store.search(SESSION_INDEX, query, None, OPEN_SESSION_LIMIT)
        return [SessionRecord.model_validate(source) for source in sources]

    async def find_uncounted(self) -> list[SessionRecord]:
        """Stopped sessions whose events are not counted yet (event_count null)."""
        await self._store.ensure_index(SESSION_INDEX, SESSION_MAPPINGS)
        query = {
            "bool": {
                "filter": [{"term": {"status": SessionStatus.STOPPED.value}}],
                "must_not": [{"exists": {"field": "event_count"}}],
            }
        }
        sources = await self._store.search(SESSION_INDEX, query, None, UNCOUNTED_SESSION_LIMIT)
        return [SessionRecord.model_validate(source) for source in sources]

    async def find_stored(self) -> list[SessionRecord]:
        """Find the completed sessions, newest first (by started_at).

        Returns:
            At most STORED_SESSION_LIMIT stopped and counted sessions.

        Raises:
            StorageUnavailable: If Elasticsearch cannot answer.
        """
        await self._store.ensure_index(SESSION_INDEX, SESSION_MAPPINGS)
        sources = await self._store.search(
            SESSION_INDEX,
            _build_stored_sessions_query(),
            [{"started_at": "desc"}],
            STORED_SESSION_LIMIT,
        )
        return [SessionRecord.model_validate(source) for source in sources]

    async def delete(self, session_id: str) -> bool:
        """Delete one session record.

        Args:
            session_id: The session to delete.

        Returns:
            False if it was not there.

        Raises:
            StorageUnavailable: If Elasticsearch cannot answer.
        """
        await self._store.ensure_index(SESSION_INDEX, SESSION_MAPPINGS)
        return await self._store.delete(SESSION_INDEX, session_id)


class InMemorySessionRepository:
    def __init__(self):
        self.items: dict[str, SessionRecord] = {}

    async def create(self, session: SessionRecord) -> bool:
        if session.session_id in self.items:
            return False
        self.items[session.session_id] = session
        return True

    async def save(self, session: SessionRecord) -> None:
        self.items[session.session_id] = session

    async def get(self, session_id: str) -> SessionRecord | None:
        return self.items.get(session_id)

    async def find_open(self) -> list[SessionRecord]:
        return [s for s in reversed(self.items.values()) if s.status in OPEN_STATUSES]

    async def find_uncounted(self) -> list[SessionRecord]:
        return [s for s in self.items.values()
                if s.status is SessionStatus.STOPPED and s.event_count is None]

    async def find_stored(self) -> list[SessionRecord]:
        """Same as the Elasticsearch repository, in memory (tests)."""
        stored = [
            s
            for s in self.items.values()
            if s.status is SessionStatus.STOPPED and s.event_count is not None
        ]
        stored.sort(key=lambda s: s.started_at, reverse=True)
        return stored[:STORED_SESSION_LIMIT]

    async def delete(self, session_id: str) -> bool:
        """Same as the Elasticsearch repository, in memory (tests)."""
        return self.items.pop(session_id, None) is not None


# --- Events (read-only) -----------------------------------------------------------

class EventRepository(Protocol):
    async def count_for_session(self, session_id: str) -> int: ...

    async def count_by_session(self, session_ids: list[str]) -> dict[str, int]:
        """{session_id: number of events} for each of these sessions."""
        ...

    async def list_for_session(self, session_id: str) -> tuple[list[dict], bool]: ...
    async def search_for_session(self, session_id: str, query: str) -> tuple[list[dict], bool]: ...
    async def psf_keys_for_session(self, session_id: str) -> list[str]: ...
    async def read_page(
        self,
        session_id: str,
        size: int,
        search_after: list | None,
        is_backwards: bool,
        event_filter: EventFilter = NO_FILTER,
    ) -> list[dict]:
        """One page of matching hits, each with "_source" and "sort"."""
        ...

    async def count_matching(
        self, session_id: str, event_filter: EventFilter = NO_FILTER
    ) -> int:
        """How many of the session's events match."""
        ...

    async def read_event_types(self, session_id: str) -> dict[str, int]:
        """{event_type: number of events} for the session."""
        ...

    async def read_summary(self, session_id: str) -> tuple[NodeBuses, int]:
        """The session's Nodes, buses and protocols, and its decode errors."""
        ...

    async def delete_for_session(self, session_id: str) -> int:
        """Delete every event of the session; how many were deleted."""
        ...


# The order of a session's events, one position per event: time, then Node,
# then the event's own ID (D-29), so search_after continues exactly where a
# page stopped. Copies of a resent event share all three (see the service).
PAGE_SORT_FIELDS = ("timestamp", "node_id", "psf.event_id")


def _build_page_sort(is_backwards: bool) -> list[dict]:
    order = "desc" if is_backwards else "asc"
    timestamp, node_id, event_id = PAGE_SORT_FIELDS
    # Missing IDs sort last in time order, so first when reading backwards.
    missing = "_first" if is_backwards else "_last"
    return [
        {timestamp: order},
        {node_id: order},
        {event_id: {"order": order, "missing": missing}},
    ]


# The most event types a session is expected to have (onboard, network,
# injection today); the filter offers each one found.
EVENT_TYPE_LIMIT = 50

# What the Open session dialog shows about the Nodes and errors of a session.
SUMMARY_AGGS = {
    "nodes": {
        "terms": {"field": "node_id", "size": 100, "order": {"_key": "asc"}},
        "aggs": {
            "buses": {
                "terms": {
                    "field": "psf.bus_name",
                    "size": 100,
                    "missing": "",
                    "order": {"_key": "asc"},
                },
                "aggs": {
                    "protocols": {
                        "terms": {
                            "field": "protocol",
                            "size": 10,
                            "order": {"_key": "asc"},
                        }
                    }
                },
            }
        },
    },
    # psf is flattened, so the boolean is stored as the string "true".
    "bus_errors": {"filter": {"term": {"psf.error": "true"}}},
}


def _session_events_query(session_id: str) -> dict:
    """Fluent Bit may have created the index, so session_id may be a keyword
    field or a text field with a .keyword sub-field; an exact match on either."""
    return {
        "bool": {
            "should": [
                {"term": {"session_id": session_id}},
                {"term": {"session_id.keyword": session_id}},
            ],
            "minimum_should_match": 1,
        }
    }


def _build_event_type_terms(names: list[str]) -> dict:
    return {
        "bool": {
            "should": [
                {"terms": {"event_type": names}},
                {"terms": {"event_type.keyword": names}},
            ],
            "minimum_should_match": 1,
        }
    }


def _build_matching_events_query(session_id: str, event_filter: EventFilter) -> dict:
    """Build the query for the session's events that pass the filter."""
    query = _session_events_query(session_id)
    event_types = event_filter.event_types
    exclude_types = event_filter.exclude_types
    if event_types is None and not exclude_types:
        return query
    combined: dict = {"filter": [query]}
    if event_types is not None:
        combined["filter"].append(_build_event_type_terms(list(event_types)))
    if exclude_types:
        combined["must_not"] = [_build_event_type_terms(list(exclude_types))]
    return {"bool": combined}


class ElasticsearchEventRepository:
    def __init__(self, store: ElasticsearchStore):
        self._store = store

    async def count_for_session(self, session_id: str) -> int:
        """How many events in wiresploit-event carry this session_id."""
        return await self._store.count(EVENT_INDEX, _session_events_query(session_id))

    async def count_by_session(self, session_ids: list[str]) -> dict[str, int]:
        """Count the events of several sessions with one aggregation (C-21).

        Exact: the terms aggregation has one bucket per session asked for, so
        no shard leaves one out. It reads session_id as a keyword field, which
        the strict wiresploit-event mapping makes it (D-29).

        Args:
            session_ids: The sessions to count.

        Returns:
            {session_id: number of events}, 0 for a session with none.

        Raises:
            StorageUnavailable: If Elasticsearch cannot answer.
        """
        if not session_ids:
            return {}
        aggregations = await self._store.aggregate(
            EVENT_INDEX,
            {"terms": {"session_id": session_ids}},
            {"sessions": {"terms": {"field": "session_id", "size": len(session_ids)}}},
        )
        buckets = (aggregations or {}).get("sessions", {}).get("buckets", [])
        counts = {bucket["key"]: bucket["doc_count"] for bucket in buckets}
        return {session_id: counts.get(session_id, 0) for session_id in session_ids}

    async def list_for_session(self, session_id: str) -> tuple[list[dict], bool]:
        """The session's stored events (as stored), in time order (timestamp,
        then node_id, like the live timeline), up to SESSION_EVENT_LIMIT.
        Returns (events, truncated)."""
        sort = [{"timestamp": "asc"}, {"node_id": "asc"}]
        return await self._store.scan(
            EVENT_INDEX, _session_events_query(session_id), sort, SESSION_EVENT_LIMIT
        )

    async def search_for_session(self, session_id: str, query: str) -> tuple[list[dict], bool]:
        """Search the session using ES filters; limit returned matches, not input events."""
        candidate, verify = build_search_plan(query)
        scoped = {"bool": {"filter": [_session_events_query(session_id), candidate]}}
        sort = [{"timestamp": "asc"}, {"node_id": "asc"}]
        if verify is None:
            return await self._store.scan(EVENT_INDEX, scoped, sort, SESSION_EVENT_LIMIT)

        # Compatibility for source-only fields and legacy all-value searches.
        # Stream candidates rather than loading the first 100,000 events.
        matches = []
        stream = self._store.scan_all(EVENT_INDEX, scoped, sort)
        try:
            async for source in stream:
                if verify(source):
                    if len(matches) == SESSION_EVENT_LIMIT:
                        return matches, True
                    matches.append(source)
        finally:
            await stream.aclose()
        return matches, False

    async def psf_keys_for_session(self, session_id: str) -> list[str]:
        """Collect every flattened PSF key used by the session's events."""
        keys: set[str] = set()
        async for source in self._store.scan_all(
            EVENT_INDEX,
            _session_events_query(session_id),
            [{"timestamp": "asc"}, {"node_id": "asc"}],
            source_includes=["psf"],
        ):
            _collect_psf_keys(source.get("psf"), keys)
        return sorted(keys)

    async def read_page(
        self,
        session_id: str,
        size: int,
        search_after: list | None,
        is_backwards: bool,
        event_filter: EventFilter = NO_FILTER,
    ) -> list[dict]:
        """Read one page of a session's events from wiresploit-event.

        Args:
            session_id: The session to read.
            size: The most hits to return.
            search_after: Sort position to continue after; None from the start.
            is_backwards: Read in reverse time order (the page before a
                position, or the newest page).
            event_filter: Which event types to take.

        Returns:
            Hits, each with "_source" and "sort", in the order read.

        Raises:
            StorageUnavailable: If Elasticsearch cannot answer.
        """
        return await self._store.search_hits(
            EVENT_INDEX,
            _build_matching_events_query(session_id, event_filter),
            _build_page_sort(is_backwards),
            size,
            search_after,
        )

    async def count_matching(
        self, session_id: str, event_filter: EventFilter = NO_FILTER
    ) -> int:
        """Count the session's events that pass the filter (see read_page).

        Raises:
            StorageUnavailable: If Elasticsearch cannot answer.
        """
        return await self._store.count(
            EVENT_INDEX, _build_matching_events_query(session_id, event_filter)
        )

    async def read_event_types(self, session_id: str) -> dict[str, int]:
        """Read the event types of a session with an aggregation.

        Returns:
            {event_type: number of events}, by name.

        Raises:
            StorageUnavailable: If Elasticsearch cannot answer.
        """
        aggs = await self._store.aggregate(
            EVENT_INDEX,
            _session_events_query(session_id),
            {
                "types": {
                    "terms": {
                        "field": "event_type",
                        "size": EVENT_TYPE_LIMIT,
                        "order": {"_key": "asc"},
                    }
                }
            },
        )
        if not aggs:
            return {}
        buckets = aggs["types"]["buckets"]
        return {bucket["key"]: int(bucket["doc_count"]) for bucket in buckets}

    async def read_summary(self, session_id: str) -> tuple[NodeBuses, int]:
        """Read a session's Nodes, buses and decode errors with aggregations.

        Returns:
            ({node_id: {bus_name: [protocol, ...]}}, events with a decode error).

        Raises:
            StorageUnavailable: If Elasticsearch cannot answer.
        """
        aggs = await self._store.aggregate(
            EVENT_INDEX, _session_events_query(session_id), SUMMARY_AGGS
        )
        if not aggs:
            return {}, 0
        nodes = {
            node["key"]: {
                bus["key"]: [
                    protocol["key"] for protocol in bus["protocols"]["buckets"]
                ]
                for bus in node["buses"]["buckets"]
            }
            for node in aggs["nodes"]["buckets"]
        }
        return nodes, int(aggs["bus_errors"]["doc_count"])

    async def delete_for_session(self, session_id: str) -> int:
        """Delete every event of the session (C-16).

        Returns:
            How many events were deleted.

        Raises:
            StorageUnavailable: If Elasticsearch cannot answer, or did not
                delete every event.
        """
        return await self._store.delete_by_query(
            EVENT_INDEX, _session_events_query(session_id)
        )


class InMemoryEventRepository:
    def __init__(self):
        self.counts: dict[str, int] = {}
        self.events: dict[str, list[dict]] = {}

    async def count_for_session(self, session_id: str) -> int:
        return self.counts.get(session_id, 0)

    async def count_by_session(self, session_ids: list[str]) -> dict[str, int]:
        """Same as the Elasticsearch repository, in memory (tests)."""
        return {
            session_id: self.counts.get(session_id, 0) for session_id in session_ids
        }

    async def list_for_session(self, session_id: str) -> tuple[list[dict], bool]:
        return list(self.events.get(session_id, [])), False

    async def search_for_session(self, session_id: str, query: str) -> tuple[list[dict], bool]:
        matches_query = compile_search(query)
        matches = [source for source in self.events.get(session_id, []) if matches_query(source)]
        return matches[:SESSION_EVENT_LIMIT], len(matches) > SESSION_EVENT_LIMIT

    async def psf_keys_for_session(self, session_id: str) -> list[str]:
        keys: set[str] = set()
        for source in self.events.get(session_id, []):
            _collect_psf_keys(source.get("psf"), keys)
        return sorted(keys)

    def _find_matching(self, session_id: str, event_filter: EventFilter) -> list[dict]:
        only = event_filter.event_types
        return [
            e
            for e in self.events.get(session_id, [])
            if (only is None or e.get("event_type") in only)
            and e.get("event_type") not in event_filter.exclude_types
        ]

    async def read_page(
        self,
        session_id: str,
        size: int,
        search_after: list | None,
        is_backwards: bool,
        event_filter: EventFilter = NO_FILTER,
    ) -> list[dict]:
        """Same as the Elasticsearch repository, in memory (tests)."""
        matching = self._find_matching(session_id, event_filter)
        hits = sorted(
            ({"_source": e, "sort": _in_memory_position(e)} for e in matching),
            key=lambda hit: hit["sort"],
            reverse=is_backwards,
        )
        if search_after is not None:
            hits = [
                h
                for h in hits
                if (
                    h["sort"] < search_after
                    if is_backwards
                    else h["sort"] > search_after
                )
            ]
        return hits[:size]

    async def count_matching(
        self, session_id: str, event_filter: EventFilter = NO_FILTER
    ) -> int:
        """Same as the Elasticsearch repository, in memory (tests)."""
        return len(self._find_matching(session_id, event_filter))

    async def read_event_types(self, session_id: str) -> dict[str, int]:
        """Same as the Elasticsearch repository, in memory (tests)."""
        counts: dict[str, int] = {}
        for event in self.events.get(session_id, []):
            counts[event["event_type"]] = counts.get(event["event_type"], 0) + 1
        return dict(sorted(counts.items()))

    async def read_summary(self, session_id: str) -> tuple[NodeBuses, int]:
        """Same as the Elasticsearch repository, in memory (tests)."""
        nodes: dict[str, dict[str, set[str]]] = {}
        errors = 0
        for event in self.events.get(session_id, []):
            psf = event.get("psf") or {}
            buses = nodes.setdefault(event["node_id"], {})
            buses.setdefault(psf.get("bus_name", ""), set()).add(event["protocol"])
            errors += psf.get("error") is True
        summary = {
            node: {bus: sorted(protocols) for bus, protocols in sorted(buses.items())}
            for node, buses in sorted(nodes.items())
        }
        return summary, errors

    async def delete_for_session(self, session_id: str) -> int:
        """Same as the Elasticsearch repository, in memory (tests)."""
        self.counts.pop(session_id, None)
        return len(self.events.pop(session_id, []))


def _contains_value(value: object, needle: str) -> bool:
    """Match a case-insensitive substring in any scalar event value."""
    if isinstance(value, dict):
        return any(_contains_value(child, needle) for child in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_value(child, needle) for child in value)
    if value is None:
        return False
    return needle in str(value).casefold()


def _collect_psf_keys(value: object, keys: set[str], prefix: str = "") -> None:
    """Collect leaf paths from a PSF object, leaving arrays as one field."""
    if not isinstance(value, dict):
        return
    for key, child in value.items():
        path = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(child, dict) and child:
            _collect_psf_keys(child, keys, path)
        else:
            keys.add(path)


# In-memory twin of Elasticsearch's missing-ID rule: no ID sorts last.
LAST_EVENT_ID = "\uffff"


def _in_memory_position(event: dict) -> list:
    event_id = (event.get("psf") or {}).get("event_id")
    return [iso_to_ns(event["timestamp"]), event["node_id"], event_id or LAST_EVENT_ID]
