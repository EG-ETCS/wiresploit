"""Elasticsearch persistence for node identity, role and display metadata.

The wiresploit-node index has a strict mapping owned by the team
(NODE_MAPPINGS). A record is stored as ``{"node_id", "config": {address,
port, link, firmware, role}}`` so it uses only fields that index has.
"""
from __future__ import annotations

from typing import Any, Protocol

from app.database import ElasticsearchStore
from app.models.node import NodeTarget
from app.models.node_configuration import (
    NODE_INDEX,
    NODE_MAPPINGS,
    NodeConfigurationRecord,
)

_CONFIG_KEYS = ("address", "port", "link", "firmware", "role")


def to_document(record: NodeConfigurationRecord) -> dict[str, Any]:
    """The Elasticsearch document for a record, using only NODE_MAPPINGS fields."""
    values = record.model_dump(mode="json")
    return {"node_id": values["node_id"], "config": {key: values[key] for key in _CONFIG_KEYS}}


def from_document(source: dict[str, Any]) -> NodeConfigurationRecord:
    """The record stored by ``to_document``."""
    return NodeConfigurationRecord.model_validate(
        {"node_id": source["node_id"], **(source.get("config") or {})}
    )


class NodeConfigurationRepository(Protocol):
    async def create(self, record: NodeConfigurationRecord) -> bool: ...
    async def save(self, record: NodeConfigurationRecord) -> None: ...
    async def get(self, node_id: str) -> NodeConfigurationRecord | None: ...
    async def list_all(self) -> list[NodeConfigurationRecord]: ...


class ElasticsearchNodeConfigurationRepository:
    def __init__(self, store: ElasticsearchStore):
        self._store = store

    async def create(self, record: NodeConfigurationRecord) -> bool:
        await self._store.ensure_index(NODE_INDEX, NODE_MAPPINGS)
        return await self._store.create(NODE_INDEX, record.node_id, to_document(record))

    async def save(self, record: NodeConfigurationRecord) -> None:
        await self._store.ensure_index(NODE_INDEX, NODE_MAPPINGS)
        await self._store.put(NODE_INDEX, record.node_id, to_document(record))

    async def get(self, node_id: str) -> NodeConfigurationRecord | None:
        await self._store.ensure_index(NODE_INDEX, NODE_MAPPINGS)
        source = await self._store.get(NODE_INDEX, node_id)
        return from_document(source) if source else None

    async def list_all(self) -> list[NodeConfigurationRecord]:
        await self._store.ensure_index(NODE_INDEX, NODE_MAPPINGS)
        sources = await self._store.search(NODE_INDEX, {"match_all": {}}, None, 1000)
        return [from_document(source) for source in sources]

    async def configured_nodes(self) -> list[NodeTarget]:
        return [NodeTarget(item.node_id, item.address) for item in await self.list_all()]


class InMemoryNodeConfigurationRepository:
    """Node identity and role kept in memory: for tests and the dev run
    (tools/dev_with_agents.py), when there is no Elasticsearch."""

    def __init__(self):
        self._records: dict[str, NodeConfigurationRecord] = {}

    async def create(self, record: NodeConfigurationRecord) -> bool:
        if record.node_id in self._records:
            return False
        self._records[record.node_id] = record
        return True

    async def save(self, record: NodeConfigurationRecord) -> None:
        self._records[record.node_id] = record

    async def get(self, node_id: str) -> NodeConfigurationRecord | None:
        return self._records.get(node_id)

    async def list_all(self) -> list[NodeConfigurationRecord]:
        return list(self._records.values())

    async def configured_nodes(self) -> list[NodeTarget]:
        return [NodeTarget(item.node_id, item.address) for item in self._records.values()]
