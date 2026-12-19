"""Node list, node configurations, bulk settings and role management.

Save keeps a Node's configuration in Core, checked with the same rules the
agent applies (app/models/capture.py). Nothing is sent to the Node then: its
capture config goes with Start, its common session config with the session
setup (D-33, D-34). ``capture_body`` is what NodeService sends at Start.
"""
from __future__ import annotations

import asyncio
from typing import Any

from app.errors import Conflict, Invalid, NotFound
from app.models.node import NodeResult, NodeState, NodeStatus, NodeTarget
from app.models.node_configuration import (
    ApplyAllResult, NodeConfig, NodeConfigurationRecord, NodeConfigurationResponse, NodeSetup,
    NodeDelivery, NodeRole, NodeRoleUpdate, NodeSettings, SaveNodeConfigurationResponse,
)
from app.node.client import NodeClient, NodeCommandError
from app.node.configuration_repository import NodeConfigurationRepository
from app.node.directory import NodeDirectory
from app.node.pairing_store import PairingStore
from app.node.service import NodeService
from app.models.capture import check_decoders, default_capture
from app.models.decoder_rules import node_catalog


class NodeConfigurationService:
    def __init__(
        self,
        repository: NodeConfigurationRepository,
        directory: NodeDirectory,
        client: NodeClient,
        sessions: NodeService,
        pairing_store: PairingStore | None = None,
    ):
        self._pairing_store = pairing_store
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
        config = self._checked_against_node(node_id, config)
        self._configs[node_id] = config
        node = (await self._views([target], probe=False))[0]
        node = node.model_copy(update={"config": config})
        return SaveNodeConfigurationResponse(node=node, delivery=self._stored(node_id))

    def _checked_against_node(self, node_id: str, config: NodeConfig) -> NodeConfig:
        """Check the capture's decoders against the ones this Node's sigrok
        has, and fill in their defaults (D-40). A Node that reported no
        decoders is checked by its agent at Start."""
        catalog = node_catalog(self._sessions.capabilities(node_id))
        if catalog is None:
            return config
        capture = config.capture.model_copy(deep=True)
        try:
            check_decoders(capture, catalog)
        except ValueError as error:
            raise Invalid(str(error)) from None
        return config.model_copy(update={"capture": capture})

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
            self._configs[target.node_id] = new_config
            return ApplyAllResult(node_id=target.node_id, ok=True, skipped=False, error=None)

        return list(await asyncio.gather(*(apply(target) for target in eligible)))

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
        saved = self._configs.get(record.node_id)
        if saved:
            return saved
        # A paired Node shows the NODE_NAME it announced, not its Pi serial.
        paired = self._pairing_store.get(record.node_id) if self._pairing_store else None
        name = paired.name if paired and paired.name else record.node_id
        return NodeConfig(
            name=name,
            setup=NodeSetup(
                node_name=name,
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

    def _stored(self, node_id: str) -> NodeDelivery:
        """Save keeps the config in Core; the Node gets it at Start."""
        return NodeDelivery(node_id=node_id, ok=True, error=None)

    def capture_body(self, node_id: str) -> dict[str, Any]:
        """The capture config a Node gets at Start: its saved one, or the default."""
        config = self._configs.get(node_id)
        return config.capture_body() if config else default_capture().agent_body()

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
            state = statuses.get(target.node_id, NodeState.ONLINE)
            connection, note = "online", None
            if state is NodeState.UNREACHABLE:
                connection, note = "unreachable", "No status received for 15 seconds"
            elif probe:
                try:
                    info = await self._client.describe(target)
                except NodeCommandError as exc:
                    connection, note = "unreachable", str(exc)
            paired = self._pairing_store.get(target.node_id) if self._pairing_store else None
            return NodeConfigurationResponse(
                node_id=target.node_id,
                name=paired.name if paired else None,
                led_color=paired.led_color if paired else None, address=target.address, connection=connection,
                connection_note=note, last_seen=paired.last_seen if paired else None,
                state=state.value,
                port=str(info.get("port") or record.port),
                link=str(info.get("link") or record.link),
                firmware=str(info.get("firmware") or record.firmware),
                role=record.role, task=info.get("task"), config=self._config_for(record),
                capabilities=self._sessions.capabilities(target.node_id),
                capabilities_rev=self._sessions.capabilities_rev(target.node_id),
            )

        return list(await asyncio.gather(*(one(target) for target in targets)))
