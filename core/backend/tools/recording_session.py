"""Shared by the demo tools: which session is recording, and where events go.

Events only reach the live timeline when they carry the session_id and dut_id
of the session being recorded (the ones the Core generated), so the demos ask
the Core for them instead of making IDs up:

  GET <core>/sessions/current  -> session_id, dut_id, voltage, recording nodes

Events are sent as one JSON array per batch, like Fluent Bit does:
  http://localhost:8000/ingest   straight to the Core (live timeline only,
                                 nothing stored, event_count stays 0)
  http://localhost:9880/packets  through Fluent Bit, like a real node (stored in
                                 wiresploit-event too: counted ~12 s after Stop,
                                 and shown again after a page reload)
"""
from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from dataclasses import dataclass

CORE_URL = "http://localhost:8000"
CORE_INGEST = f"{CORE_URL}/ingest"
FLUENT_BIT_INPUT = "http://localhost:9880/packets"


@dataclass
class Recording:
    session_id: str
    dut_id: str
    nodes: list[str]
    uart_type: str


def add_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("session and target")
    group.add_argument("--core", default=CORE_URL,
                       help="the Core, asked for the recording session (default: %(default)s)")
    group.add_argument("--target", default=CORE_INGEST,
                       help=f"where events go: {CORE_INGEST} (Core directly) or "
                            f"{FLUENT_BIT_INPUT} (through Fluent Bit) (default: %(default)s)")
    group.add_argument("--nodes", default=None,
                       help="node IDs to stamp on events (default: the session's recording nodes)")
    group.add_argument("--session", default=None,
                       help="session_id to use instead of asking the Core (needs --dut too)")
    group.add_argument("--dut", default=None, help="dut_id to use instead of asking the Core")


def find_recording(args: argparse.Namespace) -> Recording:
    """The session to stamp on events: --session/--dut, or the Core's running session."""
    if args.session or args.dut:
        if not (args.session and args.dut):
            raise SystemExit("--session and --dut go together (or leave both out to ask the Core)")
        nodes = _split(args.nodes) or ["pi-01", "pi-02"]
        return Recording(args.session, args.dut, nodes, "TTL-3.3V")

    url = f"{args.core.rstrip('/')}/sessions/current"
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            current = json.load(response)
    except (urllib.error.URLError, OSError) as error:
        raise SystemExit(f"Cannot reach the Core at {url}: {error}. Is it running?") from None

    session = current.get("session")
    if not session or session.get("status") != "running":
        if session and session.get("status") == "configured":
            raise SystemExit(f"Session {session['session_id']} is configured but not recording: "
                             "press Start capture in the UI, then run this again.")
        raise SystemExit("Nothing is recording. In the UI: Configure session, Confirm, "
                         "Start capture, then run this again.")
    nodes = _split(args.nodes) or [node["node_id"] for node in session.get("nodes", [])] or ["pi-01"]
    return Recording(session["session_id"], session["dut_id"], nodes,
                     f"TTL-{session['dut']['voltage_v']}V")


def describe(recording: Recording, target: str) -> str:
    return (f"session {recording.session_id}, DUT {recording.dut_id}, "
            f"nodes {', '.join(recording.nodes)} -> {target}")


def post_events(target: str, events: list[dict]) -> dict | None:
    """POST one batch as a JSON array. Returns the Core's {accepted, rejected}
    (Fluent Bit answers with no body: None)."""
    request = urllib.request.Request(
        target, data=json.dumps(events).encode(), method="POST",
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{target} answered HTTP {error.code}: {error.read().decode()[:300]}") from None
    except (urllib.error.URLError, OSError) as error:
        raise SystemExit(f"Cannot send to {target}: {error}") from None
    try:
        return json.loads(body) if body else None
    except ValueError:
        return None


def _split(raw: str | None) -> list[str]:
    return [part.strip() for part in (raw or "").split(",") if part.strip()]
