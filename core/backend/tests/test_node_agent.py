"""Core against the real Node agent (D-33, D-34), with no Pi and no network.

Two real Node agents (node/agent/) run in this process with the fake pi5la
from node/agent/tests/. Core's NodeClient reaches them through httpx's ASGI
transport, picked by host name, so every order goes through the agent's real
routes, models and state machine. Storage is in memory.
"""
import asyncio
import json
import os
import stat
import sys
import tempfile

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.errors import register_error_handlers
from app.node.client import NodeClient
from app.node.configuration_repository import InMemoryNodeConfigurationRepository
from app.node.configuration_router import router as configuration_router
from app.node.configuration_service import NodeConfigurationService
from app.node.directory import AnnouncedNodeDirectory
from app.node.service import NodeService
from app.node.pairing_store import PairingStore
from app.node.status_router import router as status_router
from app.node.unpaired import UnpairedNodes
from app.session.repository import (
    InMemoryDutRepository,
    InMemoryEventRepository,
    InMemorySessionRepository,
)
from app.session.router import router as session_router
from app.session.service import DutService, SessionService

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
NODE_ROOT = os.path.join(REPO, "node")
AGENT_DIR = os.path.join(NODE_ROOT, "agent")
FAKE_PI5LA = os.path.join(AGENT_DIR, "tests", "fake_pi5la.py")
TOKEN = "test-node-token"
DUT = {"name": "Smart lock", "model": "ESP32-WROOM", "voltage_v": 3.3, "notes": "UART near U3"}

sys.path.insert(0, AGENT_DIR)
agent_api = pytest.importorskip("agent_api")
from agent_state import NodeAgent  # noqa: E402
from capture_runner import CaptureRunner, load_args_module  # noqa: E402


class Agents(httpx.AsyncBaseTransport):
    """Routes each request to the agent named by its host."""

    def __init__(self, apps):
        self.transports = {name: httpx.ASGITransport(app=app) for name, app in apps.items()}

    async def handle_async_request(self, request):
        return await self.transports[request.url.host].handle_async_request(request)


def failing_pi5la(folder):
    """A pi5la that exits at once with an error, for one agent only."""
    path = os.path.join(folder, "failing_pi5la.py")
    with open(path, "w") as f:
        f.write("#!/usr/bin/env python3\nprint('pi5la: cannot open /dev/pio0')\nraise SystemExit(1)\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


def announce(client, agent, address):
    """Send Core the agent's status as its status reporter does."""
    body = {**agent.status(), "address": address}
    response = client.put(f"/api/v1/nodes/{agent.node_id}/status", json=body,
                          headers={"Authorization": f"Bearer {TOKEN}"})
    assert response.status_code == 200, response.text
    return response


@pytest.fixture
def env():
    tmp = tempfile.mkdtemp(prefix="core-agent-")
    args = load_args_module(NODE_ROOT)
    agents, runners, apps = {}, {}, {}
    for name in ("pi-a", "pi-b"):
        runners[name] = CaptureRunner(FAKE_PI5LA, args.capture_command,
                                      start_check_s=0.2, stop_grace_s=1)
        captures = os.path.join(tmp, name)
        os.makedirs(captures)
        agents[name] = NodeAgent(name, captures, runners[name])
        apps[name] = agent_api.create_app(agents[name], TOKEN)

    # No list of Nodes: each agent announces itself below (D-37).
    directory = AnnouncedNodeDirectory()
    client = NodeClient(transport=Agents(apps), token=TOKEN)
    nodes = NodeService(directory, client)
    configs = NodeConfigurationService(InMemoryNodeConfigurationRepository(), directory, client, nodes)
    nodes.capture_configs = configs.capture_body

    app = FastAPI()
    register_error_handlers(app)
    for router in (session_router, configuration_router, status_router):
        app.include_router(router)
    app.state.announced_nodes = directory
    app.state.pairing_store = PairingStore(os.path.join(tempfile.mkdtemp(prefix='core-paired-'), 'paired_nodes.json'))
    app.state.unpaired_nodes = UnpairedNodes()
    app.state.core_id = 'dev-core'
    app.state.node_service = nodes
    app.state.node_token = TOKEN
    app.state.node_configuration_service = configs
    app.state.dut_service = DutService(InMemoryDutRepository())
    app.state.session_service = SessionService(
        InMemorySessionRepository(), app.state.dut_service, nodes, InMemoryEventRepository()
    )
    client = TestClient(app)
    for name, agent in agents.items():
        announce(client, agent, f"http://{name}:8701")
    yield client, agents, runners, tmp
    for runner in runners.values():
        runner.stop()


def channel(number, name, protocol, kind, bus):
    return {"channel": number, "name": name, "protocol": protocol, "type": kind,
            "bus_name": bus}


# POC 1's example: a UART console and an SPI flash on ch0-ch3.
CAPTURE = {
    "rate": "50M", "gap": "100ms", "pre": "10ms", "post": "50ms",
    "channels": [
        channel(0, "console_rx", "uart", "rx", "console"),
        channel(1, "console_tx", "uart", "tx", "console"),
        channel(2, "flash_clk", "spi", "clk", "flash"),
        channel(3, "flash_mosi", "spi", "mosi", "flash"),
    ],
    "buses": [
        {"bus_name": "console", "protocol": "uart", "wires": {"rx": 0, "tx": 1},
         "options": {"baud": 115200}},
        {"bus_name": "flash", "protocol": "spi", "wires": {"clk": 2, "mosi": 3},
         "options": {"mode": 0}},
    ],
}


def node_config(name, capture=CAPTURE):
    return {"name": name, "description": "", "color": "#c4a1ff",
            "setup": {"node_name": name, "max_capture_size_bytes": 268_435_456,
                      "dma_buffer_size_bytes": 524_288, "dma_periods": 4},
            "capture": capture}


def confirm(client):
    dut = client.post("/duts", json=DUT).json()
    result = client.post("/sessions", json={"name": "Lock run 1", "analyst": "Analyst A",
                                            "dut_id": dut["dut_id"]})
    assert result.status_code in (200, 201), result.text
    return result.json()["session"]


def read(path):
    with open(path) as f:
        return json.load(f)


def states(client):
    return {n["node_id"]: n["state"] for n in client.get("/sessions/current").json()["nodes"]}


def test_whole_session_with_two_agents(env):
    client, agents, _, tmp = env
    saved = client.put("/nodes/pi-a/config", json=node_config("pi-a"))
    assert saved.status_code == 200, saved.text
    assert saved.json()["delivery"]["ok"] is True

    session = confirm(client)
    sid = session["session_id"]
    assert agents["pi-a"].state == agents["pi-b"].state == "Ready"
    common = read(os.path.join(tmp, "pi-a", sid, "session.json"))["config"]
    assert common == read(os.path.join(tmp, "pi-b", sid, "session.json"))["config"]
    assert common["name"] == "Lock run 1" and common["analyst"] == "Analyst A"
    assert common["dut"]["voltage_v"] == 3.3 and common["dut_id"] == session["dut_id"]

    started = client.post(f"/sessions/{sid}/start")
    assert started.status_code == 200, started.text
    assert agents["pi-a"].state == agents["pi-b"].state == "Running"
    assert states(client) == {"pi-a": "recording", "pi-b": "recording"}
    # Each Node got its own capture config: pi-a the saved one, pi-b the default.
    plan_a = read(os.path.join(tmp, "pi-a", sid, "capture_plan.json"))
    plan_b = read(os.path.join(tmp, "pi-b", sid, "capture_plan.json"))
    assert [b["bus_name"] for b in plan_a["buses"]] == ["console", "flash"]
    assert plan_a["width"] == 4 and plan_a["rate"] == "50M"
    assert [b["bus_name"] for b in plan_b["buses"]] == ["uart0"]

    stopped = client.post(f"/sessions/{sid}/stop")
    assert stopped.status_code == 200, stopped.text
    assert agents["pi-a"].state == agents["pi-b"].state == "Online"
    assert states(client) == {"pi-a": "online", "pi-b": "online"}
    assert read(os.path.join(tmp, "pi-a", sid, "session.json"))["closed"]


def test_status_reports_update_the_node_state(env):
    client, agents, _, _ = env
    session = confirm(client)
    agents["pi-a"].capture_start(session["session_id"], CAPTURE)
    report = agents["pi-a"].status()
    auth = {"Authorization": f"Bearer {TOKEN}"}
    response = client.put("/api/v1/nodes/pi-a/status", json=report, headers=auth)
    assert response.status_code == 200 and response.json()["state"] == "recording"
    assert states(client)["pi-a"] == "recording"

    assert client.put("/api/v1/nodes/pi-a/status", json=report).status_code == 401
    wrong = {"Authorization": "Bearer nope"}
    assert client.put("/api/v1/nodes/pi-a/status", json=report, headers=wrong).status_code == 401
    assert client.put("/api/v1/nodes/pi-b/status", json=report, headers=auth).status_code == 400


def test_nodes_appear_under_the_name_they_announce(env):
    client, agents, _, _ = env
    listed = {node["node_id"]: node["address"] for node in client.get("/nodes").json()["nodes"]}
    assert listed == {"pi-a": "http://pi-a:8701", "pi-b": "http://pi-b:8701"}

    auth = {"Authorization": f"Bearer {TOKEN}"}
    first = {"node_id": "pi-z", "state": "Online"}
    response = client.put("/api/v1/nodes/pi-z/status", json=first, headers=auth)
    assert response.status_code == 400 and "address" in response.text
    bad = {**first, "address": "ftp://pi-z"}
    assert client.put("/api/v1/nodes/pi-z/status", json=bad, headers=auth).status_code == 400
    assert client.put("/api/v1/nodes/pi-z/status", json={**first, "address": "http://pi-z:8701"},
                      headers=auth).status_code == 200
    # Later reports may leave the address out; a new address moves the Node.
    assert client.put("/api/v1/nodes/pi-z/status", json=first, headers=auth).status_code == 200
    announce(client, agents["pi-a"], "http://pi-a2:8701/")
    nodes = asyncio.run(client.app.state.node_service.configured_nodes())
    assert {n.node_id: n.address for n in nodes}["pi-a"] == "http://pi-a2:8701"


def test_bad_config_is_refused_at_save(env):
    client, *_ = env
    bad = dict(CAPTURE, rate="100M", channels=CAPTURE["channels"] + [
        channel(7, "reset", "raw", "level", "reset")],
        buses=CAPTURE["buses"] + [{"bus_name": "reset", "protocol": "raw",
                                   "wires": {"level": 7}, "options": {}}])
    response = client.put("/nodes/pi-a/config", json=node_config("pi-a", bad))
    assert response.status_code == 422
    assert "50 MSa/s limit for 8 recorded channels" in response.text

    unwired = dict(CAPTURE, buses=[CAPTURE["buses"][0]])
    response = client.put("/nodes/pi-a/config", json=node_config("pi-a", unwired))
    assert response.status_code == 422 and "bus flash, which is not in buses" in response.text


def test_a_new_setup_replaces_the_one_on_the_agents(env):
    client, agents, _, _ = env
    first = confirm(client)
    second = confirm(client)
    assert agents["pi-a"].session.session_id == second["session_id"]
    assert agents["pi-b"].session.session_id == second["session_id"]
    assert first["session_id"] != second["session_id"]


def test_a_node_that_cannot_start_does_not_stop_the_others(env):
    client, agents, runners, tmp = env
    runners["pi-b"].pi5la_bin = failing_pi5la(tmp)
    session = confirm(client)
    response = client.post(f"/sessions/{session['session_id']}/start")
    assert response.status_code == 200 and response.json()["status"] == "running"
    nodes = {n["node_id"]: n for n in client.get("/sessions/current").json()["nodes"]}
    assert "cannot open /dev/pio0" in nodes["pi-b"]["error"]
    # One Node's failure is its own (C-20): pi-a keeps recording.
    assert agents["pi-a"].state == "Running"
    assert states(client) == {"pi-a": "recording", "pi-b": "error"}


def test_an_order_without_the_token_is_refused(env):
    _, agents, _, _ = env
    from app.models.node import NodeTarget
    from app.node.client import NodeCommandRefused

    async def open_without_token():
        client = NodeClient(transport=Agents({"pi-a": agent_api.create_app(agents["pi-a"], TOKEN)}))
        try:
            await client.open_session(NodeTarget("pi-a", "http://pi-a:8701"), "S-1", {})
        finally:
            await client.close()

    with pytest.raises(NodeCommandRefused) as caught:
        asyncio.run(open_without_token())
    assert caught.value.status == 401
    assert agents["pi-a"].state == "Online"


# --- Capabilities (the Node sends the list; Core stores it and echoes the rev) ---

CAPS = [{"id": "usb-1", "kind": "usb", "name": "Adapter", "available": True,
         "capture_supported": False, "detail": "1-1"}]


def put_status(client, node_id, **extra):
    body = {"node_id": node_id, "state": "Online", **extra}
    return client.put(f"/api/v1/nodes/{node_id}/status", json=body,
                      headers={"Authorization": f"Bearer {TOKEN}"})


def node_entry(client, node_id):
    nodes = client.get("/sessions/current").json()["nodes"]
    return next(n for n in nodes if n["node_id"] == node_id)


def test_status_with_list_is_stored(env):
    client, *_ = env
    response = put_status(client, "pi-a", capabilities=CAPS, capabilities_rev="r1")
    assert response.status_code == 200
    assert response.json()["capabilities_rev"] == "r1"
    entry = node_entry(client, "pi-a")
    assert entry["capabilities"] == CAPS and entry["capabilities_rev"] == "r1"


def test_rev_only_keeps_list(env):
    client, *_ = env
    put_status(client, "pi-a", capabilities=CAPS, capabilities_rev="r1")
    response = put_status(client, "pi-a", capabilities_rev="r1")
    assert response.json()["capabilities_rev"] == "r1"
    assert node_entry(client, "pi-a")["capabilities"] == CAPS


def test_rev_only_without_list_keeps_none(env):
    client, *_ = env
    response = put_status(client, "pi-a", capabilities_rev="r1")
    assert response.json()["capabilities_rev"] is None
    entry = node_entry(client, "pi-a")
    assert entry["capabilities"] is None and entry["capabilities_rev"] is None


def test_state_change_keeps_capabilities(env):
    client, *_ = env
    put_status(client, "pi-a", capabilities=CAPS, capabilities_rev="r1")
    confirm(client)
    entry = node_entry(client, "pi-a")
    assert entry["state"] == "ready"
    assert entry["capabilities"] == CAPS and entry["capabilities_rev"] == "r1"


def test_bad_capabilities_are_ignored(env):
    client, *_ = env
    put_status(client, "pi-a", capabilities=CAPS, capabilities_rev="r1")
    response = put_status(client, "pi-a", capabilities="nope", capabilities_rev="r2")
    assert response.status_code == 200 and response.json()["capabilities_rev"] == "r1"


def test_node_list_carries_capabilities_and_rev(env):
    client, *_ = env
    put_status(client, "pi-a", capabilities=CAPS, capabilities_rev="r1")
    nodes = {n["node_id"]: n for n in client.get("/nodes").json()["nodes"]}
    assert nodes["pi-a"]["capabilities"] == CAPS
    assert nodes["pi-a"]["capabilities_rev"] == "r1"
    assert nodes["pi-b"]["capabilities"] is None
    assert nodes["pi-b"]["capabilities_rev"] is None


# --- decoder catalog (D-40) -------------------------------------------------

def sigrok_record(*decoders):
    return {"id": "sigrok", "kind": "decoders", "name": "sigrok-cli 0.7.2",
            "available": True, "capture_supported": True,
            "detail": {"source": "sigrok-cli", "decoders": list(decoders)}}


CAN = {"id": "can", "name": "CAN", "long_name": "Controller Area Network",
       "channels": [{"id": "can_rx", "name": "CAN RX", "desc": "CAN bus line",
                     "required": True}],
       "options": [{"id": "nominal_bitrate", "desc": "Nominal bitrate (bits/s)",
                    "default": 1000000, "values": None},
                   {"id": "sample_point", "desc": "Sample point (%)", "default": 70.0,
                    "values": None}]}
CAN_CAPTURE = {
    "rate": "10M",
    "channels": [{"channel": 0, "name": "can_rx", "protocol": "can", "type": "can_rx",
                  "bus_name": "car"}],
    "buses": [{"bus_name": "car", "protocol": "can", "wires": {"can_rx": 0},
               "options": {"nominal_bitrate": 500000}}],
}


def test_old_option_names_are_converted():
    from app.models.capture import CaptureConfig

    config = CaptureConfig.model_validate({
        "rate": "4M",
        "channels": [{"channel": 0, "name": "rx", "protocol": "uart", "type": "rx",
                      "bus_name": "uart0"}],
        "buses": [{"bus_name": "uart0", "protocol": "uart", "wires": {"rx": 0},
                   "options": {"baud": 9600, "data_bits": 8, "parity": "none",
                               "stop_bits": 1}}],
    })
    options = config.buses[0].options
    assert options["baudrate"] == 9600 and "baud" not in options
    assert options["stop_bits"] == 1.0 and "format" not in options


def test_decoder_only_the_node_knows_is_accepted_until_its_catalog_is():
    from app.models.capture import CaptureConfig

    config = CaptureConfig.model_validate(CAN_CAPTURE)
    assert config.buses[0].options == {"nominal_bitrate": 500000}


def test_save_checks_the_nodes_decoders(env):
    client, *_ = env
    put_status(client, "pi-a", capabilities=[sigrok_record(CAN)], capabilities_rev="r1")
    saved = client.put("/nodes/pi-a/config", json=node_config("pi-a", CAN_CAPTURE))
    assert saved.status_code == 200, saved.text
    options = saved.json()["node"]["config"]["capture"]["buses"][0]["options"]
    assert options == {"nominal_bitrate": 500000, "sample_point": 70.0}

    bad = dict(CAN_CAPTURE, buses=[dict(CAN_CAPTURE["buses"][0], options={"speed": 1})])
    refused = client.put("/nodes/pi-a/config", json=node_config("pi-a", bad))
    assert refused.status_code == 422
    assert "no option speed" in refused.json()["detail"]

    # This Node's sigrok has no UART decoder.
    refused = client.put("/nodes/pi-a/config", json=node_config("pi-a"))
    assert refused.status_code == 422
    assert "no decoder" in refused.json()["detail"]


def test_core_builtin_catalog_matches_the_agents():
    from app.models.decoder_rules import BUILTIN_FILE

    agent_copy = os.path.join(AGENT_DIR, "decoders_builtin.json")
    assert read(BUILTIN_FILE) == read(agent_copy)
