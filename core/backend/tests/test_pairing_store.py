"""Tests for the paired Nodes store and the LED colour picker."""

import os
import stat
from dataclasses import replace

import pytest

from app.node import pairing_store
from app.node.pairing_store import PALETTE, PairedNode, PairingStore, pick_color


def _node(color, last_seen="2026-01-01T00:00:00+00:00", node_id=None):
    return PairedNode(
        node_id=node_id or f"node-{color}",
        name=color,
        address="<pi-host>",
        token="t" * 43,
        led_color=color,
        paired_at="2026-01-01T00:00:00+00:00",
        last_seen=last_seen,
    )


def test_pick_first_free_color():
    assert pick_color([_node("red"), _node("green")]) == "blue"


def test_pick_reuses_longest_offline():
    nodes = [_node(c, last_seen="2026-02-01T00:00:00+00:00") for c in PALETTE]
    nodes = [
        (
            replace(n, last_seen="2026-01-01T00:00:00+00:00")
            if n.led_color == "orange"
            else n
        )
        for n in nodes
    ]
    assert pick_color(nodes) == "orange"


def test_add_makes_token_and_color(tmp_path):
    store = PairingStore(tmp_path / "paired_nodes.json")
    node = store.add("n1", "Bench Node", "<pi-host>")
    assert len(node.token) >= 43
    assert node.led_color in PALETTE
    assert store.get("n1") == node
    assert store.by_token(node.token) == node


def test_store_survives_reload(tmp_path):
    path = tmp_path / "paired_nodes.json"
    node = PairingStore(path).add("n1", "Bench Node", "<pi-host>")
    assert PairingStore(path).get("n1") == node
    assert PairingStore(path).all() == [node]


def test_store_file_mode_600(tmp_path):
    path = tmp_path / "paired_nodes.json"
    PairingStore(path).add("n1", "Bench Node", "<pi-host>")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_by_token_wrong_token_returns_none(tmp_path):
    store = PairingStore(tmp_path / "paired_nodes.json")
    store.add("n1", "Bench Node", "<pi-host>")
    assert store.by_token("x" * 43) is None


def test_remove_unknown_returns_false(tmp_path):
    store = PairingStore(tmp_path / "paired_nodes.json")
    assert store.remove("missing") is False


def test_remove_known_returns_true(tmp_path):
    store = PairingStore(tmp_path / "paired_nodes.json")
    store.add("n1", "Bench Node", "<pi-host>")
    assert store.remove("n1") is True
    assert store.get("n1") is None


def test_write_is_atomic(tmp_path, monkeypatch):
    path = tmp_path / "paired_nodes.json"
    store = PairingStore(path)
    store.add("n1", "Bench Node", "<pi-host>")
    before = path.read_text()

    def boom(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(pairing_store.os, "replace", boom)
    with pytest.raises(OSError):
        store.add("n2", "Second Node", "<pi-host>")
    assert path.read_text() == before


def test_touch_throttles_saves_unless_address_changes(tmp_path):
    now = [100.0]
    stamps = iter(f"2026-01-01T00:00:{i:02d}+00:00" for i in range(60))
    store = PairingStore(
        tmp_path / "paired_nodes.json",
        clock=lambda: next(stamps),
        monotonic=lambda: now[0],
    )
    store.add("n1", "Bench Node", "<pi-host>")
    path = tmp_path / "paired_nodes.json"
    saved = path.read_text()

    now[0] += 5
    store.touch("n1")
    assert path.read_text() == saved  # inside 30 s: memory only
    assert store.get("n1").last_seen != PairingStore(path).get("n1").last_seen

    store.touch("n1", "<other-host>")  # address change saves at once
    assert PairingStore(path).get("n1").address == "<other-host>"

    now[0] += 31
    store.touch("n1")
    assert PairingStore(path).get("n1").last_seen == store.get("n1").last_seen


def test_touch_unknown_is_ignored(tmp_path):
    store = PairingStore(tmp_path / "paired_nodes.json")
    store.touch("missing")


def test_add_keeps_given_token_and_color(tmp_path):
    store = PairingStore(tmp_path / "paired_nodes.json")
    node = store.add("pi-a", "Pi A", "http://pi-a:8701", token="t" * 43, led_color="blue")
    assert (node.token, node.led_color) == ("t" * 43, "blue")
    assert PairingStore(tmp_path / "paired_nodes.json").get("pi-a") == node
