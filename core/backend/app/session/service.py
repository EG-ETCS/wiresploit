"""Services of the session module: DUTs and sessions.

DutService: creates DUTs (the Core makes the dut_id) and lists them.
DUT details live only in wiresploit-dut; a session stores just the dut_id.
A saved DUT is never edited, so every session keeps the details it was
recorded with. A different device, or another voltage, is a new DUT.

SessionService: set up a session, send it to the nodes, start it, stop it.

Set up (POST /sessions, the analyst's Confirm)
    1. Save the session. A newer setup replaces one that never started.
       Refused while recording. No node is needed: the analyst can set up
       the session first and connect nodes afterwards.
    2. Send the session + DUT info (JSON 2) to every node configured right
       now, so the analyst sees each node go online -> ready (or error).
       A node that fails does not undo the setup: it shows as error.

Sync (every SESSION_SYNC_S seconds, see run_sync())
    While a session is set up and not yet started, every configured node
    that is not ready for it gets its info: a node that connected after the
    Confirm, or one that was unreachable or refused. The setup is stored, so
    this also works after a Core restart. When nodes register with the Core,
    the Node Router can call sync() to send it at once instead of waiting.

Start (POST /sessions/{id}/start)
    1. Re-check the DUT's voltage (it may have been saved under older rules).
    2. Configured nodes not yet ready for this session (failed at setup, or
       configured after it) get the session info now. Any refuses -> stop.
    3. POST /start to every node. Any node fails -> the ones that did start
       are stopped again (back to ready), so it is all nodes or none.
    4. Save the session as running, with started_at = now.

Stop (POST /sessions/{id}/stop)
    1. ended_at = now (the moment Stop was pressed).
    2. POST /stop to the session's nodes (-> online). A node that does not
       answer shows as error; the session is stopped anyway.
    3. Save the session as stopped with ended_at, and event_count null for
       now (performance: {} for now).

Event count (by the sync, see count_stopped_sessions())
    The last events of a session are still on their way when Stop is pressed
    (node -> Fluent Bit -> Elasticsearch, which makes new documents searchable
    about a second later). So the events in wiresploit-event are counted only
    count_after_s after ended_at (the live timeline's grace period plus a
    margin), then event_count is saved. Stopped sessions still without a count
    (Core restarted, Elasticsearch was down) are counted the same way later.

What is stored (wiresploit-session) is exactly the index schema: no DUT
details and no nodes. Nodes are whatever is on the network at the time; the
nodes recording a session are kept in memory by this service only.

One lock around these, so two clicks cannot start two recordings.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Protocol

from app.errors import Conflict, NodeCommandFailed, NotFound, StorageUnavailable
from app.ids import new_id, utc_now
from app.models.dut import Dut, DutInput, check_voltage
from app.models.event import Event
from app.models.node import NodeResult, NodeTarget
from app.models.session import (
    CurrentSession,
    NodeResultOut,
    Session,
    SessionInput,
    SessionNode,
    SessionRecord,
    SessionEvents,
    SessionSetup,
    SessionStatus,
    StopResult,
)
from app.node.service import NodeService
from app.session.repository import DutRepository, EventRepository, SessionRepository

ID_ATTEMPTS = 5
# Count a session's events this long after Stop: the live timeline's 10 s
# grace period for events in flight, plus a margin for Elasticsearch to make
# the last ones searchable. main.py passes STOP_GRACE_S + that margin.
DEFAULT_COUNT_AFTER_S = 12.0


class RecordingListener(Protocol):
    """Told which session is recording, so it accepts only that session's
    events (the live timeline)."""

    @property
    def recording_session_id(self) -> str | None: ...
    def recording_started(self, session_id: str, dut_id: str) -> None: ...
    def recording_stopped(self, session_id: str) -> None: ...


class _NoListener:
    recording_session_id = None

    def recording_started(self, session_id: str, dut_id: str) -> None:
        pass

    def recording_stopped(self, session_id: str) -> None:
        pass

log = logging.getLogger(__name__)


class DutService:
    def __init__(self, repository: DutRepository):
        self._repository = repository

    async def list(self) -> list[Dut]:
        return await self._repository.list_all()

    async def get(self, dut_id: str) -> Dut:
        dut = await self._repository.get(dut_id)
        if dut is None:
            raise NotFound(f"DUT {dut_id} not found")
        return dut

    async def create(self, data: DutInput) -> Dut:
        now = utc_now()
        for _ in range(ID_ATTEMPTS):
            dut = Dut(dut_id=new_id("DUT"), created_at=now, updated_at=now, **data.model_dump())
            if await self._repository.create(dut):
                return dut
        raise StorageUnavailable("Could not get a unique DUT ID; try again")


class SessionService:
    def __init__(
        self,
        repository: SessionRepository,
        duts: DutService,
        nodes: NodeService,
        events: EventRepository,
        recording: RecordingListener | None = None,
        count_after_s: float = DEFAULT_COUNT_AFTER_S,
    ):
        self._repository = repository
        self._duts = duts
        self._nodes = nodes
        self._events = events
        self._recording = recording or _NoListener()
        self._count_after = timedelta(seconds=count_after_s)
        self._lock = asyncio.Lock()
        # In memory only, never stored. Lost on a Core restart, which is safe:
        # Stop then falls back to every configured node.
        self._recording_nodes: dict[str, list[NodeTarget]] = {}  # session_id -> nodes started

    async def current(self) -> CurrentSession:
        """The session recording (or else the one set up), and every node's state."""
        open_sessions = await self._repository.find_open()
        running = [s for s in open_sessions if s.status is SessionStatus.RUNNING]
        record = (running or open_sessions or [None])[0]
        session = await self._view(record) if record else None
        return CurrentSession(session=session, nodes=await self._nodes.statuses())

    async def get(self, session_id: str) -> Session:
        return await self._view(await self._record(session_id))

    async def events(self, session_id: str) -> SessionEvents:
        """The session's events stored in wiresploit-event so far, in the live
        stream's form, so the live timeline can show them again after a page
        reload. Documents that are not valid events are left out."""
        await self._record(session_id)
        stored, truncated = await self._events.list_for_session(session_id)
        events = []
        for source in stored:
            try:
                events.append(Event.from_dict(source).to_dict())
            except (ValueError, TypeError):
                continue
        return SessionEvents(session_id=session_id, events=events, truncated=truncated)

    async def search_events(self, session_id: str, query: str) -> tuple[list[dict], bool]:
        """Search every stored event field for one session."""
        await self._record(session_id)
        if not query.strip():
            return [], False
        sources, truncated = await self._events.search_for_session(session_id, query)
        events = []
        for source in sources:
            try:
                events.append(Event.from_dict(source).to_dict())
            except (ValueError, TypeError):
                continue
        return events, truncated

    async def psf_keys(self, session_id: str) -> list[str]:
        """Return the PSF leaf keys found in every stored event for a session."""
        await self._record(session_id)
        return await self._events.psf_keys_for_session(session_id)

    async def create(self, data: SessionInput) -> SessionSetup:
        async with self._lock:
            dut = _checked(await self._duts.get(data.dut_id))
            open_sessions = await self._repository.find_open()
            for record in open_sessions:
                if record.status is SessionStatus.RUNNING:
                    raise Conflict(
                        f"Session {record.session_id} is recording. Stop it before setting up a new one."
                    )
            for record in open_sessions:   # a setup that never started is replaced
                await self._repository.save(record.model_copy(update={"status": SessionStatus.CANCELLED}))
            record = await self._create_unique(data)

            results = await self._send_pending(record, dut, await self._nodes.configured_nodes())
            return SessionSetup(
                session=await self._view(record, dut),
                nodes=[NodeResultOut(**r.to_dict()) for r in results],
            )

    async def start(self, session_id: str) -> Session:
        async with self._lock:
            record = await self._record(session_id)
            if record.status is SessionStatus.RUNNING:
                return await self._view(record)
            if record.status is not SessionStatus.CONFIGURED:
                raise Conflict(
                    f"Session {session_id} is {record.status.value}; set up a new session to record again."
                )

            dut = _checked(await self._duts.get(record.dut_id))
            targets = await self._nodes.configured_nodes()
            if not targets:
                raise Conflict(
                    "No node is connected yet. The session is saved and is sent to each node "
                    "when it connects; start capture once at least one node is ready."
                )

            results = await self._send_pending(record, dut, targets)
            if _failed(results):
                raise NodeCommandFailed(
                    f"{_count_failed(results)} of {len(results)} node(s) did not accept the "
                    "session info. Capture was not started.",
                    "session",
                    _as_dicts(results),
                )

            # Open the live timeline to this session's events before the nodes
            # start, so the first events are not turned away.
            self._recording.recording_started(session_id, record.dut_id)
            results = await self._nodes.start(targets, session_id)
            if _failed(results):
                await self._nodes.stop(_ok_targets(targets, results), session_id, keep_session=True)
                self._recording.recording_stopped(session_id)
                raise NodeCommandFailed(
                    f"{_count_failed(results)} of {len(results)} node(s) could not start. "
                    "Capture was not started; nodes that had started were stopped again.",
                    "start",
                    _as_dicts(results),
                )

            running = record.model_copy(
                update={"status": SessionStatus.RUNNING, "started_at": utc_now()}
            )
            try:
                await self._repository.save(running)
            except StorageUnavailable:
                # Never leave nodes recording a session the Core has no record of.
                await self._nodes.stop(targets, session_id, keep_session=True)
                self._recording.recording_stopped(session_id)
                raise
            self._recording_nodes[session_id] = targets
            return await self._view(running, dut)

    async def stop(self, session_id: str) -> StopResult:
        async with self._lock:
            ended_at = utc_now()
            record = await self._record(session_id)
            if record.status is SessionStatus.STOPPED:
                return StopResult(session=await self._view(record), nodes=[])
            if record.status is not SessionStatus.RUNNING:
                raise Conflict(f"Session {session_id} is not recording")

            # The live timeline takes this session's events a few seconds more
            # (still in flight through Fluent Bit), then no more.
            self._recording.recording_stopped(session_id)
            # After a Core restart the list is gone: stop every configured node.
            targets = self._recording_nodes.get(session_id) or await self._nodes.configured_nodes()
            results = await self._nodes.stop(targets, session_id)
            # event_count stays null until count_stopped_sessions() counts it.
            stopped = record.model_copy(
                update={"status": SessionStatus.STOPPED, "ended_at": ended_at}
            )
            await self._repository.save(stopped)
            self._recording_nodes.pop(session_id, None)
            return StopResult(
                session=await self._view(stopped),
                nodes=[NodeResultOut(**r.to_dict()) for r in results],
            )

    async def sync(self) -> list[NodeResult]:
        """Send the session that is set up (not started) to every configured node
        that does not have it yet. Returns what was sent; [] when there is
        nothing to do."""
        if self._lock.locked():
            return []   # a setup, start or stop is running; try again next time
        async with self._lock:
            open_sessions = await self._repository.find_open()
            running = [r for r in open_sessions if r.status is SessionStatus.RUNNING]
            if running:
                # After a Core restart, tell the live timeline again which
                # session is recording. A node's setup is frozen until Stop.
                if self._recording.recording_session_id != running[0].session_id:
                    self._recording.recording_started(running[0].session_id, running[0].dut_id)
                return []
            if not open_sessions:
                return []
            targets = await self._nodes.configured_nodes()
            if not targets:
                return []
            record = open_sessions[0]
            dut = _checked(await self._duts.get(record.dut_id))
            return await self._send_pending(record, dut, targets)

    async def count_stopped_sessions(self) -> list[str]:
        """Save event_count for stopped sessions not counted yet, once
        count_after_s has passed since their Stop. Returns the IDs counted.
        Raises StorageUnavailable if Elasticsearch cannot answer (retried by
        run_sync)."""
        counted = []
        for record in await self._repository.find_uncounted():
            if record.ended_at is None or utc_now() - record.ended_at < self._count_after:
                continue    # events may still be on their way
            count = await self._events.count_for_session(record.session_id)
            async with self._lock:
                latest = await self._repository.get(record.session_id)
                if latest and latest.status is SessionStatus.STOPPED and latest.event_count is None:
                    await self._repository.save(latest.model_copy(update={"event_count": count}))
                    counted.append(record.session_id)
        return counted

    async def run_sync(self, interval_s: float) -> None:
        """Every interval_s, forever: sync() the session that is set up, and
        count_stopped_sessions(). One failing does not skip the other, and
        errors never stop the loop.

        Each problem is logged once, as one line, and again only when it
        changes; one more line says when sync works again. A full traceback is
        logged only for errors that are not known storage or node problems."""
        last_problem: str | None = None
        while True:
            await asyncio.sleep(interval_s)
            problem: str | None = None
            for step in (self.sync, self.count_stopped_sessions):
                try:
                    await step()
                except (StorageUnavailable, NotFound, Conflict) as error:
                    problem = problem or str(error)
                except Exception:
                    if last_problem != "unexpected":
                        log.exception("session sync failed (retrying every %gs)", interval_s)
                    problem = "unexpected"
            if problem and problem not in (last_problem, "unexpected"):
                log.warning("session sync paused: %s (retrying every %gs)", problem, interval_s)
            elif problem is None and last_problem is not None:
                log.warning("session sync working again")
            last_problem = problem

    async def _create_unique(self, data: SessionInput) -> SessionRecord:
        for _ in range(ID_ATTEMPTS):
            record = SessionRecord(
                session_id=new_id("S"),
                name=data.name,
                analyst=data.analyst,
                dut_id=data.dut_id,
                status=SessionStatus.CONFIGURED,
            )
            if await self._repository.create(record):
                return record
        raise StorageUnavailable("Could not get a unique session ID; try again")

    async def _record(self, session_id: str) -> SessionRecord:
        record = await self._repository.get(session_id)
        if record is None:
            raise NotFound(f"Session {session_id} not found")
        return record

    async def _view(self, record: SessionRecord, dut: Dut | None = None) -> Session:
        """The stored record plus its DUT and (while recording) its nodes."""
        nodes = self._recording_nodes.get(record.session_id, [])
        return Session(
            **record.model_dump(),
            dut=dut or await self._duts.get(record.dut_id),
            nodes=[SessionNode(node_id=t.node_id, address=t.address) for t in nodes],
        )

    async def _send_pending(
        self, record: SessionRecord, dut: Dut, targets: list[NodeTarget]
    ) -> list[NodeResult]:
        """Send JSON 2 to the nodes not ready for this session yet. Nodes that
        fail are marked error, so they are sent it again next time."""
        pending = [t for t in targets if not self._nodes.is_ready_for(t.node_id, record.session_id)]
        if not pending:
            return []
        return await self._nodes.send_session(pending, _node_info(record, dut))



def _checked(dut: Dut) -> Dut:
    """Refuse a DUT whose voltage breaks the rule (saved before it existed)."""
    try:
        check_voltage(dut.voltage_v)
    except ValueError as exc:
        raise Conflict(f"DUT {dut.name}: {exc}. Add it again as a new DUT with a valid voltage.") from None
    return dut


def _node_info(session: SessionRecord, dut: Dut) -> dict:
    """JSON 2: what every node receives."""
    return {"session": session.node_payload(), "dut": dut.node_payload()}


def _failed(results: list[NodeResult]) -> bool:
    return any(not r.ok for r in results)


def _count_failed(results: list[NodeResult]) -> int:
    return sum(not r.ok for r in results)


def _as_dicts(results: list[NodeResult]) -> list[dict]:
    return [r.to_dict() for r in results]


def _ok_targets(targets: list[NodeTarget], results: list[NodeResult]) -> list[NodeTarget]:
    ok_ids = {r.node_id for r in results if r.ok}
    return [t for t in targets if t.node_id in ok_ids]
