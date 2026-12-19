"""Session Router: DUTs (GET/POST /duts, GET /duts/{dut_id}) and sessions
(set up, read, start, stop, and the events stored for one), and the stored
sessions File > Open session shows (list, summary, events page by page,
delete).

A saved DUT cannot be edited: sessions refer to it by dut_id, so changing it
would change what every past session recorded. A different device (or the
same one at another voltage) is a new DUT."""

import asyncio
import re
import tempfile
import zipfile
from pathlib import Path as FsPath
from typing import Annotated

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import StreamingResponse

from app.errors import Conflict, NotFound
from app.ids import ID_PATTERN
from app.models.dut import Dut, DutInput
from app.models.session import (
    CurrentSession,
    DeleteResult,
    EventFilter,
    EventPage,
    EventTypeCounts,
    PageRequest,
    Session,
    SessionEvents,
    SessionInput,
    SessionSetup,
    SessionSummary,
    StopResult,
    StoredSession,
)
from app.session.repository import DUT_LIST_LIMIT
from app.session.service import DutService, SessionService, decode_cursor

ResourceId = Annotated[str, Path(pattern=ID_PATTERN)]
Cursor = Annotated[str | None, Query(pattern=r"^[A-Za-z0-9_-]{1,512}$")]
# An event type as the Node writes it (onboard, network, injection).
EVENT_TYPE_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
EVENT_TYPE_MAX = 20

EVENT_PAGE_SIZE = 2000
EVENT_PAGE_MAX = 5000

duts = APIRouter(prefix="/duts", tags=["dut"])
sessions = APIRouter(prefix="/sessions", tags=["session"])


def get_dut_service(request: Request) -> DutService:
    return request.app.state.dut_service


def get_session_service(request: Request) -> SessionService:
    return request.app.state.session_service


# --- DUTs ---------------------------------------------------------------------------


@duts.get("", response_model=list[Dut])
async def list_duts(
    limit: Annotated[int, Query(ge=1, le=DUT_LIST_LIMIT)] = DUT_LIST_LIMIT,
    service: DutService = Depends(get_dut_service),
):
    """Read the saved DUTs, newest first.

    Args:
        limit: The most DUTs to return; the session setup asks for the
            newest 5. Every DUT stays stored.
        service: The DUT service.

    Returns:
        The newest saved DUTs, at most limit.
    """
    return await service.list(limit)


@duts.post("", response_model=Dut, status_code=201)
async def create_dut(data: DutInput, service: DutService = Depends(get_dut_service)):
    return await service.create(data)


@duts.get("/{dut_id}", response_model=Dut)
async def read_dut(dut_id: ResourceId, service: DutService = Depends(get_dut_service)):
    return await service.get(dut_id)


# --- Sessions -----------------------------------------------------------------------


@sessions.post("", response_model=SessionSetup, status_code=201)
async def create_session(
    data: SessionInput, service: SessionService = Depends(get_session_service)
):
    """Save the session + DUT setup and send it to every configured node.

    201 even if a node refused: each node's answer is in "nodes", and Start
    retries the ones that are not ready."""
    return await service.create(data)


@sessions.get("", response_model=list[StoredSession])
async def read_stored_sessions(service: SessionService = Depends(get_session_service)):
    """Read the completed sessions (stopped, events counted), newest first.

    Each comes with its DUT. The one recording or set up is not listed.

    Args:
        service: The session service.

    Returns:
        The stored sessions File > Open session lists (C-15).
    """
    return await service.read_stored_sessions()


# Declared before /{session_id}, or "current" would be read as a session ID.
@sessions.get("/current", response_model=CurrentSession)
async def read_current_session(service: SessionService = Depends(get_session_service)):
    return await service.current()


def _exporter(service: SessionService):
    exporter = service.exporter
    if exporter is None:
        raise HTTPException(503, "Session export is not configured")
    return exporter


@sessions.get("/export-folder")
async def read_export_folder(service: SessionService = Depends(get_session_service)):
    """Where Core writes each stored session's folder, for the web application
    to show."""
    return {"folder": str(_exporter(service).export_dir)}


EXPORT_FILES = ("session.json", "events.ndjson", "SHA256SUMS")
ZIP_SPOOL_BYTES = 32 * 1024 * 1024


def _zip_folder(folder: FsPath):
    """Zip a session folder's three files under its own name; returns the
    spooled file, rewound."""
    out = tempfile.SpooledTemporaryFile(max_size=ZIP_SPOOL_BYTES)
    try:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in EXPORT_FILES:
                archive.write(folder / name, f"{folder.name}/{name}")
    except BaseException:
        out.close()
        raise
    out.seek(0)
    return out


def _iter_and_close(out, chunk: int = 64 * 1024):
    try:
        while data := out.read(chunk):
            yield data
    finally:
        out.close()


@sessions.get("/{session_id}/export")
async def export_session(
    session_id: ResourceId, service: SessionService = Depends(get_session_service)
):
    """Download a stored session as a zip of its export folder.

    Raises:
        NotFound: The session is unknown (404).
        Conflict: The session is not stored yet (409).
    """
    exporter = _exporter(service)
    await service.get(session_id)  # 404 if unknown
    out = None
    for _ in range(3):
        if exporter.folder_for(session_id) is None:
            try:
                await exporter.write(session_id)
            except NotFound:
                raise Conflict(f"Session {session_id} is not stored yet") from None
        async with exporter.reading():
            folder = exporter.folder_for(session_id)
            if folder is not None:
                out = await asyncio.to_thread(_zip_folder, folder)
                break
    if out is None:
        raise HTTPException(503, "The session folder is not available; try again")
    plain = re.sub(r'[^\x20-\x7e]|"', "_", folder.name)
    disposition = (
        f'attachment; filename="{plain}.zip"; '
        f"filename*=UTF-8''{quote(folder.name + '.zip', safe='')}"
    )
    return StreamingResponse(
        _iter_and_close(out),
        media_type="application/zip",
        headers={"Content-Disposition": disposition},
    )


@sessions.get("/{session_id}", response_model=Session)
async def read_session(
    session_id: ResourceId, service: SessionService = Depends(get_session_service)
):
    return await service.get(session_id)


@sessions.get("/{session_id}/events", response_model=SessionEvents)
async def read_session_events(
    session_id: ResourceId, service: SessionService = Depends(get_session_service)
):
    """The session's events stored so far (Fluent Bit -> Elasticsearch), in
    time order. The live timeline loads them after a page reload."""
    return await service.events(session_id)


@sessions.get("/{session_id}/search")
async def search_session_events(
    session_id: ResourceId,
    q: str = Query(min_length=1, max_length=256),
    service: SessionService = Depends(get_session_service),
):
    try:
        results, truncated = await service.search_events(session_id, q.strip())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"session_id": session_id, "results": results, "truncated": truncated}


@sessions.get("/{session_id}/psf-keys")
async def read_session_psf_keys(
    session_id: ResourceId, service: SessionService = Depends(get_session_service)
):
    return {"session_id": session_id, "keys": await service.psf_keys(session_id)}


@sessions.get("/{session_id}/events/page", response_model=EventPage)
async def read_session_events_page(
    session_id: ResourceId,
    after: Cursor = None,
    before: Cursor = None,
    size: Annotated[int, Query(ge=1, le=EVENT_PAGE_MAX)] = EVENT_PAGE_SIZE,
    is_newest_page: Annotated[bool, Query(alias="last")] = False,
    event_type: Annotated[list[str] | None, Query()] = None,
    exclude_event_type: Annotated[list[str] | None, Query()] = None,
    service: SessionService = Depends(get_session_service),
):
    """Read one page of the session's stored events, in time order (C-17).

    Works for the recording session too. Give at most one of ``after``,
    ``before`` and ``last``; with none, the first page.

    Args:
        session_id: The session to read.
        after: The page after this cursor (an earlier page's ``next``).
        before: The page before this cursor (an earlier page's ``previous``).
        size: The most events in the page.
        is_newest_page: ``last=true``: the newest page.
        event_type: Only events of these types (repeat for several).
        exclude_event_type: None of these types (repeat for several); the web
            application sends the types turned off (C-18).
        service: The session service.

    Returns:
        The page, its ``previous`` and ``next`` cursors, and ``total``.
    """
    if sum(bool(option) for option in (after, before, is_newest_page)) > 1:
        raise HTTPException(422, "give only one of after, before and last")
    _check_event_types("event_type", event_type)
    _check_event_types("exclude_event_type", exclude_event_type)
    try:
        after_position = decode_cursor(after) if after else None
        before_position = decode_cursor(before) if before else None
    except ValueError as exc:
        raise HTTPException(422, f"cursor: {exc}") from None
    request = PageRequest(
        size=size,
        after=after_position,
        before=before_position,
        is_newest_page=is_newest_page,
        event_filter=EventFilter(
            event_types=tuple(event_type) if event_type is not None else None,
            exclude_types=tuple(exclude_event_type or ()),
        ),
    )
    return await service.read_events_page(session_id, request)


def _check_event_types(name: str, values: list[str] | None) -> None:
    if values is None:
        return
    if len(values) > EVENT_TYPE_MAX:
        raise HTTPException(422, f"{name}: at most {EVENT_TYPE_MAX} event types")
    if not all(EVENT_TYPE_PATTERN.match(value) for value in values):
        raise HTTPException(422, f"{name}: letters, digits and . _ : - only, 1 to 64")


@sessions.get("/{session_id}/event-types", response_model=EventTypeCounts)
async def read_session_event_types(
    session_id: ResourceId, service: SessionService = Depends(get_session_service)
):
    """Read the event types the session has, with how many events of each.

    Args:
        session_id: The session to read.
        service: The session service.

    Returns:
        One entry per event type, for the filter chips (C-18).
    """
    return await service.read_event_types(session_id)


@sessions.get("/{session_id}/summary", response_model=SessionSummary)
async def read_session_summary(
    session_id: ResourceId, service: SessionService = Depends(get_session_service)
):
    """Read the Nodes and buses that recorded the session, and its decode errors.

    Args:
        session_id: The session to read.
        service: The session service.

    Returns:
        Worked out from the session's events, since Nodes are never stored.
    """
    return await service.read_summary(session_id)


@sessions.delete("/{session_id}", response_model=DeleteResult)
async def delete_session(
    session_id: ResourceId, service: SessionService = Depends(get_session_service)
):
    """Delete a completed session and all its events, for good (C-16).

    Its DUT is kept. 409 while it is recording, set up, or its events are
    being counted.

    Args:
        session_id: The session to delete.
        service: The session service.

    Returns:
        The session ID and how many events were deleted.
    """
    return await service.delete(session_id)


@sessions.post("/{session_id}/start", response_model=Session)
async def start_session(
    session_id: ResourceId, service: SessionService = Depends(get_session_service)
):
    """Send the session + DUT info to every configured node, then start them."""
    return await service.start(session_id)


@sessions.post("/{session_id}/stop", response_model=StopResult)
async def stop_session(
    session_id: ResourceId, service: SessionService = Depends(get_session_service)
):
    """Close a session and return its Nodes to Online."""
    return await service.stop(session_id)


@sessions.post("/{session_id}/capture/stop", response_model=StopResult)
async def stop_capture(
    session_id: ResourceId, service: SessionService = Depends(get_session_service)
):
    """Stop Capture while keeping the session open and Nodes Ready."""
    return await service.stop_capture(session_id)


@sessions.post("/{session_id}/close", response_model=StopResult)
async def close_session(
    session_id: ResourceId, service: SessionService = Depends(get_session_service)
):
    """Stop Capture if needed and close the session on every participating Node."""
    return await service.close_session(session_id)


# The module's one router, like live_timeline's: main.py includes only this.
router = APIRouter()
router.include_router(duts)
router.include_router(sessions)
