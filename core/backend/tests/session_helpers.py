"""Shared helpers for the session tests: simulated Nodes, an app built on
in-memory storage, and sessions recorded with stored events."""

import asyncio
import json
from datetime import timedelta

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.errors import register_error_handlers
from app.node.client import NodeClient
from app.node.directory import EnvNodeDirectory
from app.node.service import NodeService
from app.session.repository import (
    InMemoryDutRepository,
    InMemoryEventRepository,
    InMemorySessionRepository,
)
from app.session.router import router as session_router
from app.session.service import DutService, SessionService

NODES = "pi-a=http://pi-a:9000,pi-b=http://pi-b:9000"
DUT = {
    "name": "Smart lock",
    "model": "ESP32-WROOM",
    "voltage_v": 3.3,
    "notes": "UART near U3",
}


class FakeNodes:
    """Simulated Node agents answering the D-33 routes.

    Each request is recorded under a short name: "/session" (POST
    /api/v1/sessions, the common session config), "/start" (capture/start,
    the Node's capture config), "/stop" (capture/stop) and "/close".
    refuse = {(node_id, short name): (status, body)}. The real agent is
    exercised in test_node_agent.py.
    """

    NAMES = (
        ("/api/v1/sessions", "/session"),
        ("/capture/start", "/start"),
        ("/capture/stop", "/stop"),
        ("/close", "/close"),
    )

    def __init__(self):
        self.requests: list[tuple[str, str, str, dict | None]] = (
            []
        )  # (node, method, name, body)
        self.headers: list[dict] = []
        self.refuse: dict[tuple[str, str], tuple[int, dict]] = {}
        self.unreachable: set[str] = set()

    def handler(self, request: httpx.Request) -> httpx.Response:
        node = request.url.host
        if node in self.unreachable:
            raise httpx.ConnectError("no route to host", request=request)
        body = json.loads(request.content) if request.content else None
        path = request.url.path
        name = next(
            (short for suffix, short in self.NAMES if path.endswith(suffix)), path
        )
        self.requests.append((node, request.method, name, body))
        self.headers.append(dict(request.headers))
        status, answer = self.refuse.get((node, name), (200, {"state": "Ready"}))
        return httpx.Response(status, json=answer)

    def calls(self, path: str) -> list[str]:
        return sorted(node for node, _, p, _ in self.requests if p == path)


def build(nodes: str = NODES):
    fake = FakeNodes()
    duts = InMemoryDutRepository()
    sessions = InMemorySessionRepository()
    node_service = NodeService(
        EnvNodeDirectory.from_string(nodes),
        NodeClient(transport=httpx.MockTransport(fake.handler)),
    )
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(session_router)
    app.state.dut_service = DutService(duts)
    app.state.session_service = SessionService(
        sessions, app.state.dut_service, node_service, InMemoryEventRepository()
    )
    return TestClient(app), fake, duts


def confirm_setup(client: TestClient, **dut_overrides) -> dict:
    """The analyst's Confirm: save a DUT, then the session (which is sent to the nodes)."""
    dut = client.post("/duts", json={**DUT, **dut_overrides}).json()
    response = client.post(
        "/sessions",
        json={"name": "Lock run 1", "analyst": "Analyst A", "dut_id": dut["dut_id"]},
    )
    assert response.status_code == 201, response.text
    return response.json()


def setup_session(client: TestClient, **dut_overrides) -> dict:
    return confirm_setup(client, **dut_overrides)["session"]


def count_later(client: TestClient) -> list[str]:
    """The sync's count step, run once as if count_after_s had passed."""
    service = client.app.state.session_service
    service._count_after = timedelta(0)
    return asyncio.run(service.count_stopped_sessions())


def record_session(
    client: TestClient, events: list[dict] | None = None, counted: bool = True
) -> dict:
    """Set up, start and stop a session with these stored events; count them
    unless counted is False. Returns the session."""
    session = setup_session(client)
    session_id = session["session_id"]
    client.post(f"/sessions/{session_id}/start")
    service = client.app.state.session_service
    stored_events = [
        dict(e, session_id=session_id, dut_id=session["dut_id"]) for e in events or []
    ]
    service._events.events[session_id] = stored_events
    service._events.counts[session_id] = len(stored_events)
    client.post(f"/sessions/{session_id}/stop")
    if counted:
        count_later(client)
    return session


def stored_event(
    n: int, node: str = "pi-a", event_id: str | None = None, **psf
) -> dict:
    """A stored event n ms after 10:00:00, in the wiresploit-event shape."""
    return {
        "timestamp": f"2026-12-03T10:00:00.{n:03d}000000Z",
        "node_id": node,
        "event_type": "onboard",
        "protocol": "uart",
        "duration": 10,
        "length_bytes": 1,
        "payload_hex": "41",
        "psf": {**psf, "event_id": event_id or f"e-{node}-{n}"},
    }
