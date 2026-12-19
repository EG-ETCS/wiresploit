"""Limits of the unpaired list and of what an announce may carry."""

from test_announce_status import announce, env  # noqa: F401  (the env fixture)

from app.models.node import NodeTarget
from app.node.pairing_store import PairingStore
from app.node.unpaired import UnpairedNodes


def test_oldest_entry_is_dropped_at_the_limit():
    unpaired = UnpairedNodes(max_entries=3)
    for node_id in ("a", "b", "c", "d"):
        unpaired.announce(node_id, node_id, f"http://{node_id}:8701")
    assert [e["node_id"] for e in unpaired.list()] == ["b", "c", "d"]


def test_refresh_keeps_a_node_and_moves_it_to_the_newest_place():
    unpaired = UnpairedNodes(max_entries=3)
    for node_id in ("a", "b", "c"):
        unpaired.announce(node_id, node_id, f"http://{node_id}:8701")
    unpaired.announce("a", "a", "http://a:8701")
    unpaired.announce("d", "d", "http://d:8701")
    assert [e["node_id"] for e in unpaired.list()] == ["c", "a", "d"]


def test_announce_expires_old_entries():
    now = [0.0]
    unpaired = UnpairedNodes(ttl_s=30, clock=lambda: now[0])
    unpaired.announce("a", "a", "http://a:8701")
    now[0] = 31.0
    unpaired.announce("b", "b", "http://b:8701")
    assert list(unpaired._seen) == ["b"]


def test_long_name_is_refused(env):  # noqa: F811
    client, _, _ = env
    assert announce(client, name="n" * 64).status_code == 200
    assert announce(client, name="n" * 65).status_code == 400


def test_token_is_not_in_the_repr(tmp_path):
    assert "secret" not in repr(NodeTarget("a", "http://a:8701", "secret"))
    store = PairingStore(tmp_path / "paired_nodes.json")
    node = store.add("a", "A", "http://a:8701", token="secret")
    assert "secret" not in repr(node)
