"""Node Service, session part: open sessions, start or stop Capture, and
track each Node's state, including heartbeat timeouts.

Two JSON objects go to each Node (D-33, D-34): the common session config (the
same for every Node) when the session is set up, and the Node's own capture
config at Start. The capture configs come from the Node Configuration Service
through ``capture_configs``; a Node without a saved one records the default
(one UART receive line on channel 0).

Commands go to all nodes at once (concurrently). Node states are kept in
memory: the answers to the Core's own commands set them, and so do the status
reports the Node agents send (``record_status``, D-33). A Core restart shows
each Node as online until its first status check, then marks it unreachable
after 15 s without a report.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from app.models.capture import default_capture
from app.models.node import NodeResult, NodeState, NodeStatus, NodeTarget
from app.node.client import NodeClient, NodeCommandError, NodeCommandRefused
from app.node.directory import NodeDirectory

STATUS_TIMEOUT_S = 15.0


class NodeService:
    def __init__(
        self,
        directory: NodeDirectory,
        client: NodeClient,
        capture_configs: Callable[[str], dict[str, Any]] | None = None,
        status_timeout_s: float = STATUS_TIMEOUT_S,
        monotonic: Callable[[], float] = time.monotonic,
    ):
        self._directory = directory
        self._client = client
        self._states: dict[str, NodeStatus] = {}
        self._status_timeout_s = status_timeout_s
        self._monotonic = monotonic
        self._last_status_at: dict[str, float] = {}
        self._recovery_sessions: dict[str, str] = {}
        self._timed_out_nodes: set[str] = set()
        # Per node: (capability list, rev) the Node reported. In memory only.
        self._capabilities: dict[str, tuple[list[dict[str, Any]], str | None]] = {}
        self.capture_configs = capture_configs or (lambda _node_id: default_capture().agent_body())

    async def configured_nodes(self) -> list[NodeTarget]:
        return await self._directory.configured_nodes()

    # --- State ------------------------------------------------------------------

    async def statuses(self) -> list[NodeStatus]:
        """Return each configured Node's state, expiring stale status at 15 s."""
        now = self._monotonic()
        result = []
        for node in await self.configured_nodes():
            last_status = self._last_status_at.setdefault(node.node_id, now)
            status = self._states.get(node.node_id) or NodeStatus(
                node_id=node.node_id, state=NodeState.ONLINE
            )
            if now - last_status >= self._status_timeout_s:
                self._timed_out_nodes.add(node.node_id)
                status = NodeStatus(node_id=node.node_id, state=NodeState.UNREACHABLE)
            result.append(self._with_capabilities(status))
        return result

    def _with_capabilities(self, status: NodeStatus) -> NodeStatus:
        stored = self._capabilities.get(status.node_id)
        if stored:
            status.capabilities, status.capabilities_rev = stored[0], stored[1]
        return status

    def capabilities(self, node_id: str) -> list[dict[str, Any]] | None:
        """The capability list a Node last reported, or None if it sent none."""
        stored = self._capabilities.get(node_id)
        return stored[0] if stored else None

    def capabilities_rev(self, node_id: str) -> str | None:
        """The revision that came with the Node's last capability list."""
        stored = self._capabilities.get(node_id)
        return stored[1] if stored else None

    def missing_capability(self, node_id: str) -> str | None:
        """Why this Node cannot capture, or None if it can or its capabilities
        are unknown (an older agent, or nothing reported yet)."""
        capabilities = self.capabilities(node_id)
        if capabilities is None:
            return None
        onboard = next((c for c in capabilities if c.get("id") == "onboard"), None)
        if onboard is None:
            return "no logic analyzer"
        if onboard.get("available"):
            return None
        detail = onboard.get("detail")
        reason = detail.get("reason") if isinstance(detail, dict) else None
        return reason or "logic analyzer unavailable"

    def is_ready_for(self, node_id: str, session_id: str) -> bool:
        status = self._states.get(node_id)
        return (
            status is not None
            and status.state is NodeState.READY
            and status.session_id == session_id
        )

    def record(
        self,
        node_id: str,
        state: NodeState,
        session_id: str | None = None,
        error: str | None = None,
    ) -> None:
        """Set a node's state after a Core command or an agent status report."""
        self._states[node_id] = self._with_capabilities(
            NodeStatus(node_id=node_id, state=state, session_id=session_id, error=error)
        )

    # Agent states (D-33) -> the Core's node states.
    AGENT_STATES = {
        "Online": NodeState.ONLINE,
        "Ready": NodeState.READY,
        "Running": NodeState.RECORDING,
    }

    def record_status(self, node_id: str, status: dict[str, Any]) -> NodeStatus:
        """Take a status report a Node agent sent (``PUT /api/v1/nodes/{id}/status``).

        A failed Capture shows as error with the Node's reason; otherwise the
        agent's state is mapped as is. A body with a ``capabilities`` list
        replaces the stored list and rev; a body without one keeps them, so the
        Node resends when the rev Core echoes differs from its own.
        """
        capabilities = status.get("capabilities")
        rev = status.get("capabilities_rev")
        if isinstance(capabilities, list) and isinstance(rev, str) and rev:
            self._capabilities[node_id] = (
                [c for c in capabilities if isinstance(c, dict)],
                rev if isinstance(rev, str) else None,
            )
        now = self._monotonic()
        last_status = self._last_status_at.get(node_id, now)
        previously_unreachable = now - last_status >= self._status_timeout_s
        state = self.AGENT_STATES.get(str(status.get("state")), NodeState.ERROR)
        capture = status.get("capture") or {}
        error = status.get("last_error") or None
        if capture.get("state") == "failed":
            state = NodeState.ERROR
        elif state is not NodeState.ERROR:
            error = None
        session_id = status.get("session_id") if state is not NodeState.ONLINE else None
        if previously_unreachable:
            self._timed_out_nodes.add(node_id)
            if state is not NodeState.ONLINE and isinstance(session_id, str):
                self._recovery_sessions[node_id] = session_id
            state, session_id, error = NodeState.ONLINE, None, None
        elif node_id in self._recovery_sessions:
            if state is NodeState.ONLINE:
                self._recovery_sessions.pop(node_id, None)
            else:
                state, session_id, error = NodeState.ONLINE, None, None
        self._last_status_at[node_id] = now
        self.record(node_id, state, session_id, error)
        return self._states[node_id]

    def recovery_session(self, node_id: str) -> str | None:
        """Return a reported session that must be closed before accepting recovery."""
        return self._recovery_sessions.get(node_id)

    def take_timed_out_nodes(self) -> set[str]:
        """Return Nodes whose 15 s status timeout was observed since last read."""
        timed_out = self._timed_out_nodes
        self._timed_out_nodes = set()
        return timed_out

    def confirm_recovery_closed(self, node_id: str) -> None:
        """Clear the recovery close after the Node confirms it."""
        self._recovery_sessions.pop(node_id, None)

    async def close_recovered_session(self, node_id: str, session_id: str) -> None:
        """Close a session reported after its Node missed the heartbeat limit."""
        target = next(
            (node for node in await self.configured_nodes() if node.node_id == node_id),
            None,
        )
        if target is None:
            return
        await self._client.close_session(target, session_id)

    async def probe(self, nodes: list[NodeTarget]) -> set[str]:
        """Check that Core can still reach each active Node's command API.

        Status reports travel from Node to Core, so a working heartbeat alone
        cannot detect a broken Core-to-Node connection. Keep a sticky loss
        event when this probe fails; a later heartbeat must not erase it before
        session sync can close the active session.
        """
        async def one(node: NodeTarget) -> str | None:
            try:
                await self._client.describe(node)
            except NodeCommandRefused:
                # An HTTP response proves the Node API is reachable. Its
                # refusal may be an auth/configuration problem, not a link loss.
                return None
            except NodeCommandError as exc:
                self._timed_out_nodes.add(node.node_id)
                self.record(
                    node.node_id,
                    NodeState.UNREACHABLE,
                    error=f"Node API did not respond: {exc}",
                )
                return node.node_id
            return None

        failed = await asyncio.gather(*(one(node) for node in nodes))
        return {node_id for node_id in failed if node_id is not None}

    # --- Commands ---------------------------------------------------------------

    async def send_session(self, nodes: list[NodeTarget], info: dict[str, Any]) -> list[NodeResult]:
        """Send the common session config. Accepted -> ready.

        ``info`` is the session and DUT as the Core saved them
        (``{"session": ..., "dut": ...}``); every Node gets the same object.
        """
        session, dut = info["session"], info["dut"]
        session_id = session["session_id"]
        config = {
            "name": session.get("name"),
            "analyst": session.get("analyst"),
            "dut_id": dut["dut_id"],
            "dut": {key: dut.get(key) for key in ("dut_id", "name", "model", "voltage_v", "notes")},
        }

        async def one(node: NodeTarget) -> None:
            await self._client.open_session(node, session_id, config)

        results = await self._broadcast(nodes, one)
        self._record_results(results, session_id, NodeState.READY)
        return results

    async def start(self, nodes: list[NodeTarget], session_id: str) -> list[NodeResult]:
        """Send each Node its own capture config and start it. Accepted -> recording."""

        async def one(node: NodeTarget) -> None:
            await self._client.start_capture(node, session_id, self.capture_configs(node.node_id))

        results = await self._broadcast(nodes, one)
        self._record_results(results, session_id, NodeState.RECORDING)
        return results

    async def stop(
        self, nodes: list[NodeTarget], session_id: str, keep_session: bool = False
    ) -> list[NodeResult]:
        """Accepted -> online (the session is over, and closed on the Node), or
        back to ready when keep_session (Capture stops, the session stays open)."""

        async def one(node: NodeTarget) -> None:
            await self._client.stop_capture(node, session_id, close=not keep_session)

        results = await self._broadcast(nodes, one)
        if keep_session:
            self._record_results(results, session_id, NodeState.READY)
        else:
            for result in results:
                if result.ok:
                    self.record(result.node_id, NodeState.ONLINE)
                else:
                    self.record(result.node_id, NodeState.ERROR, session_id,
                                f"did not confirm stop: {result.error}")
        return results

    def _record_results(
        self, results: list[NodeResult], session_id: str, ok_state: NodeState
    ) -> None:
        for result in results:
            if result.ok:
                self.record(result.node_id, ok_state, session_id)
            else:
                self.record(result.node_id, NodeState.ERROR, session_id, result.error)

    async def _broadcast(
        self,
        nodes: list[NodeTarget],
        command: Callable[[NodeTarget], Awaitable[None]],
    ) -> list[NodeResult]:
        async def one(node: NodeTarget) -> NodeResult:
            try:
                await command(node)
            except NodeCommandError as exc:
                return NodeResult(node.node_id, ok=False, error=str(exc))
            return NodeResult(node.node_id, ok=True)

        return list(await asyncio.gather(*(one(node) for node in nodes)))
