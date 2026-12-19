"""The real app answers the paths the web application uses after the proxy
strips /api (Vite and nginx rewrite /api/nodes/... to /nodes/...)."""

import logging

import pytest
from fastapi.testclient import TestClient

from app.node.pairing_store import PairingStore
from app.node.unpaired import UnpairedNodes


class FakeClient:
    def __init__(self):
        self.calls = []

    async def pair(self, address, code, token, core_id, led_color):
        self.calls.append("pair")

    async def identify(self, address, color, seconds, token):
        self.calls.append("identify")

    async def unpair(self, node):
        self.calls.append("unpair")


@pytest.fixture(scope="module")
def app():
    """The real app. Importing app.main runs configure_app_logging, which
    changes the ``app`` logger for the rest of the run, so restore it after."""
    logger = logging.getLogger("app")
    saved = (logger.level, list(logger.handlers), logger.propagate)
    from app.main import app as real_app

    saved_state = dict(real_app.state._state)
    yield real_app
    real_app.state._state.clear()
    real_app.state._state.update(saved_state)
    logger.setLevel(saved[0])
    logger.handlers[:] = saved[1]
    logger.propagate = saved[2]


@pytest.fixture
def client(app, tmp_path):
    app.state.core_id = "core-1234"
    app.state.pairing_store = PairingStore(tmp_path / "paired_nodes.json")
    app.state.unpaired_nodes = UnpairedNodes()
    app.state.node_client = FakeClient()
    app.state.unpaired_nodes.announce("pi-a", "Bench Pi", "http://pi-a:8701")
    return TestClient(app)


def test_frontend_paths_reach_the_pairing_routes(app, client):
    listed = client.get("/nodes/unpaired")
    assert listed.status_code == 200
    assert [n["node_id"] for n in listed.json()["nodes"]] == ["pi-a"]
    assert client.post("/nodes/pi-a/identify").status_code == 200
    paired = client.post("/nodes/pi-a/pair", json={"code": "ABCDE-23456"})
    assert paired.status_code == 200
    assert client.get("/nodes/unpaired").json()["nodes"] == []
    assert client.delete("/nodes/pi-a/pairing").status_code == 200
    assert app.state.node_client.calls == ["identify", "pair", "unpair"]


def test_node_routes_stay_under_api_v1(app, client):
    reply = client.post(
        "/api/v1/nodes/announce",
        json={"node_id": "pi-b", "name": "B", "address": "http://pi-b:8701"},
    )
    assert reply.status_code == 200
    assert client.get("/api/v1/nodes/unpaired").status_code == 404
