"""Session Router: DUTs (GET/POST /duts, GET /duts/{dut_id}) and sessions
(set up, read, start, stop, and the events stored for one).

A saved DUT cannot be edited: sessions refer to it by dut_id, so changing it
would change what every past session recorded. A different device (or the
same one at another voltage) is a new DUT."""
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request

from app.ids import ID_PATTERN
from app.models.dut import Dut, DutInput
from app.models.session import (
    CurrentSession,
    Session,
    SessionEvents,
    SessionInput,
    SessionSetup,
    StopResult,
)
from app.session.service import DutService, SessionService

ResourceId = Annotated[str, Path(pattern=ID_PATTERN)]

duts = APIRouter(prefix="/duts", tags=["dut"])
sessions = APIRouter(prefix="/sessions", tags=["session"])


def get_dut_service(request: Request) -> DutService:
    return request.app.state.dut_service


def get_session_service(request: Request) -> SessionService:
    return request.app.state.session_service


# --- DUTs ---------------------------------------------------------------------------

@duts.get("", response_model=list[Dut])
async def list_duts(service: DutService = Depends(get_dut_service)):
    """Saved DUTs, newest first."""
    return await service.list()


@duts.post("", response_model=Dut, status_code=201)
async def create_dut(data: DutInput, service: DutService = Depends(get_dut_service)):
    return await service.create(data)


@duts.get("/{dut_id}", response_model=Dut)
async def read_dut(dut_id: ResourceId, service: DutService = Depends(get_dut_service)):
    return await service.get(dut_id)


# --- Sessions -----------------------------------------------------------------------

@sessions.post("", response_model=SessionSetup, status_code=201)
async def create_session(data: SessionInput, service: SessionService = Depends(get_session_service)):
    """Save the session + DUT setup and send it to every configured node.

    201 even if a node refused: each node's answer is in "nodes", and Start
    retries the ones that are not ready."""
    return await service.create(data)


# Declared before /{session_id}, or "current" would be read as a session ID.
@sessions.get("/current", response_model=CurrentSession)
async def read_current_session(service: SessionService = Depends(get_session_service)):
    return await service.current()


@sessions.get("/{session_id}", response_model=Session)
async def read_session(session_id: ResourceId, service: SessionService = Depends(get_session_service)):
    return await service.get(session_id)


@sessions.get("/{session_id}/events", response_model=SessionEvents)
async def read_session_events(session_id: ResourceId, service: SessionService = Depends(get_session_service)):
    """The session's events stored so far (Fluent Bit -> Elasticsearch), in
    time order. The live timeline loads them after a page reload."""
    return await service.events(session_id)


@sessions.get("/{session_id}/search")
async def search_session_events(
    session_id: ResourceId,
    q: str = Query(min_length=1, max_length=256),
    service: SessionService = Depends(get_session_service),
):
    results, truncated = await service.search_events(session_id, q.strip())
    return {"session_id": session_id, "results": results, "truncated": truncated}


@sessions.get("/{session_id}/psf-keys")
async def read_session_psf_keys(session_id: ResourceId, service: SessionService = Depends(get_session_service)):
    return {"session_id": session_id, "keys": await service.psf_keys(session_id)}


@sessions.post("/{session_id}/start", response_model=Session)
async def start_session(session_id: ResourceId, service: SessionService = Depends(get_session_service)):
    """Send the session + DUT info to every configured node, then start them."""
    return await service.start(session_id)


@sessions.post("/{session_id}/stop", response_model=StopResult)
async def stop_session(session_id: ResourceId, service: SessionService = Depends(get_session_service)):
    return await service.stop(session_id)


# The module's one router, like live_timeline's: main.py includes only this.
router = APIRouter()
router.include_router(duts)
router.include_router(sessions)
