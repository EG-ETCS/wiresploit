"""Node Service, session part: send the session + DUT info (JSON 2), start, stop,
and keep each node's state (online -> ready -> recording).

Scope: only what a session needs from the nodes. The node configuration
(JSON 1: capture mode, channels, buses) is NOT handled here; it belongs to
the Node Service owner, who also replaces EnvNodeDirectory with the real
list of configured nodes.

Commands go to all nodes at once (concurrently). Every command gets its own
command_id, so a node can recognise a repeat.

Node states live in memory: a Core restart shows every node as online again
until the next command. Nodes do not report their state yet; record() is
where their acks and heartbeats will land when they do.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from app.ids import new_id
from app.models.node import NodeResult, NodeState, NodeStatus, NodeTarget
from app.node.client import NodeClient, NodeCommandError
from app.node.directory import NodeDirectory


class NodeService:
    def __init__(self, directory: NodeDirectory, client: NodeClient):
        self._directory = directory
        self._client = client
        self._states: dict[str, NodeStatus] = {}

    async def configured_nodes(self) -> list[NodeTarget]:
        return await self._directory.configured_nodes()

    # --- State ------------------------------------------------------------------

    async def statuses(self) -> list[NodeStatus]:
        """The state of every configured node; online if nothing happened yet."""
        return [
            self._states.get(node.node_id) or NodeStatus(node_id=node.node_id, state=NodeState.ONLINE)
            for node in await self.configured_nodes()
        ]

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
        """Set a node's state. Called by the commands below today; by the Node Router later."""
        self._states[node_id] = NodeStatus(
            node_id=node_id, state=state, session_id=session_id, error=error
        )

    # --- Commands ---------------------------------------------------------------

    async def send_session(self, nodes: list[NodeTarget], info: dict[str, Any]) -> list[NodeResult]:
        """Broadcast JSON 2 ({"session": ..., "dut": ...}). Accepted -> ready."""
        session_id = info["session"]["session_id"]
        results = await self._broadcast(nodes, self._client.put_session, lambda: dict(info))
        self._record_results(results, session_id, NodeState.READY)
        return results

    async def start(self, nodes: list[NodeTarget], session_id: str) -> list[NodeResult]:
        """Accepted -> recording."""
        results = await self._broadcast(nodes, self._client.start, lambda: {"session_id": session_id})
        self._record_results(results, session_id, NodeState.RECORDING)
        return results

    async def stop(
        self, nodes: list[NodeTarget], session_id: str, keep_session: bool = False
    ) -> list[NodeResult]:
        """Accepted -> online (the session is over), or back to ready when
        keep_session (undoing a Start that failed on another node)."""
        results = await self._broadcast(nodes, self._client.stop, lambda: {"session_id": session_id})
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

    def _record_results(self, results: list[NodeResult], session_id: str, ok_state: NodeState) -> None:
        for result in results:
            if result.ok:
                self.record(result.node_id, ok_state, session_id)
            else:
                self.record(result.node_id, NodeState.ERROR, session_id, result.error)

    async def _broadcast(
        self,
        nodes: list[NodeTarget],
        command: Callable[[NodeTarget, dict[str, Any]], Awaitable[None]],
        make_body: Callable[[], dict[str, Any]],
    ) -> list[NodeResult]:
        async def one(node: NodeTarget) -> NodeResult:
            body = {"command_id": new_id("cmd"), **make_body()}
            try:
                await command(node, body)
            except NodeCommandError as exc:
                return NodeResult(node.node_id, ok=False, error=str(exc))
            return NodeResult(node.node_id, ok=True)

        return list(await asyncio.gather(*(one(node) for node in nodes)))
