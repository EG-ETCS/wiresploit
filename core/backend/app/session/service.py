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
    Confirm or refused. The setup is stored, so this also works after a Core
    restart. When nodes register with the Core, the Node Router can call
    sync() to send it at once instead of waiting. While Capture is running,
    a participating Node that misses its heartbeat or Core API probe leaves
    that recording; the session and the other Nodes carry on. When it is back,
    Core closes its old session and it returns Online. Before Capture
    starts, the session stays configured and Ready; sync retries setup for
    Nodes that were unavailable. Otherwise, while recording, a node that
    failed at Start or connected later can join (C-20). A Node still recording
    a different session (it missed its Stop) is stopped. Orders are sent
    outside the session lock (a node that does not answer takes
    NODE_TIMEOUT_S), and every order can be repeated (D-33).

Start (POST /sessions/{id}/start)
    1. Re-check the DUT's voltage (it may have been saved under older rules).
    2. Configured nodes not yet ready for this session (failed at setup, or
       configured after it) get the session info now.
    3. POST /start to every node that is ready. A node that fails does not
       stop the others: it shows as error and the sync tries it again. The
       session starts even if every node failed (C-20); only with no node
       known at all is Start refused.
    4. Save the session as running, with started_at = now. If that fails,
       the nodes that started are stopped again: a node never records a
       session Core has no record of.

Stop (POST /sessions/{id}/stop)
    1. ended_at = now (the moment Stop was pressed).
    2. POST /stop to the session's nodes (-> online). A node that does not
       answer shows as error; the session is stopped anyway, and the sync
       stops the node once it reports that it is still recording.
    3. Save the session as stopped with ended_at, and event_count null for
       now (performance: {} for now).

Event count (by the sync, see count_stopped_sessions())
    The last events of a session are still on their way when Stop is pressed
    (node -> Fluent Bit -> Elasticsearch, which makes new documents searchable
    about a second later). So the events in wiresploit-event are counted only
    count_after_s after ended_at (the live timeline's grace period plus a
    margin), then event_count is saved. Stopped sessions still without a count
    (Core restarted, Elasticsearch was down) are counted the same way later.

Event count is the ground truth (C-21, see recount_sessions())
    event_count must always equal the session's documents in
    wiresploit-event, so it is corrected whenever they change:
    - an event of a session that is not recording reaches /ingest: that
      session is counted again late_recount_delay_s later (schedule_recount);
    - every recount_interval_s, every completed session is counted again in
      one aggregation, and the ones that differ are saved.

What is stored (wiresploit-session) is exactly the index schema: no DUT
details and no nodes. Nodes are whatever is on the network at the time; the
nodes recording a session are kept in memory by this service only.

Stored sessions (File > Open session)
    read_stored_sessions(): completed sessions (stopped, events counted), newest first.
    summary(): the Nodes, buses and decode errors, worked out from the events,
        since the Nodes are never stored.
    read_events_page(): one page of the events in time order, before or after a
        cursor, or the newest page, so the web application holds only the
        part on screen. Optionally only some event types (the filter, C-18);
        works for the recording session too.
    event_types(): the event types a session has, with counts, so the
        filter offers only what is there.
    delete(): the events first, then the session record, so a failure part
        way leaves the session listed and Delete can be tried again. Only a
        completed (or cancelled) session; never its DUT, which other sessions
        may use.

One lock around these, so two clicks cannot start two recordings.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import time
from collections.abc import Collection
from datetime import timedelta
from typing import Protocol

from app.errors import Conflict, NotFound, StorageUnavailable
from app.ids import new_id, utc_now
from app.models.dut import Dut, DutInput, check_voltage
from app.models.event import Event
from app.models.node import NodeResult, NodeState, NodeStatus, NodeTarget
from app.models.session import (
    CurrentSession,
    DeleteResult,
    EventPage,
    EventTypeCount,
    EventTypeCounts,
    NodeResultOut,
    PageRequest,
    Session,
    SessionEvents,
    SessionInput,
    SessionNode,
    SessionRecord,
    SessionSetup,
    SessionStatus,
    SessionSummary,
    StopResult,
    StoredSession,
    SummaryBus,
    SummaryNode,
)
from app.node.service import NodeService
from app.session.repository import (
    DUT_LIST_LIMIT,
    PAGE_SORT_FIELDS,
    DutRepository,
    EventRepository,
    SessionRepository,
)
from app.timing import StepTimer

ID_ATTEMPTS = 5
# Count a session's events this long after Stop: the live timeline's 10 s
# grace period for events in flight, plus a margin for Elasticsearch to make
# the last ones searchable. main.py passes STOP_GRACE_S + that margin.
DEFAULT_COUNT_AFTER_S = 12.0
# How often every completed session's event_count is checked against
# wiresploit-event and corrected (C-21).
DEFAULT_RECOUNT_INTERVAL_S = 60.0
# After a late event reaches /ingest, wait this long before counting its
# session again: Fluent Bit sends it to Elasticsearch at the same time, and
# Elasticsearch makes it searchable about 1 s later.
DEFAULT_LATE_RECOUNT_DELAY_S = 2.0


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

    async def list(self, limit: int = DUT_LIST_LIMIT) -> list[Dut]:
        """Read the newest saved DUTs, at most limit (all stay stored)."""
        return await self._repository.list_all(limit)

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


class SessionExportWriter(Protocol):
    """What the sync loop needs from the session exporter (app.session.export)."""

    async def write(self, session_id: str): ...


class SessionService:

    def __init__(
        self,
        repository: SessionRepository,
        duts: DutService,
        nodes: NodeService,
        events: EventRepository,
        recording: RecordingListener | None = None,
        count_after_s: float = DEFAULT_COUNT_AFTER_S,
        recount_interval_s: float = DEFAULT_RECOUNT_INTERVAL_S,
        late_recount_delay_s: float = DEFAULT_LATE_RECOUNT_DELAY_S,
        exporter: SessionExportWriter | None = None,
    ):
        # Writes a session's folder each time it is counted or recounted. Set
        # after construction when it needs this service (main.py).
        self.exporter = exporter
        self._repository = repository
        self._duts = duts
        self._nodes = nodes
        self._events = events
        self._recording = recording or _NoListener()
        self._count_after = timedelta(seconds=count_after_s)
        self._recount_interval_s = recount_interval_s
        self._late_recount_delay_s = late_recount_delay_s
        # The first sync turn recounts every session (C-21).
        self._last_recount_s = float("-inf")
        # Sessions with late events, recounted together by one task.
        self._recount_pending: set[str] = set()
        self._recount_task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        # Sessions whose events are being deleted (outside the lock, see delete()).
        self._deleting: set[str] = set()
        # In memory only, never stored. Lost on a Core restart, which is safe:
        # Stop then falls back to every configured node.
        self._recording_nodes: dict[str, list[NodeTarget]] = {}  # session_id -> nodes admitted
        # Remember a heartbeat loss during this session so a racing Start or
        # sync cannot resume it before the automatic close is saved.
        self._lost_nodes: dict[str, set[str]] = {}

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
                self._recording_nodes.pop(record.session_id, None)
                self._lost_nodes.pop(record.session_id, None)
            # A new session is the explicit point where previously lost Nodes
            # may participate again.
            self._nodes.take_timed_out_nodes()
            record = await self._create_unique(data)

            results = await self._send_pending(record, dut, await self._nodes.configured_nodes())
            return SessionSetup(
                session=await self._view(record, dut),
                nodes=[NodeResultOut(**r.to_dict()) for r in results],
            )

    async def start(self, session_id: str) -> Session:
        # Each step is logged on one line, to find what makes Start slow.
        timer = StepTimer(log, "session_start", session_id=session_id)
        outcome = "failed"
        try:
            session = await self._start(session_id, timer)
            outcome = "ok"
            return session
        finally:
            timer.log(outcome)

    async def _start(self, session_id: str, timer: StepTimer) -> Session:
        async with self._lock:
            timer.step("lock_wait")
            record = await self._record(session_id)
            if record.status is SessionStatus.RUNNING:
                return await self._view(record)
            if record.status is not SessionStatus.CONFIGURED:
                raise Conflict(
                    f"Session {session_id} is {record.status.value}; set up a new session to record again."
                )

            dut = _checked(await self._duts.get(record.dut_id))
            targets = await self._nodes.configured_nodes()
            statuses = {s.node_id: s for s in await self._nodes.statuses()}
            self._exclude_lost_nodes(record.session_id, statuses)
            lost = self._lost_nodes.get(record.session_id, set())
            if not targets:
                raise Conflict(
                    "No node is connected yet. The session is saved and is sent to each node "
                    "when it connects; start capture once at least one node is ready."
                )
            targets = [target for target in targets if target.node_id not in lost]
            if not targets:
                raise Conflict(
                    "No reachable node is ready for this session. Wait for the node to reconnect, "
                    "then open a new session before starting Capture."
                )

            # A Node whose logic analyzer is missing cannot capture at all, so
            # Start is refused before any Node is sent the session (D-38).
            reasons = [
                f"Node {t.node_id} cannot capture: {reason}"
                for t in targets
                if (reason := self._nodes.missing_capability(t.node_id))
            ]
            if reasons:
                raise Conflict("; ".join(reasons))
            timer.step("load")

            # A node that fails here shows as error and is tried again by the
            # sync; it does not hold the others back (C-20).
            await self._send_pending(record, dut, targets)
            timer.step("send_session")
            excluded = self._lost_nodes.get(record.session_id, set())
            targets = [target for target in targets if target.node_id not in excluded]
            if not targets:
                raise Conflict(
                    "Every node became Unreachable before Capture started. Wait for recovery "
                    "and open a new session."
                )
            ready = [
                t for t in targets if self._nodes.is_ready_for(t.node_id, session_id)
            ]

            # Open the live timeline to this session's events before the nodes
            # start, so the first events are not turned away.
            self._recording.recording_started(session_id, record.dut_id)
            results = await self._nodes.start(ready, session_id) if ready else []
            timer.step("start_nodes")
            if _failed(results) or len(ready) < len(targets):
                log.warning(
                    "session %s started on %d of %d node(s); the sync tries the others again",
                    session_id,
                    len(ready) - _count_failed(results),
                    len(targets),
                )

            running = record.model_copy(
                update={"status": SessionStatus.RUNNING, "started_at": utc_now()}
            )
            try:
                await self._repository.save(running)
            except StorageUnavailable:
                # Never leave nodes recording a session the Core has no record of.
                await self._nodes.stop(
                    _ok_targets(ready, results), session_id, keep_session=True
                )
                self._recording.recording_stopped(session_id)
                raise
            timer.step("save")
            # Only Nodes that accepted the session are participants. A
            # configured but unreachable Node must not stop another Node's
            # recording merely because it has no heartbeat.
            self._recording_nodes[session_id] = ready
            return await self._view(running, dut)

    async def stop(self, session_id: str) -> StopResult:
        """Close the session and return its Nodes to Online."""
        return await self.close_session(session_id)

    async def close_session(self, session_id: str) -> StopResult:
        async with self._lock:
            ended_at = utc_now()
            record = await self._record(session_id)
            if record.status is SessionStatus.STOPPED:
                return StopResult(session=await self._view(record), nodes=[])
            if record.status not in (SessionStatus.CONFIGURED, SessionStatus.RUNNING):
                raise Conflict(f"Session {session_id} is already closed")
            if record.status is SessionStatus.RUNNING:
                # Keep taking events for the normal in-flight grace period.
                self._recording.recording_stopped(session_id)
            targets = self._recording_nodes.get(session_id) or await self._nodes.configured_nodes()
            lost = self._lost_nodes.get(session_id, set())
            targets = [target for target in targets if target.node_id not in lost]
            results = await self._nodes.stop(targets, session_id)
            # event_count stays null until count_stopped_sessions() counts it.
            stopped = record.model_copy(
                update={"status": SessionStatus.STOPPED, "ended_at": ended_at}
            )
            await self._repository.save(stopped)
            self._recording_nodes.pop(session_id, None)
            self._lost_nodes.pop(session_id, None)
            return StopResult(
                session=await self._view(stopped),
                nodes=[NodeResultOut(**r.to_dict()) for r in results],
            )

    async def stop_capture(self, session_id: str) -> StopResult:
        """Stop Capture but leave the Core and Node sessions open in Ready."""
        async with self._lock:
            record = await self._record(session_id)
            if record.status is not SessionStatus.RUNNING:
                raise Conflict(f"Session {session_id} is not recording")
            self._recording.recording_stopped(session_id)
            targets = self._recording_nodes.get(session_id) or await self._nodes.configured_nodes()
            lost = self._lost_nodes.get(session_id, set())
            targets = [target for target in targets if target.node_id not in lost]
            results = await self._nodes.stop(targets, session_id, keep_session=True)
            ready = record.model_copy(update={"status": SessionStatus.CONFIGURED})
            await self._repository.save(ready)
            return StopResult(
                session=await self._view(ready),
                nodes=[NodeResultOut(**result.to_dict()) for result in results],
            )

    async def sync(self) -> list[NodeResult]:
        """Bring every configured node in line with the open session.

        What is sent:

        - set up, not started: send the session to the nodes that lack it;
        - recording: send the session (if missing) and Start to the nodes
          not recording it (C-20);
        - while recording, a participating node misses its heartbeat or
          Core-to-Node API probe:
          leave that node out; the session and the other nodes carry on;
        - always: stop a node still recording a session that is not the one
          recording now (it missed its Stop).

        Orders to Nodes go out after the session lock is released (C-20).

        Returns:
            What each Node answered; [] when there was nothing to do.

        Raises:
            StorageUnavailable: If Elasticsearch cannot answer (run_sync
                tries again).
        """
        if self._lock.locked():
            return []   # a setup, start or stop is running; try again next time

        # Heartbeats only prove that Node can reach Core. Probe active
        # participants in the other direction as well, before reconciliation
        # can mistake a recovered Node for a joinable member of this session.
        open_snapshot = await self._repository.find_open()
        running_snapshot = next(
            (record for record in open_snapshot if record.status is SessionStatus.RUNNING),
            None,
        )
        if running_snapshot is not None:
            snapshot_targets = await self._nodes.configured_nodes()
            snapshot_statuses = {
                status.node_id: status for status in await self._nodes.statuses()
            }
            active_ids = {
                target.node_id
                for target in self._recording_nodes.get(running_snapshot.session_id, [])
            }
            active_ids.update(
                node_id
                for node_id, status in snapshot_statuses.items()
                if _is_recording(status, running_snapshot.session_id)
            )
            # A Node that already dropped out is not probed again.
            active_ids -= self._lost_nodes.get(running_snapshot.session_id, set())
            await self._nodes.probe(
                [target for target in snapshot_targets if target.node_id in active_ids]
            )
            if self._lock.locked():
                return []   # a user action won the race with the probe

        async with self._lock:
            open_sessions = await self._repository.find_open()
            running = [r for r in open_sessions if r.status is SessionStatus.RUNNING]
            targets = await self._nodes.configured_nodes()
            statuses = {s.node_id: s for s in await self._nodes.statuses()}
            # Keep the transition event as well as the current state: a Node
            # may recover between sync passes, but the session must still end
            # if it crossed the heartbeat timeout even briefly.
            timed_out = self._nodes.take_timed_out_nodes()
            unreachable = timed_out | {
                node_id for node_id, status in statuses.items()
                if status.state is NodeState.UNREACHABLE
            }

            open_recording = running[0] if running else None
            active_node_ids: set[str] = set()
            if open_recording is not None:
                members = self._recording_nodes.setdefault(open_recording.session_id, [])
                active_node_ids = {node.node_id for node in members}
                # Rebuild membership after a Core restart from agents that
                # reported they are actually recording this session.
                for target in targets:
                    if (
                        target.node_id not in active_node_ids
                        and _is_recording(
                            statuses.get(target.node_id), open_recording.session_id
                        )
                    ):
                        members.append(target)
                        active_node_ids.add(target.node_id)
            if open_recording is not None:
                # A Node that drops out leaves this recording on its own
                # (C-20): the session and the other Nodes carry on. It stays
                # out until Capture stops, and shows Online once it is back.
                self._lost_nodes.setdefault(open_recording.session_id, set()).update(
                    unreachable
                )

            recording_id = running[0].session_id if running else None
            # Nodes still holding another session: {session_id: [node, ...]}.
            strays: dict[str, list[NodeTarget]] = {}
            for target in targets:
                status = statuses.get(target.node_id)
                if (
                    status is not None
                    and status.state in (NodeState.READY, NodeState.RECORDING)
                    and status.session_id
                    and (
                        status.session_id != recording_id
                        # It dropped out and is back still recording: stop it.
                        or target.node_id in self._lost_nodes.get(recording_id, set())
                    )
                ):
                    strays.setdefault(status.session_id, []).append(target)

            if running:
                record = running[0]
                self._exclude_lost_nodes(record.session_id, statuses)
                # After a Core restart, tell the live timeline again which
                # session is recording.
                if self._recording.recording_session_id != record.session_id:
                    self._recording.recording_started(record.session_id, record.dut_id)
                stray_ids = {t.node_id for nodes in strays.values() for t in nodes}
                missing = [
                    t
                    for t in targets
                    if t.node_id not in stray_ids
                    and t.node_id not in self._lost_nodes.get(record.session_id, set())
                    and not _is_recording(statuses.get(t.node_id), record.session_id)
                ]
                dut = _checked(await self._duts.get(record.dut_id)) if missing else None
            elif open_sessions and targets:
                record = open_sessions[0]
                # No Capture is active yet, so keep this prepared session
                # open and let unavailable Nodes join when they recover.
                self._lost_nodes.pop(record.session_id, None)
                return await self._send_pending(
                    record,
                    _checked(await self._duts.get(record.dut_id)),
                    targets,
                    exclude_lost=False,
                )
            else:
                record, missing, dut = None, [], None

        # Outside the lock: a node that does not answer must not hold up the
        # analyst's Start or Stop.
        results: list[NodeResult] = []
        for session_id, nodes in strays.items():
            results += await self._nodes.stop(nodes, session_id)
        if missing:
            results += await self._join_recording(record, dut, missing)
        return results

    async def _join_recording(
        self, record: SessionRecord, dut: Dut, nodes: list[NodeTarget]
    ) -> list[NodeResult]:
        """Send the session (if missing) and Start to nodes not recording it.

        If the session was stopped meanwhile, the nodes that started are
        stopped again, so none keeps recording a stopped session.
        """
        session_id = record.session_id
        results = await self._send_pending(record, dut, nodes)
        excluded = self._lost_nodes.get(session_id, set())
        ready = [
            target for target in nodes
            if target.node_id not in excluded
            and self._nodes.is_ready_for(target.node_id, session_id)
        ]
        started = await self._nodes.start(ready, session_id) if ready else []
        results += started
        joined = _ok_targets(ready, started)
        if not joined:
            return results
        async with self._lock:
            latest = await self._repository.get(session_id)
            if latest is None or latest.status is not SessionStatus.RUNNING:
                results += await self._nodes.stop(joined, session_id)
                return results
            known = self._recording_nodes.setdefault(session_id, [])
            known += [t for t in joined if t.node_id not in {k.node_id for k in known}]
            log.info(
                "node(s) %s joined session %s",
                ", ".join(t.node_id for t in joined),
                session_id,
            )
        return results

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

    async def recount_sessions(
        self, session_ids: Collection[str] | None = None
    ) -> list[str]:
        """Make event_count equal the events stored, for completed sessions (C-21).

        One aggregation counts every session's events. A session whose stored
        event_count differs is counted again with the query the pages use,
        then saved inside the session lock. A session being deleted, or gone,
        is never saved, so a deleted session does not come back.

        Args:
            session_ids: Only these sessions; None for every completed one.

        Returns:
            The IDs of the sessions whose event_count was corrected.

        Raises:
            StorageUnavailable: If Elasticsearch cannot answer.
        """
        records = [
            record
            for record in await self._repository.find_stored()
            if session_ids is None or record.session_id in session_ids
        ]
        if not records:
            return []
        counts = await self._events.count_by_session([r.session_id for r in records])
        corrected = []
        for record in records:
            if counts[record.session_id] == record.event_count:
                continue
            count = await self._events.count_for_session(record.session_id)
            async with self._lock:
                if record.session_id in self._deleting:
                    continue
                latest = await self._repository.get(record.session_id)
                if not _is_counted(latest) or latest.event_count == count:
                    continue
                await self._repository.save(
                    latest.model_copy(update={"event_count": count})
                )
            log.info(
                "event count of session %s corrected from %d to %d",
                record.session_id,
                latest.event_count,
                count,
            )
            corrected.append(record.session_id)
        return corrected

    def schedule_recount(self, session_ids: Collection[str]) -> None:
        """Recount these sessions soon: events arrived for them (C-21).

        The live timeline calls this for the events it does not show, which
        include late events of a session already counted. Sessions that are
        not completed are ignored by the recount. Calls that come close
        together share one recount.

        Args:
            session_ids: The sessions the events belong to.
        """
        self._recount_pending.update(session_ids)
        if self._recount_task is None or self._recount_task.done():
            self._recount_task = asyncio.create_task(self._recount_pending_later())

    def cancel_scheduled_recount(self) -> None:
        """Cancel a recount still waiting (at shutdown)."""
        if self._recount_task is not None:
            self._recount_task.cancel()

    async def _recount_pending_later(self) -> None:
        await asyncio.sleep(self._late_recount_delay_s)
        session_ids, self._recount_pending = self._recount_pending, set()
        try:
            corrected = await self.recount_sessions(session_ids)
        except StorageUnavailable as error:
            log.warning(
                "late events not counted yet (%s); the regular recount retries", error
            )
            return
        except Exception:
            log.exception("late events not counted yet; the regular recount retries")
            return
        try:
            await self._export(corrected)
        except Exception as error:  # noqa: BLE001
            log.warning("session export failed: %s", error)

    async def _export(self, session_ids: Collection[str]) -> None:
        """Write the folder of each of these sessions, except one being deleted.

        Does not hold the session lock. Every session is tried; the first
        failure is raised after the others were written.

        A failed export is not retried until the next recount or the first
        download (which writes on demand)."""
        if self.exporter is None:
            return
        failure: Exception | None = None
        for session_id in session_ids:
            if session_id in self._deleting:
                continue
            try:
                await self.exporter.write(session_id)
            except NotFound:
                continue    # deleted meanwhile
            except Exception as error:  # noqa: BLE001
                failure = failure or error
        if failure is not None:
            raise failure

    async def _recount_if_due(self) -> list[str]:
        now_s = time.monotonic()
        if now_s - self._last_recount_s < self._recount_interval_s:
            return []
        self._last_recount_s = now_s
        return await self.recount_sessions()

    async def run_sync(self, interval_s: float) -> None:
        """Every interval_s, forever: sync() the session that is set up,
        count_stopped_sessions(), and every recount_interval_s
        recount_sessions(). One failing does not skip the others, and errors
        never stop the loop.

        Each problem is logged once, as one line, and again only when it
        changes; one more line says when sync works again. A full traceback is
        logged only for errors that are not known storage or node problems."""
        last_problem: str | None = None
        while True:
            await asyncio.sleep(interval_s)
            problem: str | None = None
            steps = (
                (self.sync, False),    # returns NodeResults, not session IDs
                (self.count_stopped_sessions, True),
                (self._recount_if_due, True),
            )
            for step, returns_session_ids in steps:
                try:
                    result = await step()
                    if returns_session_ids:
                        await self._export(result or [])
                except (StorageUnavailable, NotFound, Conflict, OSError) as error:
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

    # --- Stored sessions --------------------------------------------------------

    async def read_stored_sessions(self) -> list[StoredSession]:
        """Read the completed sessions with their DUT, newest first.

        Returns:
            The stopped and counted sessions. A session whose DUT document is
            gone is still listed, with ``dut`` null.

        Raises:
            StorageUnavailable: If Elasticsearch cannot answer.
        """
        duts: dict[str, Dut | None] = {}
        sessions = []
        for record in await self._repository.find_stored():
            if record.dut_id not in duts:
                try:
                    duts[record.dut_id] = await self._duts.get(record.dut_id)
                except NotFound:
                    duts[record.dut_id] = None
            sessions.append(
                StoredSession(**record.model_dump(), dut=duts[record.dut_id])
            )
        return sessions

    async def read_summary(self, session_id: str) -> SessionSummary:
        """Read the Nodes, buses and decode errors of a session.

        The Nodes are never stored, so they are worked out from the events.

        Args:
            session_id: The session to summarise.

        Returns:
            Each Node with its buses and their protocols, and how many events
            had a decode error.

        Raises:
            NotFound: If the session does not exist.
            StorageUnavailable: If Elasticsearch cannot answer.
        """
        await self._record(session_id)
        nodes, bus_errors = await self._events.read_summary(session_id)
        return SessionSummary(
            session_id=session_id,
            capture_nodes=[
                SummaryNode(
                    node_id=node_id,
                    buses=[
                        SummaryBus(bus_name=bus_name, protocols=protocols)
                        for bus_name, protocols in buses.items()
                    ],
                )
                for node_id, buses in nodes.items()
            ],
            bus_errors=bus_errors,
        )

    async def read_events_page(
        self, session_id: str, request: PageRequest
    ) -> EventPage:
        """Read one page of a session's events, in time order (C-17).

        Documents that are not valid events are left out and logged.

        Args:
            session_id: The session to read.
            request: Which page: the first, after or before a position, or
                the newest; and which event types (C-18).

        Returns:
            The events, cursors for the pages before and after (null when
            there is none), and how many stored events match.

        Raises:
            NotFound: If the session does not exist.
            StorageUnavailable: If Elasticsearch cannot answer.
        """
        await self._record(session_id)
        event_filter = request.event_filter
        if event_filter.event_types is not None and not event_filter.event_types:
            return EventPage(
                session_id=session_id, events=[], previous=None, next=None, total=0
            )
        is_backwards = request.before is not None or request.is_newest_page
        position = request.before if is_backwards else request.after
        # One past the page tells whether there is more that way.
        fetched = await self._events.read_page(
            session_id, request.size + 1, position, is_backwards, event_filter
        )
        hits = _drop_copies(fetched)
        # Copies are dropped first, so a page is full; if that leaves it short,
        # there may still be more after the copies: the next request finds out.
        has_more = len(hits) > request.size or len(fetched) > request.size
        hits = hits[: request.size]
        if is_backwards:
            hits.reverse()
        previous, following = _derive_page_links(hits, has_more, is_backwards, request)
        return EventPage(
            session_id=session_id,
            events=_parse_events(hits, session_id),
            previous=encode_cursor(previous) if previous is not None else None,
            next=encode_cursor(following) if following is not None else None,
            total=await self._events.count_matching(session_id, event_filter),
        )

    async def read_event_types(self, session_id: str) -> EventTypeCounts:
        """Read the event types a session has, with how many events of each.

        Args:
            session_id: The session to read.

        Returns:
            One entry per event type, so the filter offers only what is there.

        Raises:
            NotFound: If the session does not exist.
            StorageUnavailable: If Elasticsearch cannot answer.
        """
        await self._record(session_id)
        counts = await self._events.read_event_types(session_id)
        return EventTypeCounts(
            session_id=session_id,
            event_types=[
                EventTypeCount(event_type=name, count=count)
                for name, count in counts.items()
            ],
        )

    async def delete(self, session_id: str) -> DeleteResult:
        """Delete a completed session and all its events, never its DUT (C-16).

        Only the checks hold the session lock. Deleting the events can take
        up to DELETE_TIMEOUT_S, and a completed session never changes again,
        so Start, Stop, setup and the sync loop do not wait for it.

        Args:
            session_id: The session to delete.

        Returns:
            The session ID and how many events were deleted.

        Raises:
            NotFound: If the session does not exist.
            Conflict: If it is recording, set up, not counted yet, or being
                deleted already.
            StorageUnavailable: If Elasticsearch cannot answer, or did not
                delete every event (Delete can be tried again).
        """
        async with self._lock:
            if session_id in self._deleting:
                raise Conflict(f"Session {session_id} is being deleted.")
            record = await self._record(session_id)
            if record.status is SessionStatus.RUNNING:
                raise Conflict(
                    f"Session {session_id} is recording. Stop it before deleting it."
                )
            if record.status is SessionStatus.CONFIGURED:
                raise Conflict(
                    f"Session {session_id} is set up for recording and cannot be deleted."
                )
            if record.status is SessionStatus.STOPPED and record.event_count is None:
                raise Conflict(
                    f"Session {session_id} has just stopped and its events are still being "
                    "counted. Try again in a few seconds."
                )
            self._deleting.add(session_id)
        try:
            # Events first: if this fails, the session is still listed and
            # Delete can be tried again; no events are left without a session.
            deleted = await self._events.delete_for_session(session_id)
            await self._repository.delete(session_id)
            self._recording_nodes.pop(session_id, None)
            self._lost_nodes.pop(session_id, None)
            return DeleteResult(session_id=session_id, deleted_events=deleted)
        finally:
            self._deleting.discard(session_id)

    def is_deleting(self, session_id: str) -> bool:
        """Whether a delete of this session is under way."""
        return session_id in self._deleting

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
        self,
        record: SessionRecord,
        dut: Dut,
        targets: list[NodeTarget],
        exclude_lost: bool = True,
    ) -> list[NodeResult]:
        """Send JSON 2 to the nodes not ready for this session yet. Nodes that
        fail are marked error, so they are sent it again next time."""
        statuses = {s.node_id: s for s in await self._nodes.statuses()}
        if exclude_lost:
            self._exclude_lost_nodes(record.session_id, statuses)
        excluded = self._lost_nodes.get(record.session_id, set()) if exclude_lost else set()
        pending = [
            t for t in targets
            if t.node_id not in excluded
            and not self._nodes.is_ready_for(t.node_id, record.session_id)
        ]
        if not pending:
            return []
        return await self._nodes.send_session(pending, _node_info(record, dut))

    def _exclude_lost_nodes(self, session_id: str, statuses: dict[str, NodeStatus]) -> None:
        lost = self._lost_nodes.setdefault(session_id, set())
        lost.update(self._nodes.take_timed_out_nodes())
        lost.update(
            node_id for node_id, status in statuses.items()
            if status.state is NodeState.UNREACHABLE
        )


def encode_cursor(position: list) -> str:
    """Encode an event's sort position as an opaque, URL-safe cursor.

    The web application builds the same cursor from a live packet
    (``storedWindow.js`` ``cursorFor``), so the two change together (C-19).

    Args:
        position: ``[timestamp_ns, node_id, psf.event_id]``.

    Returns:
        The position as compact JSON in URL-safe base64, without padding.
    """
    raw = json.dumps(position, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> list:
    """Decode a cursor back into a sort position.

    Args:
        cursor: A cursor from ``encode_cursor``.

    Returns:
        The sort position ``[timestamp_ns, node_id, psf.event_id]``.

    Raises:
        ValueError: If it is not a cursor this API made.
    """
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        position = json.loads(raw)
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise ValueError("not a cursor from this API") from None
    if not _is_sort_position(position):
        raise ValueError("not a cursor from this API")
    return position


def _is_sort_position(value: object) -> bool:
    return (
        isinstance(value, list)
        and len(value) == len(PAGE_SORT_FIELDS)
        and all(isinstance(v, (str, int, float)) or v is None for v in value)
        and not any(isinstance(v, bool) for v in value)
    )


def _get_event_id(hit: dict) -> str | None:
    return (hit["_source"].get("psf") or {}).get("event_id")


def _drop_copies(hits: list[dict]) -> list[dict]:
    """Drop copies of a resent event (same psf.event_id and position).

    They sort next to each other, so only neighbours need comparing; a copy at
    a page edge is skipped by search_after, which continues after equal values.
    """
    kept: list[dict] = []
    for hit in hits:
        is_copy = (
            bool(kept)
            and hit["sort"] == kept[-1]["sort"]
            and _get_event_id(hit) is not None
            and _get_event_id(hit) == _get_event_id(kept[-1])
        )
        if not is_copy:
            kept.append(hit)
    return kept


def _derive_page_links(
    hits: list[dict], has_more: bool, is_backwards: bool, request: PageRequest
) -> tuple[list | None, list | None]:
    """Derive the sort positions of the pages before and after (None: none)."""
    if not hits:
        return None, None
    if is_backwards:
        previous = hits[0]["sort"] if has_more else None
        # The newest page is the end: a recording session's later events
        # reach the web application through the live stream.
        following = None if request.is_newest_page else hits[-1]["sort"]
        return previous, following
    previous = hits[0]["sort"] if request.after is not None else None
    following = hits[-1]["sort"] if has_more else None
    return previous, following


def _parse_events(hits: list[dict], session_id: str) -> list[dict]:
    """The hits as events in the live stream's form; invalid ones are logged."""
    events = []
    skipped = 0
    for hit in hits:
        try:
            events.append(Event.from_dict(hit["_source"]).to_dict())
        except (ValueError, TypeError):
            skipped += 1
    if skipped:
        log.warning(
            "session %s: left out %d stored document(s) that are not valid events",
            session_id,
            skipped,
        )
    return events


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


def _is_recording(status: NodeStatus | None, session_id: str) -> bool:
    return (
        status is not None
        and status.state is NodeState.RECORDING
        and status.session_id == session_id
    )


def _failed(results: list[NodeResult]) -> bool:
    return any(not r.ok for r in results)


def _count_failed(results: list[NodeResult]) -> int:
    return sum(not r.ok for r in results)


def _ok_targets(targets: list[NodeTarget], results: list[NodeResult]) -> list[NodeTarget]:
    ok_ids = {r.node_id for r in results if r.ok}
    return [t for t in targets if t.node_id in ok_ids]


def _is_counted(record: SessionRecord | None) -> bool:
    """Whether the record is a completed session: stopped, events counted."""
    return (
        record is not None
        and record.status is SessionStatus.STOPPED
        and record.event_count is not None
    )
