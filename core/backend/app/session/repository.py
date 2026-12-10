"""Repositories of the session module, in Elasticsearch:
saved DUTs (wiresploit-dut), session records (wiresploit-session), and a
read-only count of a session's events (wiresploit-event, written by Fluent Bit).

The Elasticsearch* classes are the real ones. The InMemory* classes have the
same methods and are used by the tests. Models and index schemas live in
app/models/.
"""
from __future__ import annotations

from typing import Protocol

from app.database import ElasticsearchStore
from app.models.dut import DUT_INDEX, DUT_MAPPINGS, Dut
from app.models.event import EVENT_INDEX
from app.models.session import OPEN_STATUSES, SESSION_INDEX, SESSION_MAPPINGS, SessionRecord, SessionStatus

DUT_LIST_LIMIT = 1000
OPEN_SESSION_LIMIT = 50
UNCOUNTED_SESSION_LIMIT = 50
# The most stored events returned for one session (the live timeline reloads
# them after a page reload); a longer session is cut here, keeping the first.
SESSION_EVENT_LIMIT = 100_000


# --- DUT ----------------------------------------------------------------------------

class DutRepository(Protocol):
    async def create(self, dut: Dut) -> bool: ...
    async def get(self, dut_id: str) -> Dut | None: ...
    async def list_all(self) -> list[Dut]: ...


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

    async def list_all(self) -> list[Dut]:
        await self._store.ensure_index(DUT_INDEX, DUT_MAPPINGS)
        sources = await self._store.search(
            DUT_INDEX, {"match_all": {}}, [{"updated_at": "desc"}], DUT_LIST_LIMIT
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

    async def list_all(self) -> list[Dut]:
        return sorted(self.items.values(), key=lambda dut: dut.updated_at, reverse=True)


# --- Session ------------------------------------------------------------------------

class SessionRepository(Protocol):
    async def create(self, session: SessionRecord) -> bool: ...
    async def save(self, session: SessionRecord) -> None: ...
    async def get(self, session_id: str) -> SessionRecord | None: ...
    async def find_open(self) -> list[SessionRecord]: ...
    async def find_uncounted(self) -> list[SessionRecord]: ...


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


# --- Events (read-only) -----------------------------------------------------------

class EventRepository(Protocol):
    async def count_for_session(self, session_id: str) -> int: ...
    async def list_for_session(self, session_id: str) -> tuple[list[dict], bool]: ...
    async def search_for_session(self, session_id: str, query: str) -> tuple[list[dict], bool]: ...
    async def psf_keys_for_session(self, session_id: str) -> list[str]: ...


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


class ElasticsearchEventRepository:
    def __init__(self, store: ElasticsearchStore):
        self._store = store

    async def count_for_session(self, session_id: str) -> int:
        """How many events in wiresploit-event carry this session_id."""
        return await self._store.count(EVENT_INDEX, _session_events_query(session_id))

    async def list_for_session(self, session_id: str) -> tuple[list[dict], bool]:
        """The session's stored events (as stored), in time order (timestamp,
        then node_id, like the live timeline), up to SESSION_EVENT_LIMIT.
        Returns (events, truncated)."""
        sort = [{"timestamp": "asc"}, {"node_id": "asc"}]
        return await self._store.scan(
            EVENT_INDEX, _session_events_query(session_id), sort, SESSION_EVENT_LIMIT
        )

    async def search_for_session(self, session_id: str, query: str) -> tuple[list[dict], bool]:
        """Search scalar values in every stored event field for one session."""
        stored, truncated = await self._store.scan(
            EVENT_INDEX,
            _session_events_query(session_id),
            [{"timestamp": "asc"}, {"node_id": "asc"}],
            SESSION_EVENT_LIMIT,
        )
        needle = query.casefold()
        matches = [source for source in stored if _contains_value(source, needle)]
        return matches, truncated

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


class InMemoryEventRepository:
    def __init__(self):
        self.counts: dict[str, int] = {}
        self.events: dict[str, list[dict]] = {}

    async def count_for_session(self, session_id: str) -> int:
        return self.counts.get(session_id, 0)

    async def list_for_session(self, session_id: str) -> tuple[list[dict], bool]:
        return list(self.events.get(session_id, [])), False

    async def search_for_session(self, session_id: str, query: str) -> tuple[list[dict], bool]:
        needle = query.casefold()
        matches = [
            source for source in self.events.get(session_id, [])
            if _contains_value(source, needle)
        ]
        return matches, False

    async def psf_keys_for_session(self, session_id: str) -> list[str]:
        keys: set[str] = set()
        for source in self.events.get(session_id, []):
            _collect_psf_keys(source.get("psf"), keys)
        return sorted(keys)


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
