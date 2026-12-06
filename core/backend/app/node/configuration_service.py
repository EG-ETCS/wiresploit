"""Node list, configuration delivery, bulk settings and role management."""
from __future__ import annotations

import asyncio
from typing import Any

from app.errors import Conflict, NodeCommandFailed, NotFound
from app.models.node import NodeResult, NodeState, NodeStatus, NodeTarget
from app.models.node_configuration import (
    ApplyAllResult, NodeConfig, NodeConfigurationRecord, NodeConfigurationResponse, NodeSetup,
    NodeDelivery, NodeRole, NodeRoleUpdate, NodeSettings, SaveNodeConfigurationResponse,
)
from app.node.client import NodeClient, NodeCommandError, NodeCommandRefused
from app.node.configuration_repository import NodeConfigurationRepository
from app.node.directory import NodeDirectory
from app.node.service import NodeService


class NodeConfigurationService:
    def __init__(
        self,
        repository: NodeConfigurationRepository,
        directory: NodeDirectory,
        client: NodeClient,
        sessions: NodeService,
    ):
        self._repository = repository
        self._directory = directory
        self._client = client
        self._sessions = sessions
        # Current-session UI state only. Configurations are intentionally not
        # written to Elasticsearch and disappear when the Core restarts.
        self._configs: dict[str, NodeConfig] = {}

    async def list(self) -> list[NodeConfigurationResponse]:
        return await self._views(await self._targets(), probe=True)

    async def get(self, node_id: str) -> NodeConfigurationResponse:
        target = await self._target(node_id)
        return (await self._views([target], probe=True))[0]

    async def save_config(self, node_id: str, config: NodeConfig) -> SaveNodeConfigurationResponse:
        target = await self._target(node_id)
        await self._assert_session_stopped()
        delivery = await self._deliver(target, config)
        if delivery.ok:
            self._configs[node_id] = config
        node = (await self._views([target], probe=False))[0]
        node = node.model_copy(update={"config": config})
        if not delivery.ok:
            node = node.model_copy(update={"connection": "unreachable", "connection_note": delivery.error})
        return SaveNodeConfigurationResponse(node=node, delivery=delivery)

    async def apply_all(self, settings: NodeSettings) -> list[ApplyAllResult]:
        targets = await self._targets()
        statuses = await self._state_map()
        locked = [t for t in targets if statuses.get(t.node_id) is NodeState.RECORDING]
        if locked:
            raise Conflict("Stop the running session before changing node configurations")
        eligible = targets

        async def apply(target: NodeTarget) -> ApplyAllResult:
            record = await self._record(target)
            current = self._config_for(record)
            new_config = NodeConfig.model_validate({
                **current.model_dump(),
                "setup": settings.setup.model_copy(update={"node_name": current.name}).model_dump(),
                "capture": settings.capture.model_dump(),
            })
            try:
                delivery = await self._deliver(target, new_config)
            except NodeCommandFailed as exc:
                return ApplyAllResult(
                    node_id=target.node_id, ok=False, skipped=False,
                    error=exc.results[0].get("error", str(exc)),
                )
            if delivery.ok:
                self._configs[target.node_id] = new_config
            return ApplyAllResult(
                node_id=target.node_id, ok=delivery.ok, skipped=False, error=delivery.error
            )

        outcomes = await asyncio.gather(*(apply(target) for target in eligible))
        skipped = [ApplyAllResult(node_id=t.node_id, ok=True, skipped=True, error="recording") for t in locked]
        results = list(outcomes) + skipped
        refused = [r for r in results if not r.ok and r.error and r.error.startswith("refused:")]
        if refused:
            raise NodeCommandFailed(
                "One or more Nodes refused their configuration.", "config",
                [r.model_dump() for r in results],
            )
        return results

    async def update_roles(self, updates: list[NodeRoleUpdate]) -> list[NodeConfigurationResponse]:
        await self._assert_session_stopped()
        if len({item.node_id for item in updates}) != len(updates):
            raise Conflict("A node may appear only once in the roles request")
        targets = {target.node_id: target for target in await self._targets()}
        changed: list[NodeTarget] = []
        for update in updates:
            target = targets.get(update.node_id)
            if target is None:
                raise NotFound(f"Node {update.node_id} does not exist")
            record = await self._record(target)
            config = self._config_for(record).model_copy(update={"description": update.description})
            self._configs[update.node_id] = config
            await self._save(record.model_copy(update={"role": update.role}))
            changed.append(target)
        return await self._views(changed, probe=True)

    async def rescan(self) -> list[NodeConfigurationResponse]:
        """Probe the Node Agent addresses known to this Core."""
        targets = await self._targets()
        statuses = await self._state_map()

        async def probe(target: NodeTarget) -> None:
            if statuses.get(target.node_id) is NodeState.RECORDING:
                return
            try:
                await self._client.describe(target)
            except NodeCommandError:
                pass

        await asyncio.gather(*(probe(target) for target in targets))
        return await self._views(targets, probe=True)

    async def _targets(self) -> list[NodeTarget]:
        return await self._directory.configured_nodes()

    async def _target(self, node_id: str) -> NodeTarget:
        for target in await self._targets():
            if target.node_id == node_id:
                return target
        raise NotFound(f"Node {node_id} does not exist")

    async def _record(self, target: NodeTarget) -> NodeConfigurationRecord:
        saved = await self._repository.get(target.node_id)
        if saved:
            return saved
        return NodeConfigurationRecord(
            node_id=target.node_id, address=target.address,
        )

    def _config_for(self, record: NodeConfigurationRecord) -> NodeConfig:
        return self._configs.get(record.node_id) or NodeConfig(
            name=record.node_id,
            setup=NodeSetup(
                node_name=record.node_id,
                max_capture_size_bytes=268_435_456,
                dma_buffer_size_bytes=524_288,
                dma_periods=4,
            ),
        )

    async def _save(self, record: NodeConfigurationRecord) -> None:
        if await self._repository.get(record.node_id):
            await self._repository.save(record)
        else:
            await self._repository.create(record)

    async def _deliver(self, target: NodeTarget, config: NodeConfig) -> NodeDelivery:
        try:
            await self._client.put_config(target, config.node_agent_payload())
        except NodeCommandRefused as exc:
            raise NodeCommandFailed(
                f"Node {target.node_id} refused its configuration.", "config",
                [NodeResult(target.node_id, False, str(exc)).to_dict()],
            ) from exc
        except NodeCommandError as exc:
            return NodeDelivery(node_id=target.node_id, ok=False, error=f"Node unreachable: {exc}")
        return NodeDelivery(node_id=target.node_id, ok=True)

    async def _state_map(self) -> dict[str, NodeState]:
        return {status.node_id: status.state for status in await self._sessions.statuses()}

    async def _assert_session_stopped(self) -> None:
        if any(state is NodeState.RECORDING for state in (await self._state_map()).values()):
            raise Conflict("Stop the running session before changing node settings or configuration")

    async def _views(
        self, targets: list[NodeTarget], probe: bool
    ) -> list[NodeConfigurationResponse]:
        statuses = await self._state_map()

        async def one(target: NodeTarget) -> NodeConfigurationResponse:
            record = await self._record(target)
            info: dict[str, Any] = {}
            connection, note = "online", None
            if probe:
                try:
                    info = await self._client.describe(target)
                except NodeCommandError as exc:
                    connection, note = "unreachable", str(exc)
            state = statuses.get(target.node_id, NodeState.ONLINE).value
            return NodeConfigurationResponse(
                node_id=target.node_id, address=target.address, connection=connection,
                connection_note=note, state=state,
                port=str(info.get("port") or record.port),
                link=str(info.get("link") or record.link),
                firmware=str(info.get("firmware") or record.firmware),
                role=record.role, task=info.get("task"), config=self._config_for(record),
            )

        return list(await asyncio.gather(*(one(target) for target in targets)))
