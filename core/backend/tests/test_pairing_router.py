"""Pair, identify and forget routes, with a fake NodeClient."""

import asyncio
import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.errors import register_error_handlers
from app.models.node import NodeTarget
from app.node.client import NodeClient, NodeCommandRefused
from app.node.pairing_router import router
from app.node.pairing_store import PALETTE, PairingStore
from app.node.unpaired import UnpairedNodes

CORE_ID = "core-1234"
ADDRESS = "http://pi-a:8701"


class FakeClient:
    def __init__(self):
        self.calls = []
        self.error = None

    def _maybe_fail(self):
        if self.error is not None:
            raise self.error

    async def pair(self, address, code, token, core_id, led_color):
        self.calls.append(("pair", address, code, token, core_id, led_color))
        self._maybe_fail()

    async def identify(self, address, color, seconds, token):
        self.calls.append(("identify", address, color, seconds, token))
        self._maybe_fail()

    async def unpair(self, node):
        self.calls.append(("unpair", node))
        self._maybe_fail()


@pytest.fixture
def env(tmp_path):
    store = PairingStore(tmp_path / "paired_nodes.json")
    unpaired = UnpairedNodes()
    unpaired.announce("pi-a", "Bench Pi", ADDRESS)
    fake = FakeClient()
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(router)
    app.state.core_id = CORE_ID
    app.state.pairing_store = store
    app.state.unpaired_nodes = unpaired
    app.state.node_client = fake
    return TestClient(app), store, unpaired, fake


def refused(status):
    return NodeCommandRefused(f"refused: HTTP {status}", status, {})


def test_pair_saves_after_node_accepts(env):
    client, store, unpaired, _ = env
    reply = client.post("/api/v1/nodes/pi-a/pair", json={"code": "ABCDE-23456"})
    assert reply.status_code == 200
    saved = store.get("pi-a")
    assert saved is not None
    assert (saved.name, saved.address) == ("Bench Pi", ADDRESS)
    assert unpaired.get("pi-a") is None


def test_pair_wrong_code_403_saves_nothing(env):
    client, store, unpaired, fake = env
    fake.error = refused(403)
    reply = client.post("/api/v1/nodes/pi-a/pair", json={"code": "AAAAA-AAAAA"})
    assert reply.status_code == 403
    assert store.all() == []
    assert unpaired.get("pi-a") is not None


def test_pair_already_paired_409_saves_nothing(env):
    client, store, _, fake = env
    fake.error = refused(409)
    reply = client.post("/api/v1/nodes/pi-a/pair", json={"code": "ABCDE-23456"})
    assert reply.status_code == 409
    assert store.all() == []


def test_pair_unreachable_node_502_saves_nothing(env):
    client, store, _, fake = env
    fake.error = httpx.ConnectError("down")
    reply = client.post("/api/v1/nodes/pi-a/pair", json={"code": "ABCDE-23456"})
    assert reply.status_code == 502
    assert store.all() == []


def test_pair_unknown_node_404(env):
    client, _, _, fake = env
    reply = client.post("/api/v1/nodes/nope/pair", json={"code": "ABCDE-23456"})
    assert reply.status_code == 404
    assert fake.calls == []


def test_pair_sends_core_id_and_color(env):
    client, store, _, fake = env
    client.post("/api/v1/nodes/pi-a/pair", json={"code": "ABCDE-23456"})
    _, address, code, token, core_id, color = fake.calls[0]
    assert address == ADDRESS
    assert code == "ABCDE-23456"
    assert core_id == CORE_ID
    assert color in PALETTE
    saved = store.get("pi-a")
    assert (saved.token, saved.led_color) == (token, color)


def test_pair_response_has_no_token(env):
    client, store, _, _ = env
    body = client.post("/api/v1/nodes/pi-a/pair", json={"code": "ABCDE-23456"}).json()
    assert "token" not in body
    assert body["node_id"] == "pi-a"
    assert body["led_color"] in PALETTE
    assert store.get("pi-a").token not in str(body)


def test_identify_unpaired_uses_next_free_color(env):
    client, store, _, fake = env
    store.add("other", "Other", "http://other:8701")  # takes the first colour
    reply = client.post("/api/v1/nodes/pi-a/identify")
    assert reply.status_code == 200
    assert fake.calls == [("identify", ADDRESS, PALETTE[1], 5, None)]


def test_identify_paired_uses_own_color_and_token(env):
    client, store, _, fake = env
    node = store.add("pi-b", "Pi B", "http://pi-b:8701")
    reply = client.post("/api/v1/nodes/pi-b/identify")
    assert reply.status_code == 200
    assert fake.calls == [
        ("identify", "http://pi-b:8701", node.led_color, 5, node.token)
    ]


def test_identify_unknown_node_404(env):
    client, *_ = env
    assert client.post("/api/v1/nodes/nope/identify").status_code == 404


def test_forget_removes_after_node_answers(env):
    client, store, _, fake = env
    store.add("pi-b", "Pi B", "http://pi-b:8701")
    reply = client.delete("/api/v1/nodes/pi-b/pairing")
    assert reply.status_code == 200
    assert reply.json() == {"node_reached": True}
    assert store.get("pi-b") is None
    assert fake.calls[0][1].node_id == "pi-b"


def test_forget_removes_even_if_node_unreachable(env):
    client, store, _, fake = env
    store.add("pi-b", "Pi B", "http://pi-b:8701")
    fake.error = httpx.ConnectError("down")
    reply = client.delete("/api/v1/nodes/pi-b/pairing")
    assert reply.status_code == 200
    assert reply.json() == {"node_reached": False}
    assert store.get("pi-b") is None


def test_forget_unknown_node_404(env):
    client, *_ = env
    assert client.delete("/api/v1/nodes/nope/pairing").status_code == 404


def test_node_client_calls_node_routes():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={})

    client = NodeClient(transport=httpx.MockTransport(handler))
    asyncio.run(client.pair(ADDRESS, "ABCDE-23456", "t" * 43, CORE_ID, "red"))
    asyncio.run(client.identify(ADDRESS, "red", 5, None))
    asyncio.run(client.identify(ADDRESS, "blue", 5, "t" * 43))
    asyncio.run(client.unpair(NodeTarget("pi-a", ADDRESS, "t" * 43)))
    pair, ident, ident_tok, unpair = seen
    assert (pair.method, pair.url.path) == ("POST", "/api/v1/pair")
    assert json.loads(pair.content) == {
        "code": "ABCDE-23456",
        "token": "t" * 43,
        "core_id": CORE_ID,
        "led_color": "red",
    }
    assert json.loads(ident.content) == {"color": "red", "seconds": 5}
    assert "authorization" not in ident.headers
    assert ident_tok.headers["authorization"] == "Bearer " + "t" * 43
    assert (unpair.method, unpair.url.path) == ("DELETE", "/api/v1/pairing")
    assert unpair.headers["authorization"] == "Bearer " + "t" * 43
    asyncio.run(client.close())
