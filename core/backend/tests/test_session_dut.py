"""Session + DUT endpoints, and the session info (JSON 2) sent to the nodes.

Storage is in memory and the nodes are simulated with httpx.MockTransport,
so no Elasticsearch or Raspberry Pi is needed.
"""
import asyncio
import json
from datetime import timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.database import ElasticsearchStore
from app.errors import Conflict, register_error_handlers
from app.models.dut import Dut
from app.models.session import EventFilter
from app.node.client import NodeClient
from app.node.directory import EnvNodeDirectory
from app.node.service import NodeService
from app.session.repository import (
    ElasticsearchDutRepository,
    InMemoryDutRepository,
    InMemoryEventRepository,
    InMemorySessionRepository,
)
from app.session.router import router as session_router
from app.session.service import DutService, SessionService

NODES = "pi-a=http://pi-a:9000,pi-b=http://pi-b:9000"
DUT = {"name": "Smart lock", "model": "ESP32-WROOM", "voltage_v": 3.3, "notes": "UART near U3"}


class FakeNodes:
    """Simulated Node agents answering the D-33 routes.

    Each request is recorded under a short name: "/session" (POST
    /api/v1/sessions, the common session config), "/start" (capture/start,
    the Node's capture config), "/stop" (capture/stop) and "/close".
    refuse = {(node_id, short name): (status, body)}. The real agent is
    exercised in test_node_agent.py.
    """

    NAMES = (("/api/v1/sessions", "/session"), ("/capture/start", "/start"),
             ("/capture/stop", "/stop"), ("/close", "/close"))

    def __init__(self):
        self.requests: list[tuple[str, str, str, dict | None]] = []   # (node, method, name, body)
        self.headers: list[dict] = []
        self.refuse: dict[tuple[str, str], tuple[int, dict]] = {}
        self.unreachable: set[str] = set()

    def handler(self, request: httpx.Request) -> httpx.Response:
        node = request.url.host
        if node in self.unreachable:
            raise httpx.ConnectError("no route to host", request=request)
        body = json.loads(request.content) if request.content else None
        path = request.url.path
        name = next((short for suffix, short in self.NAMES if path.endswith(suffix)), path)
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


@pytest.fixture
def env():
    return build()


def confirm_setup(client: TestClient, **dut_overrides) -> dict:
    """The analyst's Confirm: save a DUT, then the session (which is sent to the nodes)."""
    dut = client.post("/duts", json={**DUT, **dut_overrides}).json()
    response = client.post("/sessions", json={"name": "Lock run 1", "analyst": "Analyst A", "dut_id": dut["dut_id"]})
    assert response.status_code == 201, response.text
    return response.json()


def test_session_needs_the_analyst_name():
    client, _, _ = build()
    dut = client.post("/duts", json=DUT).json()
    for body in [{}, {"analyst": ""}, {"analyst": "   "}, {"analyst": None}, {"analyst": "x" * 101}]:
        response = client.post("/sessions", json={"name": "Run", "dut_id": dut["dut_id"], **body})
        assert response.status_code == 422, body
        assert any(e["loc"][-1] == "analyst" for e in response.json()["detail"]), body
    ok = client.post("/sessions", json={"name": "Run", "analyst": "  Analyst A ", "dut_id": dut["dut_id"]})
    assert ok.status_code == 201 and ok.json()["session"]["analyst"] == "Analyst A"

def setup_session(client: TestClient, **dut_overrides) -> dict:
    return confirm_setup(client, **dut_overrides)["session"]


def node_states(client: TestClient) -> dict[str, str]:
    return {n["node_id"]: n["state"] for n in client.get("/sessions/current").json()["nodes"]}


# --- DUT ---------------------------------------------------------------------

def test_dut_id_is_made_by_the_core_and_saved(env):
    client, _, _ = env
    created = client.post("/duts", json=DUT)
    assert created.status_code == 201
    dut = created.json()
    assert dut["dut_id"].startswith("DUT-") and dut["voltage_v"] == 3.3
    assert client.get(f"/duts/{dut['dut_id']}").json() == dut
    assert [d["dut_id"] for d in client.get("/duts").json()] == [dut["dut_id"]]


def test_the_dut_list_can_be_limited_to_the_newest(env):
    client, _, duts = env
    created = []
    for number in range(7):
        dut = client.post("/duts", json={**DUT, "name": f"DUT {number}"}).json()
        created.append(dut["dut_id"])
        # one second apart, so "newest" is not decided by equal times
        record = duts.items[dut["dut_id"]]
        later = record.updated_at + timedelta(seconds=number)
        duts.items[dut["dut_id"]] = record.model_copy(update={"updated_at": later})

    newest = [d["dut_id"] for d in client.get("/duts?limit=5").json()]
    assert newest == created[::-1][:5]
    # every DUT stays stored
    assert len(client.get("/duts").json()) == 7
    assert client.get("/duts?limit=0").status_code == 422


@pytest.mark.parametrize("voltage", [1.8, 2.5, 3.3, 5, 5.0])
def test_voltage_accepted_inside_range(env, voltage):
    client, _, _ = env
    assert client.post("/duts", json={**DUT, "voltage_v": voltage}).status_code == 201


@pytest.mark.parametrize("voltage", [1.7, 5.1, 0, -3.3, 12, 3.33, "3.3", True, None])
def test_voltage_rejected(env, voltage):
    client, _, _ = env
    assert client.post("/duts", json={**DUT, "voltage_v": voltage}).status_code == 422


def test_dut_rejects_missing_or_blank_name_and_unknown_fields(env):
    client, _, _ = env
    assert client.post("/duts", json={"voltage_v": 3.3}).status_code == 422
    assert client.post("/duts", json={**DUT, "name": "   "}).status_code == 422
    assert client.post("/duts", json={**DUT, "dut_id": "DUT-mine"}).status_code == 422   # Core makes IDs
    assert client.post("/duts", json={**DUT, "name": "x" * 101}).status_code == 422


def test_blank_optional_fields_become_null(env):
    client, _, _ = env
    dut = client.post("/duts", json={**DUT, "model": "  ", "notes": ""}).json()
    assert dut["model"] is None and dut["notes"] is None


def test_saved_dut_cannot_be_edited(env):
    client, _, _ = env
    dut = client.post("/duts", json=DUT).json()
    assert client.put(f"/duts/{dut['dut_id']}", json={**DUT, "voltage_v": 1.8}).status_code == 405
    assert client.get(f"/duts/{dut['dut_id']}").json()["voltage_v"] == DUT["voltage_v"]


def test_bad_ids_rejected_before_storage(env):
    client, _, _ = env
    assert client.get("/duts/a.b").status_code == 422
    assert client.post("/sessions/x%3Fy/start").status_code == 422


# --- Session setup: Confirm sends JSON 2 to every configured node -----------------------

def test_session_needs_an_existing_dut(env):
    client, fake, _ = env
    response = client.post("/sessions", json={"name": "run", "analyst": "Analyst A", "dut_id": "DUT-missing"})
    assert response.status_code == 404
    assert fake.requests == []


def test_confirm_sends_session_and_dut_to_every_node(env):
    client, fake, _ = env
    result = confirm_setup(client)
    session = result["session"]
    assert session["session_id"].startswith("S-") and session["status"] == "configured"
    assert result["nodes"] == [{"node_id": "pi-a", "ok": True, "error": None},
                               {"node_id": "pi-b", "ok": True, "error": None}]

    assert fake.calls("/session") == ["pi-a", "pi-b"] and fake.calls("/start") == []
    bodies = [body for _, method, path, body in fake.requests if path == "/session"]
    assert all(method == "POST" for _, method, path, _ in fake.requests)
    # The common session config: the same object for every Node (D-33).
    assert bodies[0] == bodies[1]
    assert bodies[0] == {
        "session_id": session["session_id"],
        "config": {
            "name": "Lock run 1", "analyst": "Analyst A", "dut_id": session["dut_id"],
            "dut": {"dut_id": session["dut_id"], "name": "Smart lock", "model": "ESP32-WROOM",
                    "voltage_v": 3.3, "notes": "UART near U3"},
        },
    }


def test_node_states_online_ready_recording_online(env):
    client, _, _ = env
    assert node_states(client) == {"pi-a": "online", "pi-b": "online"}
    session = setup_session(client)
    assert node_states(client) == {"pi-a": "ready", "pi-b": "ready"}
    client.post(f"/sessions/{session['session_id']}/start")
    assert node_states(client) == {"pi-a": "recording", "pi-b": "recording"}
    client.post(f"/sessions/{session['session_id']}/stop")
    assert node_states(client) == {"pi-a": "online", "pi-b": "online"}


def test_current_session(env):
    client, _, _ = env
    assert client.get("/sessions/current").json()["session"] is None
    session = setup_session(client)
    current = client.get("/sessions/current").json()
    assert current["session"]["session_id"] == session["session_id"]
    ready = [n for n in current["nodes"] if n["node_id"] == "pi-a"][0]
    assert ready == {"node_id": "pi-a", "state": "ready", "session_id": session["session_id"], "error": None,
                     "capabilities": None, "capabilities_rev": None}


def test_node_refusing_at_confirm_shows_error_but_setup_is_saved(env):
    client, fake, _ = env
    fake.refuse[("pi-b", "/session")] = (422, {"detail": "voltage outside 1.8-5 V"})
    result = confirm_setup(client)
    assert result["session"]["status"] == "configured"
    assert {"node_id": "pi-b", "ok": False, "error": "refused: HTTP 422 voltage outside 1.8-5 V"} in result["nodes"]
    current = client.get("/sessions/current").json()["nodes"]
    pi_b = [n for n in current if n["node_id"] == "pi-b"][0]
    assert pi_b["state"] == "error" and "voltage" in pi_b["error"]
    assert node_states(client)["pi-a"] == "ready"


def test_confirm_with_no_configured_nodes():
    client, fake, _ = build(nodes="")
    result = confirm_setup(client)
    assert result["nodes"] == [] and fake.requests == []
    assert client.get("/sessions/current").json()["nodes"] == []


def test_new_setup_replaces_one_that_never_started(env):
    client, fake, _ = env
    first = setup_session(client)
    second = setup_session(client)
    assert client.get(f"/sessions/{first['session_id']}").json()["status"] == "cancelled"
    assert client.get("/sessions/current").json()["session"]["session_id"] == second["session_id"]
    assert client.post(f"/sessions/{first['session_id']}/start").status_code == 409
    # The nodes now hold the newer session.
    last = [body for _, _, p, body in fake.requests if p == "/session"][-1]
    assert last["session_id"] == second["session_id"]


def test_dut_with_bad_voltage_is_not_sent(env):
    client, fake, duts = env
    dut = client.post("/duts", json=DUT).json()
    old = duts.items[dut["dut_id"]]
    duts.items[old.dut_id] = old.model_copy(update={"voltage_v": 12.0})   # saved before the rule
    response = client.post("/sessions", json={"name": "run", "analyst": "Analyst A", "dut_id": dut["dut_id"]})
    assert response.status_code == 409 and "voltage" in response.json()["detail"]
    assert fake.requests == []


# --- Start ---------------------------------------------------------------------------

def test_start_only_starts_when_nodes_are_ready(env):
    client, fake, _ = env
    session = setup_session(client)
    fake.requests.clear()
    response = client.post(f"/sessions/{session['session_id']}/start")
    assert response.status_code == 200, response.text
    running = response.json()
    assert running["status"] == "running"
    assert [n["node_id"] for n in running["nodes"]] == ["pi-a", "pi-b"]
    assert fake.calls("/session") == []                 # already ready: not sent again
    assert fake.calls("/start") == ["pi-a", "pi-b"]


def test_start_retries_a_node_that_failed_at_confirm(env):
    client, fake, _ = env
    fake.refuse[("pi-b", "/session")] = (503, {"detail": "busy"})
    session = setup_session(client)
    del fake.refuse[("pi-b", "/session")]
    fake.requests.clear()
    response = client.post(f"/sessions/{session['session_id']}/start")
    assert response.status_code == 200
    assert fake.calls("/session") == ["pi-b"]           # only the one that was not ready
    assert fake.calls("/start") == ["pi-a", "pi-b"]


def test_a_node_refusing_the_session_does_not_hold_the_others_back(env):
    client, fake, _ = env
    fake.refuse[("pi-b", "/session")] = (422, {"detail": "voltage outside 1.8-5 V"})
    session = setup_session(client)
    response = client.post(f"/sessions/{session['session_id']}/start")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "running"
    # pi-b is not ready: not started
    assert fake.calls("/start") == ["pi-a"]
    nodes = {n["node_id"]: n for n in client.get("/sessions/current").json()["nodes"]}
    assert nodes["pi-a"]["state"] == "recording"
    assert nodes["pi-b"]["state"] == "error" and "voltage" in nodes["pi-b"]["error"]


def test_start_sends_to_a_node_configured_after_confirm(env):
    client, fake, _ = env
    session = setup_session(client)
    directory = client.app.state.session_service._nodes._directory
    from app.models.node import NodeTarget
    directory._nodes.append(NodeTarget("pi-c", "http://pi-c:9000"))
    fake.requests.clear()
    client.post(f"/sessions/{session['session_id']}/start")
    assert fake.calls("/session") == ["pi-c"]
    assert fake.calls("/start") == ["pi-a", "pi-b", "pi-c"]


def test_start_twice_is_harmless(env):
    client, fake, _ = env
    session = setup_session(client)
    client.post(f"/sessions/{session['session_id']}/start")
    again = client.post(f"/sessions/{session['session_id']}/start")
    assert again.status_code == 200 and again.json()["status"] == "running"
    assert fake.calls("/start") == ["pi-a", "pi-b"]


def _store_capabilities(client: TestClient, node_id: str, capabilities: list[dict]) -> None:
    nodes = client.app.state.session_service._nodes
    nodes._capabilities[node_id] = (capabilities, "r1")


def _onboard(available: bool, reason: str | None = None) -> dict:
    return {"id": "onboard", "kind": "logic_analyzer", "name": "Onboard", "available": available,
            "capture_supported": True, "detail": {"reason": reason} if reason else {}}


def test_start_refused_when_onboard_unavailable():
    client, fake, _ = build(nodes="pi5la-01=http://pi5la-01:9000,pi5la-02=http://pi5la-02:9000")
    session = setup_session(client)
    _store_capabilities(client, "pi5la-01", [_onboard(True)])
    _store_capabilities(client, "pi5la-02", [_onboard(False, "/dev/pio0 missing")])
    fake.requests.clear()
    response = client.post(f"/sessions/{session['session_id']}/start")
    assert response.status_code == 409
    assert response.json()["detail"] == "Node pi5la-02 cannot capture: /dev/pio0 missing"
    assert fake.requests == []                          # nothing sent to any node
    assert client.get(f"/sessions/{session['session_id']}").json()["status"] == "configured"


def test_start_refused_when_onboard_is_missing_or_has_no_reason():
    client, fake, _ = build(nodes="pi5la-01=http://pi5la-01:9000,pi5la-02=http://pi5la-02:9000")
    session = setup_session(client)
    _store_capabilities(client, "pi5la-01", [])
    _store_capabilities(client, "pi5la-02", [_onboard(False)])
    response = client.post(f"/sessions/{session['session_id']}/start")
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Node pi5la-01 cannot capture: no logic analyzer; "
        "Node pi5la-02 cannot capture: logic analyzer unavailable"
    )


def test_start_allowed_when_capabilities_unknown(env):
    client, fake, _ = env
    session = setup_session(client)
    response = client.post(f"/sessions/{session['session_id']}/start")
    assert response.status_code == 200, response.text
    assert fake.calls("/start") == ["pi-a", "pi-b"]


def test_list_with_null_rev_is_not_stored_and_does_not_block_start(env):
    client, fake, _ = env
    session = setup_session(client)
    nodes = client.app.state.session_service._nodes
    nodes.record_status("pi-a", {"state": "Online", "capabilities": [], "capabilities_rev": None})
    assert nodes.capabilities("pi-a") is None
    response = client.post(f"/sessions/{session['session_id']}/start")
    assert response.status_code == 200, response.text


def test_start_refused_without_configured_nodes():
    client, fake, _ = build(nodes="")
    session = setup_session(client)
    response = client.post(f"/sessions/{session['session_id']}/start")
    assert response.status_code == 409 and "No node is connected yet" in response.json()["detail"]
    assert fake.requests == []


def test_unreachable_node_is_reported_and_the_session_starts(env):
    client, fake, _ = env
    fake.unreachable.add("pi-a")
    session = setup_session(client)
    response = client.post(f"/sessions/{session['session_id']}/start")
    assert response.status_code == 200 and response.json()["status"] == "running"
    nodes = {n["node_id"]: n for n in client.get("/sessions/current").json()["nodes"]}
    assert nodes["pi-a"] == {
        "node_id": "pi-a",
        "state": "error",
        "session_id": session["session_id"],
        "error": "unreachable (ConnectError)",
        "capabilities": None,
        "capabilities_rev": None,
    }
    assert nodes["pi-b"]["state"] == "recording"


def test_a_node_failing_to_start_does_not_stop_the_others(env):
    client, fake, _ = env
    fake.refuse[("pi-b", "/start")] = (500, {"error": "pi5la failed"})
    session = setup_session(client)
    response = client.post(f"/sessions/{session['session_id']}/start")
    assert response.status_code == 200 and response.json()["status"] == "running"
    # pi-a keeps recording (C-20)
    assert fake.calls("/stop") == []
    assert node_states(client) == {"pi-a": "recording", "pi-b": "error"}


def test_the_session_starts_even_when_every_node_is_unreachable(env):
    client, fake, _ = env
    session = setup_session(client)
    fake.unreachable.update({"pi-a", "pi-b"})
    response = client.post(f"/sessions/{session['session_id']}/start")
    assert response.status_code == 200 and response.json()["status"] == "running"
    assert node_states(client) == {"pi-a": "error", "pi-b": "error"}
    # the network is back
    fake.unreachable.clear()
    fake.requests.clear()
    sync(client)
    assert fake.calls("/start") == ["pi-a", "pi-b"]
    assert node_states(client) == {"pi-a": "recording", "pi-b": "recording"}


def test_sync_retries_a_node_that_failed_to_start_until_it_joins(env):
    client, fake, _ = env
    fake.refuse[("pi-b", "/start")] = (500, {"error": "pi5la failed"})
    session = setup_session(client)
    client.post(f"/sessions/{session['session_id']}/start")
    fake.requests.clear()
    # still failing: tried again
    sync(client)
    # Its state is error, so it gets the session again too (repeatable, D-33).
    assert fake.calls("/start") == ["pi-b"] and fake.calls("/session") == ["pi-b"]
    assert node_states(client)["pi-b"] == "error"
    del fake.refuse[("pi-b", "/start")]
    fake.requests.clear()
    sync(client)
    assert fake.calls("/start") == ["pi-b"]
    assert node_states(client) == {"pi-a": "recording", "pi-b": "recording"}
    fake.requests.clear()
    # everyone recording: no orders, only the Core-to-Node probe of each participant
    assert sync(client) == []
    assert all(method == "GET" and path == "/api/v1/node" for _, method, path, _ in fake.requests)
    assert sorted(node for node, *_ in fake.requests) == ["pi-a", "pi-b"]


def test_a_node_unreachable_at_start_gets_the_session_and_start_when_it_is_back(env):
    client, fake, _ = env
    fake.unreachable.add("pi-b")
    # pi-b never got the session
    session = setup_session(client)
    client.post(f"/sessions/{session['session_id']}/start")
    fake.unreachable.clear()
    fake.requests.clear()
    sync(client)
    assert fake.calls("/session") == ["pi-b"] and fake.calls("/start") == ["pi-b"]
    # It is in the session's node list now, so Stop reaches it.
    fake.requests.clear()
    client.post(f"/sessions/{session['session_id']}/stop")
    assert fake.calls("/stop") == ["pi-a", "pi-b"]


def test_a_node_that_joins_after_stop_is_stopped_again(env):
    client, fake, _ = env
    fake.unreachable.add("pi-b")
    sid = setup_session(client)["session_id"]
    client.post(f"/sessions/{sid}/start")
    fake.unreachable.clear()
    service = client.app.state.session_service
    record = asyncio.run(service._repository.get(sid))
    dut = asyncio.run(service._duts.get(record.dut_id))
    pi_b = [
        t for t in asyncio.run(service._nodes.configured_nodes()) if t.node_id == "pi-b"
    ]
    # Stop pressed while pi-b was being retried
    client.post(f"/sessions/{sid}/stop")
    fake.requests.clear()
    asyncio.run(service._join_recording(record, dut, pi_b))
    assert fake.calls("/start") == ["pi-b"] and fake.calls("/stop") == ["pi-b"]


def test_sync_stops_a_node_still_recording_a_stopped_session(env):
    client, fake, _ = env
    session = setup_session(client)
    sid = session["session_id"]
    client.post(f"/sessions/{sid}/start")
    fake.unreachable.add("pi-b")
    client.post(f"/sessions/{sid}/stop")
    # did not confirm Stop
    assert node_states(client)["pi-b"] == "error"
    fake.unreachable.clear()
    # pi-b is back and reports that it is still recording the old session.
    client.app.state.session_service._nodes.record_status(
        "pi-b", {"state": "Running", "session_id": sid, "capture": {"state": "running"}}
    )
    fake.requests.clear()
    sync(client)
    assert fake.calls("/stop") == ["pi-b"]
    assert node_states(client)["pi-b"] == "online"


def test_dut_saved_with_bad_voltage_is_caught_at_start(env):
    client, fake, duts = env
    session = setup_session(client)
    old = duts.items[session["dut_id"]]
    duts.items[old.dut_id] = old.model_copy(update={"voltage_v": 12.0})   # saved before the rule
    response = client.post(f"/sessions/{session['session_id']}/start")
    assert response.status_code == 409 and "voltage" in response.json()["detail"]
    assert fake.calls("/start") == []


def test_no_new_setup_while_recording(env):
    client, _, _ = env
    session = setup_session(client)
    client.post(f"/sessions/{session['session_id']}/start")
    response = client.post("/sessions", json={"name": "run 2", "analyst": "Analyst A", "dut_id": session["dut_id"]})
    assert response.status_code == 409


# --- Stop ------------------------------------------------------------------------

def test_stop_stops_the_sessions_nodes(env):
    client, fake, _ = env
    session = setup_session(client)
    client.post(f"/sessions/{session['session_id']}/start")
    result = client.post(f"/sessions/{session['session_id']}/stop").json()
    assert result["session"]["status"] == "stopped" and result["session"]["ended_at"]
    assert all(node["ok"] for node in result["nodes"])
    assert fake.calls("/stop") == ["pi-a", "pi-b"]
    assert client.get("/sessions/current").json()["session"] is None


def test_stop_reports_a_node_that_did_not_stop(env):
    client, fake, _ = env
    session = setup_session(client)
    client.post(f"/sessions/{session['session_id']}/start")
    fake.unreachable.add("pi-b")
    result = client.post(f"/sessions/{session['session_id']}/stop").json()
    assert result["session"]["status"] == "stopped"
    assert [n["node_id"] for n in result["nodes"] if not n["ok"]] == ["pi-b"]
    assert node_states(client) == {"pi-a": "online", "pi-b": "error"}


def test_stop_when_not_recording(env):
    client, _, _ = env
    session = setup_session(client)
    session_id = session["session_id"]
    # Stop capture needs a running capture.
    assert client.post(f"/sessions/{session_id}/capture/stop").status_code == 409
    # Stop closes the session, also before Capture started.
    response = client.post(f"/sessions/{session_id}/stop")
    assert response.status_code == 200 and response.json()["session"]["status"] == "stopped"
    # Closing it again changes nothing and sends no Node orders.
    again = client.post(f"/sessions/{session_id}/stop")
    assert again.status_code == 200 and again.json()["nodes"] == []
    assert again.json()["session"]["status"] == "stopped"
    assert client.post("/sessions/S-nope/stop").status_code == 404


# --- What is stored in wiresploit-session ---------------------------------------------

def stored(client: TestClient, session_id: str) -> dict:
    """The session document exactly as it is written to Elasticsearch."""
    record = client.app.state.session_service._repository.items[session_id]
    return record.model_dump(mode="json")


def test_stored_session_has_exactly_the_index_fields(env):
    from app.models.session import SESSION_MAPPINGS

    client, _, _ = env
    session = setup_session(client)
    doc = stored(client, session["session_id"])
    assert SESSION_MAPPINGS["dynamic"] == "strict"
    assert set(doc) == set(SESSION_MAPPINGS["properties"])        # no dut copy, no nodes
    assert doc["analyst"] == "Analyst A" and doc["performance"] == {}
    assert doc["started_at"] is None and doc["ended_at"] is None and doc["event_count"] is None
    assert session["dut"]["name"] == "Smart lock"                  # the API still shows the DUT


def count_later(client: TestClient) -> list[str]:
    """The sync's count step, run once as if count_after_s had passed."""
    service = client.app.state.session_service
    service._count_after = timedelta(0)
    return asyncio.run(service.count_stopped_sessions())


def test_started_at_on_start_ended_at_on_stop(env):
    from app.models.session import SESSION_MAPPINGS

    client, _, _ = env
    session_id = setup_session(client)["session_id"]
    client.post(f"/sessions/{session_id}/start")
    doc = stored(client, session_id)
    assert doc["status"] == "running" and doc["started_at"] and doc["ended_at"] is None

    result = client.post(f"/sessions/{session_id}/stop").json()["session"]
    doc = stored(client, session_id)
    assert doc["status"] == "stopped" and doc["ended_at"] >= doc["started_at"]
    assert doc["event_count"] is None and result["event_count"] is None   # counted later
    assert set(doc) == set(SESSION_MAPPINGS["properties"])        # still only schema fields


def test_events_are_counted_only_after_the_grace_period(env):
    client, _, _ = env
    session_id = setup_session(client)["session_id"]
    client.post(f"/sessions/{session_id}/start")
    service = client.app.state.session_service
    service._events.counts[session_id] = 1200
    client.post(f"/sessions/{session_id}/stop")

    assert asyncio.run(service.count_stopped_sessions()) == []    # too soon: events in flight
    assert stored(client, session_id)["event_count"] is None

    service._events.counts[session_id] = 1234                     # the last ones arrived
    assert count_later(client) == [session_id]
    assert stored(client, session_id)["event_count"] == 1234
    service._events.counts[session_id] = 9999
    # the first count is done once; recount_sessions() corrects it later (C-21)
    assert count_later(client) == []
    assert stored(client, session_id)["event_count"] == 1234


def completed_session(client: TestClient, event_count: int) -> str:
    """A session recorded, stopped and counted with event_count events."""
    session_id = setup_session(client)["session_id"]
    client.post(f"/sessions/{session_id}/start")
    client.post(f"/sessions/{session_id}/stop")
    client.app.state.session_service._events.counts[session_id] = event_count
    assert count_later(client) == [session_id]
    return session_id


def test_a_late_event_corrects_the_stored_event_count(env):
    client, _, _ = env
    service = client.app.state.session_service
    session_id = completed_session(client, 96)
    # 10 events reach Elasticsearch after the first count
    service._events.counts[session_id] = 106

    assert asyncio.run(service.recount_sessions()) == [session_id]
    assert stored(client, session_id)["event_count"] == 106
    assert client.get("/sessions").json()[0]["event_count"] == 106
    # every other field is kept
    assert stored(client, session_id)["status"] == "stopped"


def test_a_correct_event_count_is_not_written_again(env, monkeypatch):
    client, _, _ = env
    service = client.app.state.session_service
    completed_session(client, 24)
    saves = []
    original_save = service._repository.save

    async def counting_save(record):
        saves.append(record.session_id)
        await original_save(record)

    monkeypatch.setattr(service._repository, "save", counting_save)
    assert asyncio.run(service.recount_sessions()) == []
    assert saves == []


def test_the_recount_can_be_limited_to_some_sessions(env):
    client, _, _ = env
    service = client.app.state.session_service
    first = completed_session(client, 1)
    second = completed_session(client, 2)
    service._events.counts[first] = 11
    service._events.counts[second] = 22

    assert asyncio.run(service.recount_sessions({second})) == [second]
    assert stored(client, first)["event_count"] == 1
    assert stored(client, second)["event_count"] == 22


def test_a_session_not_counted_yet_is_left_to_the_first_count(env):
    client, _, _ = env
    service = client.app.state.session_service
    session_id = setup_session(client)["session_id"]
    client.post(f"/sessions/{session_id}/start")
    client.post(f"/sessions/{session_id}/stop")
    service._events.counts[session_id] = 5

    assert asyncio.run(service.recount_sessions({session_id})) == []
    assert stored(client, session_id)["event_count"] is None


def test_a_session_being_deleted_is_not_recounted(env):
    client, _, _ = env
    service = client.app.state.session_service
    session_id = completed_session(client, 30)
    service._events.counts[session_id] = 12
    service._deleting.add(session_id)

    assert asyncio.run(service.recount_sessions()) == []
    assert stored(client, session_id)["event_count"] == 30


def test_a_deleted_session_is_not_brought_back_by_the_recount(env, monkeypatch):
    client, _, _ = env
    service = client.app.state.session_service
    session_id = completed_session(client, 30)
    service._events.counts[session_id] = 31
    repository = service._repository
    original_count = service._events.count_for_session

    async def deleted_meanwhile(session_id_: str) -> int:
        # Delete finishes between the aggregation and the save
        repository.items.pop(session_id_, None)
        return await original_count(session_id_)

    monkeypatch.setattr(service._events, "count_for_session", deleted_meanwhile)
    assert asyncio.run(service.recount_sessions()) == []
    assert session_id not in repository.items


def test_late_events_at_ingest_recount_their_session_after_the_delay(env):
    client, _, _ = env
    service = client.app.state.session_service
    service._late_recount_delay_s = 0
    session_id = completed_session(client, 96)
    service._events.counts[session_id] = 106

    async def late_events_arrive():
        service.schedule_recount({session_id})
        # a second batch close behind shares the same recount
        service.schedule_recount({session_id, "S-not-completed"})
        await service._recount_task

    asyncio.run(late_events_arrive())
    assert stored(client, session_id)["event_count"] == 106
    assert service._recount_pending == set()


def test_the_sync_recounts_every_session_once_per_interval(env):
    client, _, _ = env
    service = client.app.state.session_service
    session_id = completed_session(client, 1)
    service._events.counts[session_id] = 2

    # the first sync turn recounts at once (a Core that just started)
    assert asyncio.run(service._recount_if_due()) == [session_id]
    service._events.counts[session_id] = 3
    # then only once recount_interval_s has passed
    assert asyncio.run(service._recount_if_due()) == []
    service._last_recount_s = float("-inf")
    assert asyncio.run(service._recount_if_due()) == [session_id]
    assert stored(client, session_id)["event_count"] == 3


def test_count_by_session_counts_every_session_in_one_aggregation():
    from app.session.repository import ElasticsearchEventRepository

    seen = []

    def es(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, json.loads(request.content)))
        buckets = [{"key": "S-1", "doc_count": 106}, {"key": "S-2", "doc_count": 24}]
        return httpx.Response(
            200, json={"aggregations": {"sessions": {"buckets": buckets}}}
        )

    repo = ElasticsearchEventRepository(
        ElasticsearchStore("http://es:9200", transport=httpx.MockTransport(es))
    )
    counts = asyncio.run(repo.count_by_session(["S-1", "S-2", "S-3"]))
    assert counts == {"S-1": 106, "S-2": 24, "S-3": 0}
    path, body = seen[0]
    assert path == "/wiresploit-event/_search" and body["size"] == 0
    assert body["query"] == {"terms": {"session_id": ["S-1", "S-2", "S-3"]}}
    # one bucket per session asked for, so none is left out
    assert body["aggs"]["sessions"]["terms"] == {"field": "session_id", "size": 3}
    assert asyncio.run(repo.count_by_session([])) == {} and len(seen) == 1


def test_nodes_are_kept_in_memory_while_recording_not_stored(env):
    client, _, _ = env
    session_id = setup_session(client)["session_id"]
    running = client.post(f"/sessions/{session_id}/start").json()
    assert [n["node_id"] for n in running["nodes"]] == ["pi-a", "pi-b"]
    assert "nodes" not in stored(client, session_id)


def test_stop_after_a_core_restart_stops_every_configured_node(env):
    client, fake, _ = env
    session_id = setup_session(client)["session_id"]
    client.post(f"/sessions/{session_id}/start")
    client.app.state.session_service._recording_nodes.clear()     # memory lost on restart
    fake.requests.clear()
    assert client.post(f"/sessions/{session_id}/stop").status_code == 200
    assert fake.calls("/stop") == ["pi-a", "pi-b"]


def test_count_is_retried_while_elasticsearch_cannot_count(env):
    from app.errors import StorageUnavailable

    client, _, _ = env
    session_id = setup_session(client)["session_id"]
    client.post(f"/sessions/{session_id}/start")
    assert client.post(f"/sessions/{session_id}/stop").status_code == 200
    service = client.app.state.session_service
    events = service._events

    class Down:
        async def count_for_session(self, session_id):
            raise StorageUnavailable("Elasticsearch is unreachable")

    service._events = Down()
    with pytest.raises(StorageUnavailable):
        count_later(client)
    assert stored(client, session_id)["event_count"] is None     # still to be counted

    events.counts[session_id] = 7
    service._events = events                                      # Elasticsearch is back
    assert count_later(client) == [session_id]
    assert stored(client, session_id)["event_count"] == 7


def test_uncounted_sessions_query():
    from app.session.repository import ElasticsearchSessionRepository

    seen = []

    def es(request):
        if request.url.path.endswith("/_search"):
            seen.append(json.loads(request.content))
            return httpx.Response(200, json={"hits": {"hits": []}})
        return httpx.Response(200, json={})

    repo = ElasticsearchSessionRepository(ElasticsearchStore("http://es:9200", transport=httpx.MockTransport(es)))
    assert asyncio.run(repo.find_uncounted()) == []
    query = seen[0]["query"]["bool"]
    assert query["filter"] == [{"term": {"status": "stopped"}}]
    assert query["must_not"] == [{"exists": {"field": "event_count"}}]


def test_event_count_query_on_wiresploit_event():
    from app.database import ElasticsearchStore
    from app.session.repository import ElasticsearchEventRepository

    seen = []

    def es(request):
        seen.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"count": 42})

    repo = ElasticsearchEventRepository(ElasticsearchStore("http://es:9200", transport=httpx.MockTransport(es)))
    assert asyncio.run(repo.count_for_session("S-1")) == 42
    method, path, body = seen[0]
    assert (method, path) == ("POST", "/wiresploit-event/_count")
    terms = [clause["term"] for clause in body["query"]["bool"]["should"]]
    assert {"session_id": "S-1"} in terms and {"session_id.keyword": "S-1"} in terms

    missing = ElasticsearchEventRepository(ElasticsearchStore(
        "http://es:9200", transport=httpx.MockTransport(lambda r: httpx.Response(404, json={}))))
    assert asyncio.run(missing.count_for_session("S-1")) == 0     # no events stored yet


# --- Sync: the saved session reaches nodes that connect later --------------------

def sync(client: TestClient) -> list:
    return asyncio.run(client.app.state.session_service.sync())


def test_setup_needs_no_nodes_and_reaches_a_node_that_connects_later():
    client, fake, _ = build(nodes="")
    session = setup_session(client)                 # configured before any node exists
    assert fake.requests == []
    from app.models.node import NodeTarget
    client.app.state.session_service._nodes._directory._nodes.append(NodeTarget("pi-a", "http://pi-a:9000"))
    assert node_states(client) == {"pi-a": "online"}
    sync(client)
    assert fake.calls("/session") == ["pi-a"]
    assert node_states(client) == {"pi-a": "ready"}
    sent = [body for _, _, p, body in fake.requests if p == "/session"][0]
    assert sent["session_id"] == session["session_id"]


def test_sync_reaches_a_node_that_was_unreachable_at_confirm(env):
    client, fake, _ = env
    fake.unreachable.add("pi-b")
    setup_session(client)
    assert node_states(client) == {"pi-a": "ready", "pi-b": "error"}
    fake.unreachable.clear()                        # pi-b comes back on the network
    fake.requests.clear()
    sync(client)
    assert fake.calls("/session") == ["pi-b"]       # pi-a already has it
    assert node_states(client) == {"pi-a": "ready", "pi-b": "ready"}


def test_sync_does_nothing_when_all_ready_or_nothing_set_up(env):
    client, fake, _ = env
    assert sync(client) == []                       # no session yet
    setup_session(client)
    fake.requests.clear()
    assert sync(client) == [] and fake.requests == []


def test_a_node_that_connects_during_a_recording_joins_it(env):
    client, fake, _ = env
    session = setup_session(client)
    client.post(f"/sessions/{session['session_id']}/start")
    from app.models.node import NodeTarget
    client.app.state.session_service._nodes._directory._nodes.append(NodeTarget("pi-c", "http://pi-c:9000"))
    fake.requests.clear()
    sync(client)
    # the others are left alone
    assert fake.calls("/session") == ["pi-c"] and fake.calls("/start") == ["pi-c"]


def test_sync_loop_survives_errors():
    class Broken:
        async def find_open(self):
            raise RuntimeError("storage down")

    client, _, _ = build()
    service = client.app.state.session_service
    service._repository = Broken()

    async def scenario():
        task = asyncio.create_task(service.run_sync(0.001))
        await asyncio.sleep(0.02)
        assert not task.done()                      # still running after several failures
        task.cancel()

    asyncio.run(scenario())


def test_sync_loop_logs_a_repeated_problem_once_and_says_when_it_recovers(caplog):
    import logging

    from app.errors import StorageUnavailable

    client, _, _ = build()
    service = client.app.state.session_service
    working = service._repository
    calls = {"n": 0}

    class FlakyStorage:
        async def find_open(self):
            calls["n"] += 1
            if calls["n"] <= 5:
                raise StorageUnavailable("Elasticsearch refused the login")
            return await working.find_open()

        async def find_uncounted(self):
            return await working.find_uncounted()

        async def find_stored(self):
            return await working.find_stored()

    service._repository = FlakyStorage()

    async def scenario():
        task = asyncio.create_task(service.run_sync(0.001))
        while calls["n"] < 8:
            await asyncio.sleep(0.001)
        task.cancel()

    with caplog.at_level(logging.WARNING, logger="app.session.service"):
        asyncio.run(scenario())
    lines = [r.getMessage() for r in caplog.records]
    assert sum("sync paused" in line for line in lines) == 1     # 5 failures, one line
    assert sum("working again" in line for line in lines) == 1
    assert all(r.exc_info is None for r in caplog.records)       # no traceback spam


def test_elasticsearch_login_refused_says_which_settings_to_set():
    import httpx

    from app.database import ElasticsearchStore
    from app.errors import StorageUnavailable

    def refuse(request):
        return httpx.Response(401, json={"error": {"type": "security_exception"}})

    store = ElasticsearchStore("http://es:9200", transport=httpx.MockTransport(refuse))
    with pytest.raises(StorageUnavailable, match="ES_API_KEY"):
        asyncio.run(store.ensure_index("wiresploit-session", {}))

# --- Node list stand-in ---------------------------------------------------------------

def test_env_node_list_parsing():
    directory = EnvNodeDirectory.from_string(" pi-a = http://10.0.0.11:9000/ , ,pi-b=http://h:1")
    assert [(n.node_id, n.address) for n in directory._nodes] == [
        ("pi-a", "http://10.0.0.11:9000"), ("pi-b", "http://h:1")]
    assert EnvNodeDirectory.from_string("")._nodes == []
    assert EnvNodeDirectory.from_string("a=http://[::1]:9000,b=https://pi-b.local")._nodes[0].address == "http://[::1]:9000"
    for bad in ["pi-a", "pi-a=10.0.0.1:9000", "pi a=http://h:1", "a=http://h:1,a=http://h:2",
                "pi-a=http://...:9000s", "pi-a=http://...:9000", "pi-a=http://h:9000s",
                "pi-a=http://h:99999", "pi-a=http://h:0", "pi-a=ftp://h:21"]:
        with pytest.raises(ValueError):
            EnvNodeDirectory.from_string(bad)


# --- Elasticsearch store ------------------------------------------------------------

def test_storage_down_gives_503_not_a_crash():
    def down(request):
        raise httpx.ConnectError("refused", request=request)

    store = ElasticsearchStore("http://es:9200", transport=httpx.MockTransport(down))
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(session_router)
    app.state.dut_service = DutService(ElasticsearchDutRepository(store))
    response = TestClient(app).post("/duts", json=DUT)
    assert response.status_code == 503 and "unreachable" in response.json()["detail"]


def test_store_requests():
    seen = []

    def es(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.url.query.decode()))
        if request.url.path == "/wiresploit-dut":
            return httpx.Response(400, json={"error": {"type": "resource_already_exists_exception"}})
        if "/_create/" in request.url.path:
            return httpx.Response(409, json={})
        if request.method == "GET":
            return httpx.Response(404, json={"found": False})
        return httpx.Response(200, json={"hits": {"hits": []}})

    from app.ids import utc_now

    async def scenario():
        repo = ElasticsearchDutRepository(ElasticsearchStore("http://es:9200", transport=httpx.MockTransport(es)))
        now = utc_now()
        dut = Dut(dut_id="DUT-1", name="x", voltage_v=3.3, created_at=now, updated_at=now)
        assert await repo.create(dut) is False          # 409 = id taken, nothing written
        assert await repo.get("DUT-1") is None          # 404 = not found
        assert await repo.list_all() == []

    asyncio.run(scenario())
    assert seen[0][:2] == ("PUT", "/wiresploit-dut")            # index made once...
    assert sum(1 for s in seen if s[1] == "/wiresploit-dut") == 1  # ...not on every call
    assert ("PUT", "/wiresploit-dut/_create/DUT-1", "refresh=wait_for") in seen


def test_elasticsearch_api_key_is_sent_and_wins_over_user_password():
    from app.database import ElasticsearchStore

    seen = []

    def es(request):
        seen.append(request.headers.get("authorization"))
        return httpx.Response(200, json={"count": 0})

    store = ElasticsearchStore("http://es:9200", "elastic", "pw", api_key="ZW5jb2RlZA==",
                               transport=httpx.MockTransport(es))
    asyncio.run(store.count("wiresploit-event", {"match_all": {}}))
    assert seen == ["ApiKey ZW5jb2RlZA=="]


def test_settings_read_the_api_key_under_either_name(monkeypatch):
    from app.config import load_settings

    monkeypatch.delenv("ES_API_KEY", raising=False)
    monkeypatch.setenv("ES_API", " abc ")
    assert load_settings().es_api_key == "abc"
    monkeypatch.setenv("ES_API_KEY", "xyz")
    assert load_settings().es_api_key == "xyz"


def test_a_bad_node_address_fails_that_node_not_the_request():
    from app.models.node import NodeTarget
    from app.node.client import NodeClient
    from app.node.directory import EnvNodeDirectory
    from app.node.service import NodeService

    service = NodeService(EnvNodeDirectory([]), NodeClient(transport=httpx.MockTransport(
        lambda request: httpx.Response(202, json={}))))
    results = asyncio.run(service.send_session(
        [NodeTarget("bad", "http://h:9000s"), NodeTarget("good", "http://h:9000")],
        {"session": {"session_id": "S-1"}, "dut": {"dut_id": "DUT-1", "name": "lock"}}))
    assert [(r.node_id, r.ok) for r in results] == [("bad", False), ("good", True)]
    assert "bad node address" in results[0].error


def test_bad_node_address_message_names_the_problem():
    with pytest.raises(ValueError, match="port '9000s' must be a number"):
        EnvNodeDirectory.from_string("pi-a=http://10.0.0.11:9000s")
    with pytest.raises(ValueError, match="host '...' is not"):
        EnvNodeDirectory.from_string("pi-a=http://...:9000")


# --- Session <-> live timeline -------------------------------------------------------

def with_live_timeline(client: TestClient):
    from app.live_timeline.reorder_buffer import ReorderBuffer
    from app.live_timeline.service import LiveTimelineService

    timeline = LiveTimelineService(ReorderBuffer())
    client.app.state.session_service._recording = timeline
    return timeline


def live_event(session_id: str, dut_id: str) -> bytes:
    return json.dumps({
        "timestamp": "2026-12-03T10:00:00Z", "node_id": "pi-a", "session_id": session_id,
        "dut_id": dut_id, "event_type": "onboard", "protocol": "UART",
        "duration": 1000, "length_bytes": 2, "payload_hex": "6869",
    }).encode()


def test_live_timeline_takes_events_of_the_started_session_only(env):
    client, _, _ = env
    timeline = with_live_timeline(client)
    session = setup_session(client)
    sid, dut = session["session_id"], session["dut_id"]

    assert timeline.ingest(live_event(sid, dut))["accepted"] == 0       # set up, not started
    client.post(f"/sessions/{sid}/start")
    assert timeline.recording_session_id == sid
    assert timeline.ingest(live_event(sid, dut))["accepted"] == 1       # the generated ids
    assert timeline.ingest(live_event("S-made-up", dut))["accepted"] == 0
    assert timeline.ingest(live_event(sid, "DUT-made-up"))["accepted"] == 0

    client.post(f"/sessions/{sid}/stop")
    assert timeline.recording_session_id is None
    assert timeline.ingest(live_event(sid, dut))["accepted"] == 1       # still in flight: grace


def test_a_node_failing_to_start_keeps_the_live_timeline_open(env):
    client, fake, _ = env
    timeline = with_live_timeline(client)
    sid = setup_session(client)["session_id"]
    fake.refuse[("pi-b", "/start")] = (500, {"detail": "boom"})
    assert client.post(f"/sessions/{sid}/start").status_code == 200
    # pi-a is recording
    assert timeline.recording_session_id == sid


def test_sync_tells_the_live_timeline_after_a_core_restart(env):
    client, _, _ = env
    session = setup_session(client)
    client.post(f"/sessions/{session['session_id']}/start")
    timeline = with_live_timeline(client)                # a fresh timeline, as after a restart
    assert timeline.recording_session_id is None
    sync(client)
    assert timeline.recording_session_id == session["session_id"]


# --- Stored events of a session (the live timeline reloads them) ------------------

def test_session_events_are_returned_like_the_live_stream(env):
    client, _, _ = env
    session = setup_session(client)
    session_id = session["session_id"]
    stored = {"timestamp": "2026-12-03T10:00:00.123456789Z", "node_id": "pi-a",
              "session_id": session_id, "dut_id": session["dut_id"], "event_type": "onboard",
              "protocol": "UART", "duration": 10, "length_bytes": 1, "payload_hex": "41",
              "psf": {"event_id": "e-1"}}
    client.app.state.session_service._events.events[session_id] = [stored, {"timestamp": "bad"}]
    body = client.get(f"/sessions/{session_id}/events").json()
    assert body["session_id"] == session_id and body["truncated"] is False
    assert len(body["events"]) == 1                      # the broken document is left out
    event = body["events"][0]
    assert event["timestamp_ns"] == "1796292000123456789"  # a string, exact to the nanosecond
    assert event["psf"] == {"event_id": "e-1"} and event["late"] is False


def test_events_of_an_unknown_session_are_404(env):
    client, _, _ = env
    assert client.get("/sessions/S-nope/events").status_code == 404


def test_scan_reads_every_page_in_order_and_closes_the_point_in_time():
    from app.database import ElasticsearchStore

    docs = [{"n": i} for i in range(7)]
    seen = []

    def es(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, body))
        if request.url.path.endswith("/_pit") and request.method == "POST":
            return httpx.Response(200, json={"id": "pit-1"})
        if request.url.path == "/_pit":
            return httpx.Response(200, json={"succeeded": True})
        start = body["search_after"][0] + 1 if "search_after" in body else 0
        page = docs[start:start + body["size"]]
        hits = [{"_source": d, "sort": [d["n"]]} for d in page]
        return httpx.Response(200, json={"pit_id": "pit-1", "hits": {"hits": hits}})

    async def scenario():
        store = ElasticsearchStore("http://es:9200", transport=httpx.MockTransport(es))
        everything = await store.scan("idx", {"match_all": {}}, [{"n": "asc"}], 100, page_size=3)
        first_five = await store.scan("idx", {"match_all": {}}, [{"n": "asc"}], 5, page_size=3)
        return everything, first_five

    everything, first_five = asyncio.run(scenario())
    assert everything == (docs, False)
    assert first_five == (docs[:5], True)                  # more than the limit: cut, and said so
    assert sum(1 for method, path, _ in seen if (method, path) == ("DELETE", "/_pit")) == 2


# --- Stored sessions: list, summary, events page by page, delete -----------------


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


def test_stored_sessions_lists_completed_sessions_newest_first(env):
    client, _, duts = env
    first = record_session(client)["session_id"]
    second = record_session(client)["session_id"]
    uncounted = record_session(client, counted=False)["session_id"]
    # set up, not recorded
    setup_session(client)

    listed = client.get("/sessions").json()
    # not uncounted, not set up
    assert [s["session_id"] for s in listed] == [second, first]
    assert uncounted not in [s["session_id"] for s in listed]
    assert listed[0]["dut"]["name"] == "Smart lock" and listed[0]["event_count"] == 0
    assert listed[0]["started_at"] and listed[0]["ended_at"]

    # its DUT document is gone
    duts.items.pop(listed[1]["dut_id"])
    # still listed
    assert client.get("/sessions").json()[1]["dut"] is None


def test_summary_is_worked_out_from_the_events(env):
    client, _, _ = env
    session_id = record_session(
        client,
        [
            stored_event(1, "pi-a", bus_name="uart0", error=False),
            stored_event(2, "pi-a", bus_name="uart0", error=True),
            stored_event(3, "pi-b", bus_name="spi0", error=True),
            # no bus name
            stored_event(4, "pi-b"),
        ],
    )["session_id"]
    summary = client.get(f"/sessions/{session_id}/summary").json()
    assert summary == {
        "session_id": session_id,
        "capture_nodes": [
            {
                "node_id": "pi-a",
                "buses": [{"bus_name": "uart0", "protocols": ["uart"]}],
            },
            {
                "node_id": "pi-b",
                "buses": [
                    {"bus_name": "", "protocols": ["uart"]},
                    {"bus_name": "spi0", "protocols": ["uart"]},
                ],
            },
        ],
        "bus_errors": 2,
    }
    assert client.get("/sessions/S-nope/summary").status_code == 404


def test_events_page_walks_forward_and_back(env):
    client, _, _ = env
    events = [stored_event(n) for n in range(5)]
    # a resent copy of event 2
    events.append(dict(events[2]))
    # not an event
    events.append({"timestamp": "2026-12-03T10:00:00.009Z", "node_id": "pi-a"})
    session_id = record_session(client, events)["session_id"]
    url = f"/sessions/{session_id}/events/page"

    def payloads(page):
        return [e["psf"]["event_id"] for e in page["events"]]

    first = client.get(url, params={"size": 2}).json()
    assert payloads(first) == ["e-pi-a-0", "e-pi-a-1"]
    assert first["previous"] is None and first["next"]

    second = client.get(url, params={"size": 2, "after": first["next"]}).json()
    # the copy is shown once
    assert payloads(second) == ["e-pi-a-2", "e-pi-a-3"]
    assert second["previous"] and second["next"]

    third = client.get(url, params={"size": 2, "after": second["next"]}).json()
    # the broken document is left out
    assert payloads(third) == ["e-pi-a-4"]
    assert third["next"] is None

    back = client.get(url, params={"size": 2, "before": third["previous"]}).json()
    assert payloads(back) == ["e-pi-a-2", "e-pi-a-3"]
    assert back["previous"] and back["next"]
    start = client.get(url, params={"size": 2, "before": back["previous"]}).json()
    assert payloads(start) == ["e-pi-a-0", "e-pi-a-1"] and start["previous"] is None

    # default size: one page
    whole = client.get(url).json()
    assert len(whole["events"]) == 5 and whole["next"] is None
    assert whole["events"][0]["timestamp_ns"] == "1796292000000000000"


def test_cursor_format_is_the_one_the_web_application_builds():
    """The Live tab builds a cursor from a live packet (storedWindow.js
    cursorFor, C-19); the same literal is checked there."""
    from app.session.service import decode_cursor, encode_cursor

    cursor = encode_cursor([1796292000000000000, "pi-a", "e-1"])
    assert cursor == "WzE3OTYyOTIwMDAwMDAwMDAwMDAsInBpLWEiLCJlLTEiXQ"
    assert decode_cursor(cursor) == [1796292000000000000, "pi-a", "e-1"]


def test_events_page_refuses_bad_requests(env):
    client, _, _ = env
    session_id = record_session(client, [stored_event(1)])["session_id"]
    url = f"/sessions/{session_id}/events/page"
    # "[]"
    cursor = client.get(url, params={"size": 1}).json()["previous"] or "W10"
    for params in [
        {"after": "not-a-cursor"},
        {"after": cursor},
        {"before": "x!"},
        {"after": "W10", "before": "W10"},
        {"size": 0},
        {"size": 5001},
    ]:
        assert client.get(url, params=params).status_code == 422, params
    assert client.get("/sessions/S-nope/events/page").status_code == 404


def typed_events() -> list[dict]:
    """Events 0 to 4: onboard, network, onboard, injection, network."""
    types = ["onboard", "network", "onboard", "injection", "network"]
    return [dict(stored_event(n), event_type=kind) for n, kind in enumerate(types)]


def test_events_page_filters_by_event_type(env):
    client, _, _ = env
    session_id = record_session(client, typed_events())["session_id"]
    url = f"/sessions/{session_id}/events/page"

    def numbers(page):
        return [int(e["psf"]["event_id"].rsplit("-", 1)[1]) for e in page["events"]]

    network = client.get(url, params={"event_type": "network"}).json()
    assert numbers(network) == [1, 4] and network["total"] == 2

    params = {"event_type": ["network", "injection"], "size": 2}
    first = client.get(url, params=params).json()
    assert numbers(first) == [1, 3] and first["total"] == 3 and first["next"]
    second = client.get(url, params={**params, "after": first["next"]}).json()
    assert numbers(second) == [4] and second["next"] is None
    back = client.get(url, params={**params, "before": second["previous"]}).json()
    assert numbers(back) == [1, 3]

    # no filter: every event
    assert client.get(url).json()["total"] == 5

    types = client.get(f"/sessions/{session_id}/event-types").json()
    assert types == {
        "session_id": session_id,
        "event_types": [
            {"event_type": "injection", "count": 1},
            {"event_type": "network", "count": 2},
            {"event_type": "onboard", "count": 2},
        ],
    }
    assert client.get("/sessions/S-nope/event-types").status_code == 404


def test_events_page_starts_from_the_newest_with_last(env):
    client, _, _ = env
    session_id = record_session(client, typed_events())["session_id"]
    url = f"/sessions/{session_id}/events/page"

    def numbers(page):
        return [int(e["psf"]["event_id"].rsplit("-", 1)[1]) for e in page["events"]]

    newest = client.get(url, params={"last": True, "size": 2}).json()
    # time order, the newest last
    assert numbers(newest) == [3, 4]
    assert newest["next"] is None and newest["previous"] and newest["total"] == 5
    older = client.get(url, params={"before": newest["previous"], "size": 2}).json()
    assert numbers(older) == [1, 2]

    onboard = client.get(
        url, params={"last": True, "size": 1, "event_type": "onboard"}
    ).json()
    assert numbers(onboard) == [2] and onboard["total"] == 2
    earlier = client.get(
        url, params={"before": onboard["previous"], "size": 1, "event_type": "onboard"}
    ).json()
    assert numbers(earlier) == [0] and earlier["previous"] is None


def test_events_page_leaves_out_excluded_event_types(env):
    client, _, _ = env
    session_id = record_session(client, typed_events())["session_id"]
    url = f"/sessions/{session_id}/events/page"

    page = client.get(
        url, params={"exclude_event_type": ["network", "wireless"]}
    ).json()
    assert [e["event_type"] for e in page["events"]] == [
        "onboard",
        "onboard",
        "injection",
    ]
    # a type not there changes nothing
    assert page["total"] == 3
    newest = client.get(
        url, params={"last": True, "size": 1, "exclude_event_type": "onboard"}
    ).json()
    assert [e["event_type"] for e in newest["events"]] == ["network"] and newest[
        "total"
    ] == 3
    every = client.get(
        url, params={"exclude_event_type": ["onboard", "network", "injection"]}
    ).json()
    assert every["events"] == [] and every["total"] == 0
    assert client.get(url, params={"exclude_event_type": "on board"}).status_code == 422


def test_delete_does_not_hold_the_session_lock_while_deleting(env):
    client, _, _ = env
    session_id = record_session(client, [stored_event(1)])["session_id"]
    service = client.app.state.session_service
    seen = {}
    original = service._events.delete_for_session

    async def slow_delete(sid):
        seen["lock_held"] = service._lock.locked()
        try:
            # a second Delete meanwhile
            await service.delete(sid)
        except Conflict as exc:
            seen["second"] = str(exc)
        return await original(sid)

    service._events.delete_for_session = slow_delete
    assert client.delete(f"/sessions/{session_id}").json()["deleted_events"] == 1
    assert seen == {
        "lock_held": False,
        "second": f"Session {session_id} is being deleted.",
    }
    assert session_id not in service._deleting


def test_the_recording_session_can_be_read_and_filtered(env):
    client, _, _ = env
    session = setup_session(client)
    session_id = session["session_id"]
    client.post(f"/sessions/{session_id}/start")
    service = client.app.state.session_service
    service._events.events[session_id] = [
        dict(e, session_id=session_id, dut_id=session["dut_id"]) for e in typed_events()
    ]

    page = client.get(
        f"/sessions/{session_id}/events/page",
        params={"last": True, "event_type": "injection"},
    ).json()
    assert [e["event_type"] for e in page["events"]] == ["injection"]
    assert client.get(f"/sessions/{session_id}/event-types").status_code == 200
    assert client.get(f"/sessions/{session_id}").json()["status"] == "running"


def test_event_filter_refuses_bad_requests(env):
    client, _, _ = env
    session_id = record_session(client, typed_events())["session_id"]
    url = f"/sessions/{session_id}/events/page"
    cursor = client.get(url, params={"size": 1}).json()["next"]
    for params in [
        {"last": True, "after": cursor},
        {"last": True, "before": cursor},
        {"event_type": "on board"},
        {"event_type": ""},
        {"event_type": "x" * 65},
        {"event_type": [f"t{n}" for n in range(21)]},
    ]:
        assert client.get(url, params=params).status_code == 422, params


def test_delete_removes_the_session_and_its_events_and_keeps_the_dut(env):
    client, _, _ = env
    session = record_session(client, [stored_event(1), stored_event(2)])
    session_id, dut_id = session["session_id"], session["dut_id"]
    kept = record_session(client, [stored_event(3)])["session_id"]

    response = client.delete(f"/sessions/{session_id}")
    assert response.status_code == 200
    assert response.json() == {"session_id": session_id, "deleted_events": 2}
    assert client.get(f"/sessions/{session_id}").status_code == 404
    assert [s["session_id"] for s in client.get("/sessions").json()] == [kept]
    assert session_id not in client.app.state.session_service._events.events
    # the DUT stays
    assert client.get(f"/duts/{dut_id}").status_code == 200
    assert client.delete(f"/sessions/{session_id}").status_code == 404


def test_delete_is_refused_while_recording_set_up_or_counting(env):
    client, _, _ = env
    uncounted = record_session(client, [stored_event(1)], counted=False)["session_id"]
    assert client.delete(f"/sessions/{uncounted}").status_code == 409
    configured = setup_session(client)["session_id"]
    assert client.delete(f"/sessions/{configured}").status_code == 409
    client.post(f"/sessions/{configured}/start")
    assert client.delete(f"/sessions/{configured}").status_code == 409
    assert client.get(f"/sessions/{configured}").json()["status"] == "running"
    events = client.app.state.session_service._events.events
    # nothing was deleted
    assert uncounted in events


def test_stored_sessions_query():
    from app.session.repository import ElasticsearchSessionRepository

    seen = []

    def es(request):
        if request.url.path.endswith("/_search"):
            seen.append(json.loads(request.content))
            return httpx.Response(200, json={"hits": {"hits": []}})
        return httpx.Response(200, json={})

    repo = ElasticsearchSessionRepository(
        ElasticsearchStore("http://es:9200", transport=httpx.MockTransport(es))
    )
    assert asyncio.run(repo.find_stored()) == []
    body = seen[0]
    assert body["query"]["bool"]["filter"] == [
        {"term": {"status": "stopped"}},
        {"exists": {"field": "event_count"}},
    ]
    assert body["sort"] == [{"started_at": "desc"}]


def test_event_page_and_summary_queries_on_wiresploit_event():
    from app.session.repository import ElasticsearchEventRepository

    seen = []

    def es(request):
        body = json.loads(request.content)
        seen.append((request.method, request.url.path, body))
        if "aggs" in body:
            return httpx.Response(
                200,
                json={
                    "aggregations": {
                        "nodes": {
                            "buckets": [
                                {
                                    "key": "pi-a",
                                    "buses": {
                                        "buckets": [
                                            {
                                                "key": "uart0",
                                                "protocols": {
                                                    "buckets": [{"key": "uart"}]
                                                },
                                            }
                                        ]
                                    },
                                }
                            ]
                        },
                        "bus_errors": {"doc_count": 3},
                    }
                },
            )
        return httpx.Response(
            200, json={"hits": {"hits": [{"_source": {}, "sort": [1, "pi-a", "e"]}]}}
        )

    repo = ElasticsearchEventRepository(
        ElasticsearchStore("http://es:9200", transport=httpx.MockTransport(es))
    )
    hits = asyncio.run(repo.read_page("S-1", 3, [5, "pi-a", "e-5"], is_backwards=True))
    assert hits == [{"_source": {}, "sort": [1, "pi-a", "e"]}]
    method, path, body = seen[0]
    assert (method, path) == ("POST", "/wiresploit-event/_search")
    assert body["size"] == 3 and body["search_after"] == [5, "pi-a", "e-5"]
    assert body["sort"] == [
        {"timestamp": "desc"},
        {"node_id": "desc"},
        {"psf.event_id": {"order": "desc", "missing": "_first"}},
    ]
    terms = [clause["term"] for clause in body["query"]["bool"]["should"]]
    assert {"session_id": "S-1"} in terms

    asyncio.run(repo.read_page("S-1", 3, None, is_backwards=False))
    assert "search_after" not in seen[1][2]
    assert seen[1][2]["sort"][2] == {
        "psf.event_id": {"order": "asc", "missing": "_last"}
    }

    assert asyncio.run(repo.read_summary("S-1")) == ({"pi-a": {"uart0": ["uart"]}}, 3)
    body = seen[2][2]
    assert body["size"] == 0 and body["aggs"]["bus_errors"]["filter"] == {
        "term": {"psf.error": "true"}
    }

    missing = ElasticsearchEventRepository(
        ElasticsearchStore(
            "http://es:9200",
            transport=httpx.MockTransport(lambda r: httpx.Response(404, json={})),
        )
    )
    assert asyncio.run(missing.read_page("S-1", 3, None, False)) == []
    assert asyncio.run(missing.read_summary("S-1")) == ({}, 0)


def test_event_type_filter_queries_on_wiresploit_event():
    from app.session.repository import ElasticsearchEventRepository

    seen = []

    def es(request):
        body = json.loads(request.content)
        seen.append((request.url.path, body))
        if request.url.path.endswith("/_count"):
            return httpx.Response(200, json={"count": 7})
        if "aggs" in body:
            return httpx.Response(
                200,
                json={
                    "aggregations": {
                        "types": {
                            "buckets": [
                                {"key": "network", "doc_count": 3},
                                {"key": "onboard", "doc_count": 4},
                            ]
                        }
                    }
                },
            )
        return httpx.Response(200, json={"hits": {"hits": []}})

    repo = ElasticsearchEventRepository(
        ElasticsearchStore("http://es:9200", transport=httpx.MockTransport(es))
    )
    asyncio.run(
        repo.read_page(
            "S-1", 3, None, False, EventFilter(event_types=("network", "injection"))
        )
    )
    path, body = seen[0]
    session_part, type_part = body["query"]["bool"]["filter"]
    assert {"term": {"session_id": "S-1"}} in session_part["bool"]["should"]
    assert {"terms": {"event_type": ["network", "injection"]}} in type_part["bool"][
        "should"
    ]

    assert (
        asyncio.run(repo.count_matching("S-1", EventFilter(event_types=("network",))))
        == 7
    )
    path, body = seen[1]
    assert path == "/wiresploit-event/_count"
    assert body["query"]["bool"]["filter"][1]["bool"]["should"][0] == {
        "terms": {"event_type": ["network"]}
    }

    # no filter: the session only
    asyncio.run(repo.read_page("S-1", 3, None, False))
    assert "should" in seen[2][1]["query"]["bool"]

    assert asyncio.run(repo.read_event_types("S-1")) == {"network": 3, "onboard": 4}
    path, body = seen[3]
    assert body["size"] == 0 and body["aggs"]["types"]["terms"]["field"] == "event_type"


def test_excluded_event_types_query():
    from app.session.repository import _build_matching_events_query

    query = _build_matching_events_query("S-1", EventFilter(exclude_types=("network",)))
    assert query["bool"]["must_not"] == [
        {
            "bool": {
                "should": [
                    {"terms": {"event_type": ["network"]}},
                    {"terms": {"event_type.keyword": ["network"]}},
                ],
                "minimum_should_match": 1,
            }
        }
    ]
    # the session only
    assert len(query["bool"]["filter"]) == 1
    # nothing excluded: no filter
    assert "bool" in _build_matching_events_query("S-1", EventFilter())
    assert "must_not" not in _build_matching_events_query("S-1", EventFilter())["bool"]


def test_delete_requests_events_first_then_the_session():
    from app.session.repository import (
        ElasticsearchEventRepository,
        ElasticsearchSessionRepository,
    )

    seen = []

    def es(request):
        seen.append((request.method, request.url.path, dict(request.url.params)))
        if request.url.path.endswith("/_delete_by_query"):
            return httpx.Response(
                200, json={"deleted": 12, "failures": [], "timed_out": False}
            )
        return httpx.Response(200, json={"result": "deleted"})

    store = ElasticsearchStore("http://es:9200", transport=httpx.MockTransport(es))
    assert (
        asyncio.run(ElasticsearchEventRepository(store).delete_for_session("S-1")) == 12
    )
    assert asyncio.run(ElasticsearchSessionRepository(store).delete("S-1")) is True
    assert seen[0] == (
        "POST",
        "/wiresploit-event/_delete_by_query",
        {"refresh": "true", "conflicts": "proceed"},
    )
    assert seen[-1][:2] == ("DELETE", "/wiresploit-session/_doc/S-1")


def test_a_delete_that_fails_part_way_says_so():
    from app.errors import StorageUnavailable

    def es(request):
        return httpx.Response(200, json={"deleted": 5, "failures": [{"cause": "x"}]})

    store = ElasticsearchStore("http://es:9200", transport=httpx.MockTransport(es))
    with pytest.raises(StorageUnavailable, match="not all of them"):
        asyncio.run(store.delete_by_query("wiresploit-event", {"match_all": {}}))


def test_a_node_that_drops_out_does_not_stop_the_recording(env):
    client, fake, _ = env
    sid = setup_session(client)["session_id"]
    client.post(f"/sessions/{sid}/start")
    fake.unreachable.add("pi-b")            # Core can no longer reach pi-b
    fake.requests.clear()
    sync(client)
    assert client.get("/sessions/current").json()["session"]["status"] == "running"
    assert node_states(client)["pi-b"] == "unreachable"
    assert node_states(client)["pi-a"] == "recording"
    assert fake.calls("/stop") == []

    # pi-b is back, still recording: Core stops it alone and it is Online.
    fake.unreachable.clear()
    client.app.state.session_service._nodes.record_status(
        "pi-b", {"state": "Running", "session_id": sid, "capture": {"state": "running"}}
    )
    fake.requests.clear()
    sync(client)
    assert fake.calls("/stop") == ["pi-b"] and fake.calls("/start") == []
    assert node_states(client)["pi-b"] == "online"
    assert client.get("/sessions/current").json()["session"]["status"] == "running"

