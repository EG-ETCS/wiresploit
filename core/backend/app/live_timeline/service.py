"""LiveTimelineService — parses ingested batches, orders them, streams them to every viewer.

Only events of the session being recorded are shown: an event must carry the
session_id AND the dut_id that the Core generated for that session (the node
got both in the session info at Confirm, and stamps every event with them).
The Session Service says when a recording starts and stops. Anything else is
rejected here (it is still stored by Fluent Bit in Elasticsearch):

  no_session     nothing is recording
  other_session  a session_id that is not the one recording
  wrong_dut      the right session_id but another dut_id

After Stop, events of that session are still accepted for STOP_GRACE_S, since
some are still on their way through Fluent Bit when Stop is pressed.

Events that are not shown may be late events of a session already stopped
and counted: their session IDs go to on_events_outside_recording, which main.py
sets to the Session Service's schedule_recount, so the stored event_count is
corrected (C-21).

Any number of viewers (browser tabs, tools/watch_stream.py) can watch at once:
each gets every batch through its own queue. A viewer too slow to keep up
misses batches (counted in dropped_for_ui); the others are not affected.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import Counter
from collections.abc import Callable
from typing import AsyncIterator

from app.live_timeline.reorder_buffer import ReorderBuffer
from app.models.event import Event

log = logging.getLogger(__name__)

STOP_GRACE_S = 10.0


class LiveTimelineService:
    def __init__(
        self,
        buffer: ReorderBuffer,
        tick_s: float = 0.02,          # how often ordered events are released
        queue_size: int = 1_000,       # batches waiting for each viewer
        heartbeat_s: float = 15.0,
    ) -> None:
        self._buffer = buffer
        self._tick_s = tick_s
        self._queue_size = queue_size
        self._heartbeat_s = heartbeat_s
        self._viewers: set[asyncio.Queue] = set()
        self._task: asyncio.Task | None = None
        self.dropped_for_ui = 0        # delivery only — Elasticsearch still has them
        self._recording: tuple[str, str] | None = None            # (session_id, dut_id)
        self._ending: tuple[str, str, float] | None = None        # stopped, accepted until deadline
        self.rejected_by_reason: Counter[str] = Counter()
        self._reported: set[tuple[str, str, str]] = set()         # log each kind once
        # Told the session IDs of the events not shown (C-21); set by main.py.
        self.on_events_outside_recording: Callable[[set[str]], None] | None = None

    # ---- the session being recorded (set by the Session Service) ---------
    def recording_started(self, session_id: str, dut_id: str) -> None:
        if self._recording != (session_id, dut_id):
            self._reported.clear()
        self._recording = (session_id, dut_id)
        self._ending = None

    def recording_stopped(self, session_id: str, grace_s: float = STOP_GRACE_S) -> None:
        if self._recording and self._recording[0] == session_id:
            self._ending = (*self._recording, time.monotonic() + grace_s)
            self._recording = None

    @property
    def recording_session_id(self) -> str | None:
        return self._recording[0] if self._recording else None

    def _session_problem(self, event: Event) -> str | None:
        """Why this event is not part of the session being recorded, or None."""
        accepted = [self._recording] if self._recording else []
        if self._ending and time.monotonic() < self._ending[2]:
            accepted.append(self._ending[:2])
        for session_id, dut_id in accepted:
            if event.session_id == session_id:
                return None if event.dut_id == dut_id else "wrong_dut"
        return "other_session" if accepted else "no_session"

    # ---- lifecycle -------------------------------------------------------
    async def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    # ---- ingest (from Fluent Bit) ----------------------------------------
    def ingest(self, body: bytes) -> dict[str, int]:
        """Accepts json_lines (one object per line) or a JSON array."""
        accepted = rejected = 0
        outside: set[str] = set()
        for item in self._parse(body):
            try:
                event = Event.from_dict(item)
            except (ValueError, TypeError) as err:
                rejected += 1
                log.warning("rejected event: %s", err)
                continue
            problem = self._session_problem(event)
            if problem:
                rejected += 1
                self.rejected_by_reason[problem] += 1
                self._report(problem, event)
                if event.session_id:
                    outside.add(event.session_id)
                continue
            self._buffer.add(event)
            accepted += 1
        self._tell_outside_recording(outside)
        return {"accepted": accepted, "rejected": rejected}

    def _tell_outside_recording(self, session_ids: set[str]) -> None:
        """Pass on the sessions of events not shown; never fails the ingest."""
        if not session_ids or self.on_events_outside_recording is None:
            return
        try:
            self.on_events_outside_recording(session_ids)
        except Exception:
            # /ingest must answer 200 whatever happens (C-09).
            log.exception("could not schedule a recount for %s", sorted(session_ids))

    def _report(self, problem: str, event: Event) -> None:
        key = (problem, event.session_id, event.dut_id)
        if key in self._reported or len(self._reported) > 1000:
            return
        self._reported.add(key)
        expected = self._recording or (self._ending[:2] if self._ending else None)
        log.warning(
            "events not shown (%s): session %s, DUT %s from node %s; recording: %s",
            problem, event.session_id, event.dut_id, event.node_id,
            f"session {expected[0]}, DUT {expected[1]}" if expected else "nothing",
        )

    @staticmethod
    def _parse(body: bytes) -> list[dict]:
        # Bad bytes must not raise (a 500 makes Fluent Bit retry the batch
        # forever): they become U+FFFD and the event fails to parse instead.
        text = body.decode("utf-8", errors="replace").strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                log.warning("bad JSON array skipped")
                return [None]
        items = []
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError:
                log.warning("bad JSON line skipped")
                items.append(None)   # counted as rejected
        return items

    # ---- ordering loop ---------------------------------------------------
    async def _run(self) -> None:
        while True:
            ready = self._buffer.pop_ready()
            if ready:
                self._deliver(ready)
            await asyncio.sleep(self._tick_s)

    def _deliver(self, events: list[Event]) -> None:
        # Nobody watching: nothing to do (Fluent Bit already stored them in ES).
        for viewer in self._viewers:
            try:
                viewer.put_nowait(events)
            except asyncio.QueueFull:
                self.dropped_for_ui += len(events)

    # ---- stream (to the frontend) ----------------------------------------
    async def stream(self) -> AsyncIterator[list[Event]]:
        """Yields ordered batches for one viewer, and [] as a heartbeat. Every
        viewer gets every batch released while it is connected."""
        queue: asyncio.Queue = asyncio.Queue(maxsize=self._queue_size)
        self._viewers.add(queue)
        try:
            while True:
                try:
                    batch = await asyncio.wait_for(queue.get(), self._heartbeat_s)
                except asyncio.TimeoutError:
                    yield []
                    continue
                yield batch
        finally:
            self._viewers.discard(queue)

    # ---- status ----------------------------------------------------------
    def stats(self) -> dict:
        return {
            "buffered": len(self._buffer),
            "late": self._buffer.late_count,
            "dropped_for_ui": self.dropped_for_ui,
            "viewers_connected": len(self._viewers),
            "recording_session_id": self.recording_session_id,
            "rejected_not_this_session": dict(self.rejected_by_reason),
        }
