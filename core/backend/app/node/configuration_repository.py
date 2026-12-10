
from __future__ import annotations

from typing import Any, Protocol

from pydantic import ValidationError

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


def from_document(source: dict[str, Any]) -> NodeConfigurationRecord | None:
    """The record in a stored document, or None if it lacks what Core needs.

    Reads both layouts: the current one (values inside ``config``) and the
    flat one written earlier (values at the top level). A document without a
    usable node_id or address, such as one another program wrote to this
    shared index, is skipped: Core then treats that Node as having no saved
    record, the same as a Node it has never seen.
    """
    config = source.get("config")
    flat = {key: source[key] for key in _CONFIG_KEYS if key in source}
    values = {**flat, **(config if isinstance(config, dict) else {})}
    try:
        return NodeConfigurationRecord.model_validate({"node_id": source.get("node_id"), **values})
    except ValidationError:
        return None


class NodeConfigurationRepository(Protocol):
    async def create(self, record: NodeConfigurationRecord) -> bool: ...
    async def save(self, record: NodeConfigurationRecord) -> None: ...
    async def get(self, node_id: str) -> NodeConfigurationRecord | None: ...
    async def list_all(self) -> list[NodeConfigurationRecord]: ...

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
