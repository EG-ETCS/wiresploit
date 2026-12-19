"""Announce and status routes: unpaired Nodes, per-Node tokens, shared token."""

import asyncio

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.errors import register_error_handlers
from app.models.node import NodeTarget
from app.node.client import NodeClient
from app.node.configuration_repository import InMemoryNodeConfigurationRepository
from app.node.configuration_router import router as configuration_router
from app.node.configuration_service import NodeConfigurationService
from app.node.directory import (
    AnnouncedNodeDirectory,
    CompositeNodeDirectory,
    EnvNodeDirectory,
    PairedNodeDirectory,
)
from app.node.pairing_router import router as pairing_router
from app.node.pairing_store import PairingStore
from app.node.service import NodeService
from app.node.status_router import router as status_router
from app.node.unpaired import UnpairedNodes

SHARED = "s" * 43
CORE_ID = "core-1234"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def env(tmp_path):
    clock = Clock()
    store = PairingStore(tmp_path / "paired_nodes.json")
    unpaired = UnpairedNodes(clock=clock)
    announced = AnnouncedNodeDirectory()
    environment = EnvNodeDirectory([NodeTarget("env-a", "http://env-a:8701")])
    directory = CompositeNodeDirectory(
        PairedNodeDirectory(store), announced, environment
    )
    client = NodeClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200))
    )
    nodes = NodeService(directory, client)
    configs = NodeConfigurationService(
        InMemoryNodeConfigurationRepository(),
        directory,
        client,
        nodes,
        pairing_store=store,
    )
    app = FastAPI()
    register_error_handlers(app)
    for router in (pairing_router, status_router, configuration_router):
        app.include_router(router)
    app.state.core_id = CORE_ID
    app.state.pairing_store = store
    app.state.unpaired_nodes = unpaired
    app.state.announced_nodes = announced
    app.state.node_service = nodes
    app.state.node_token = SHARED
    app.state.node_configuration_service = configs
    return TestClient(app), store, clock


def announce(client, node_id="pi-a", name="Bench Pi", address="http://pi-a:8701"):
    return client.post(
        "/api/v1/nodes/announce",
        json={"node_id": node_id, "name": name, "address": address},
    )


def status(client, node_id, token, **extra):
    return client.put(
        f"/api/v1/nodes/{node_id}/status",
        json={"state": "Online", **extra},
        headers={"Authorization": f"Bearer {token}"},
    )


def test_announce_lists_node_as_unpaired(env):
    client, _, _ = env
    reply = announce(client)
    assert reply.status_code == 200
    assert reply.json() == {"core_id": CORE_ID, "paired": False}
    listed = client.get("/nodes/unpaired").json()["nodes"]
    assert [(n["node_id"], n["name"], n["address"]) for n in listed] == [
        ("pi-a", "Bench Pi", "http://pi-a:8701")
    ]


def test_unpaired_entry_expires_after_30_s(env):
    client, _, clock = env
    announce(client)
    clock.now += 31
    assert client.get("/nodes/unpaired").json()["nodes"] == []


def test_announce_bad_address_400(env):
    client, _, _ = env
    reply = announce(client, address="ftp://pi-a")
    assert reply.status_code == 400
    assert "address" in reply.text


def test_announce_from_paired_node_drops_pairing(env):
    client, store, _ = env
    store.add("pi-a", "Bench Pi", "http://pi-a:8701")
    assert announce(client).status_code == 200
    assert store.get("pi-a") is None
    listed = client.get("/nodes/unpaired").json()["nodes"]
    assert [n["node_id"] for n in listed] == ["pi-a"]


def test_status_with_node_token_ok_and_returns_color(env):
    client, store, _ = env
    paired = store.add("pi-a", "Bench Pi", "http://pi-a:8701")
    reply = status(client, "pi-a", paired.token)
    assert reply.status_code == 200
    assert reply.json()["led_color"] == paired.led_color


def test_status_with_wrong_token_401(env):
    client, store, _ = env
    store.add("pi-a", "Bench Pi", "http://pi-a:8701")
    assert status(client, "pi-a", "nope").status_code == 401


def test_status_with_other_nodes_token_401(env):
    client, store, _ = env
    a = store.add("pi-a", "A", "http://pi-a:8701")
    store.add("pi-b", "B", "http://pi-b:8701")
    assert status(client, "pi-b", a.token).status_code == 401


def test_status_moves_address(env):
    client, store, _ = env
    paired = store.add("pi-a", "Bench Pi", "http://pi-a:8701")
    reply = status(client, "pi-a", paired.token, address="http://pi-a2:8701/")
    assert reply.status_code == 200
    assert store.get("pi-a").address == "http://pi-a2:8701"
    targets = asyncio.run(client.app.state.node_service.configured_nodes())
    assert {t.node_id: t.address for t in targets}["pi-a"] == "http://pi-a2:8701"


def test_status_bad_address_400(env):
    client, store, _ = env
    paired = store.add("pi-a", "Bench Pi", "http://pi-a:8701")
    assert status(client, "pi-a", paired.token, address="ftp://x").status_code == 400


def test_status_survives_store_write_error(env, monkeypatch):
    client, store, _ = env
    paired = store.add("pi-a", "Bench Pi", "http://pi-a:8701")

    def broken(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(store, "touch", broken)
    reply = status(client, "pi-a", paired.token)
    assert reply.status_code == 200
    assert reply.json()["led_color"] == paired.led_color


def test_shared_token_still_works_for_hand_configured_nodes(env):
    client, _, _ = env
    # Listed in WIRESPLOIT_NODES: no address needed.
    listed = status(client, "env-a", SHARED)
    assert listed.status_code == 200
    assert listed.json()["led_color"] is None
    # Announced by the shared token (D-37): the address is kept.
    assert status(client, "pi-z", SHARED).status_code == 400
    reply = status(client, "pi-z", SHARED, address="http://pi-z:8701")
    assert reply.status_code == 200
    assert reply.json()["led_color"] is None
    targets = asyncio.run(client.app.state.node_service.configured_nodes())
    assert "pi-z" in {t.node_id for t in targets}


def test_paired_nodes_entry_carries_name_and_led_color(env):
    client, store, _ = env
    paired = store.add("pi-a", "Bench Pi", "http://pi-a:8701")
    entries = {n["node_id"]: n for n in client.get("/nodes").json()["nodes"]}
    assert entries["pi-a"]["name"] == "Bench Pi"
    assert entries["pi-a"]["led_color"] == paired.led_color
    assert entries["env-a"]["name"] is None
    assert entries["env-a"]["led_color"] is None


def test_paired_directory_carries_token(env):
    client, store, _ = env
    paired = store.add("pi-a", "Bench Pi", "http://pi-a:8701")
    targets = asyncio.run(client.app.state.node_service.configured_nodes())
    assert {t.node_id: t.token for t in targets}["pi-a"] == paired.token


def test_client_sends_per_node_token():
    seen = []

    def handler(request):
        seen.append(request.headers.get("authorization"))
        return httpx.Response(200, json={})

    client = NodeClient(transport=httpx.MockTransport(handler), token=SHARED)
    own = NodeTarget("pi-a", "http://pi-a:8701", token="n" * 43)
    shared = NodeTarget("pi-b", "http://pi-b:8701")
    asyncio.run(client.describe(own))
    asyncio.run(client.describe(shared))
    assert seen == [f"Bearer {'n' * 43}", f"Bearer {SHARED}"]


def test_shared_token_refused_for_paired_node(env):
    client, store, _ = env
    paired = store.add("pi-a", "Bench Pi", "http://pi-a:8701")
    assert status(client, "pi-a", paired.token, state="Running").status_code == 200
    before = client.app.state.node_service.record_status("pi-a", {}).state
    reply = status(client, "pi-a", SHARED, state="Online")
    assert reply.status_code == 401
    assert client.app.state.node_service.record_status("pi-a", {}).state == before


def test_paired_node_default_name_is_its_announced_name(env):
    client, store, _ = env
    store.add("serial1", "Bench Pi", "http://pi-a:8701")
    body = client.get("/nodes/serial1").json()
    assert body["name"] == "Bench Pi"
    assert body["config"]["name"] == "Bench Pi"
    assert body["config"]["setup"]["node_name"] == "Bench Pi"


def test_node_list_says_when_a_paired_node_was_last_heard_from(env, monkeypatch):
    client, store, _ = env
    times = iter(["2026-12-19T01:00:00+00:00", "2026-12-19T01:00:05+00:00"])
    monkeypatch.setattr(store, "_clock", lambda: next(times))
    paired = store.add("pi-a", "Bench Pi", "http://pi-a:8701")
    assert status(client, "pi-a", paired.token).status_code == 200
    entries = {n["node_id"]: n for n in client.get("/nodes").json()["nodes"]}
    assert entries["pi-a"]["last_seen"] == "2026-12-19T01:00:05+00:00"
    assert entries["env-a"]["last_seen"] is None
