"""Node records fit the team's existing wiresploit-node index (strict mapping)."""
import asyncio
from typing import cast

from app.database import ElasticsearchStore
from app.models.node_configuration import (
    NODE_INDEX,
    NODE_MAPPINGS,
    NodeConfigurationRecord,
    NodeRole,
)
from app.node.configuration_repository import (
    ElasticsearchNodeConfigurationRepository,
    from_document,
    to_document,
)

# The index as it exists on the team's Elasticsearch: these fields and no others.
EXISTING_FIELDS = {"node_id", "color", "config", "description", "dut_id", "keep_alive", "session_id", "status"}


class StrictStore:
    """Stands in for ElasticsearchStore and refuses unknown top-level fields,
    as Elasticsearch does with "dynamic": "strict"."""

    def __init__(self):
        self.docs = {}

    async def ensure_index(self, index, mappings):
        assert index == NODE_INDEX

    def _check(self, document):
        unknown = set(document) - EXISTING_FIELDS
        if unknown:
            raise RuntimeError(f"strict_dynamic_mapping_exception: {sorted(unknown)}")

    async def create(self, index, doc_id, document):
        self._check(document)
        if doc_id in self.docs:
            return False
        self.docs[doc_id] = document
        return True

    async def put(self, index, doc_id, document):
        self._check(document)
        self.docs[doc_id] = document

    async def get(self, index, doc_id):
        return self.docs.get(doc_id)

    async def search(self, index, query, sort, size):
        return list(self.docs.values())


def record(**changes):
    values = {"node_id": "repi", "address": "http://10.0.0.11:8701", "port": "8701",
              "link": "eth0", "firmware": "0.2.0", "role": NodeRole.CAPTURE}
    return NodeConfigurationRecord(**{**values, **changes})


def test_core_mapping_is_the_existing_index():
    assert set(NODE_MAPPINGS["properties"]) == EXISTING_FIELDS
    assert NODE_MAPPINGS["dynamic"] == "strict"


def test_documents_use_only_existing_fields_and_read_back():
    document = to_document(record())
    assert set(document) == {"node_id", "config"}
    assert document["config"]["role"] == "capture"
    assert from_document(document) == record()


def test_repository_saves_and_reads_through_a_strict_index():
    store = StrictStore()
    repository = ElasticsearchNodeConfigurationRepository(cast(ElasticsearchStore, store))

    async def run():
        assert await repository.create(record()) is True
        await repository.save(record(role=NodeRole.SNAPSHOT, address="http://10.0.0.12:8701"))
        saved = await repository.get("repi")
        listed = await repository.list_all()
        return saved, listed

    saved, listed = asyncio.run(run())
    assert saved is not None
    assert saved.role is NodeRole.SNAPSHOT and saved.address == "http://10.0.0.12:8701"
    assert [item.node_id for item in listed] == ["repi"]


def test_reads_the_flat_layout_written_earlier():
    # As stored on the team's Elasticsearch before records moved into "config".
    flat = {"node_id": "repi", "address": "http://repi:8701", "port": "", "link": "",
            "firmware": "", "role": "capture"}
    loaded = from_document(flat)
    assert loaded is not None
    assert loaded.address == "http://repi:8701" and loaded.role is NodeRole.CAPTURE


def test_a_document_without_an_address_is_skipped_not_an_error():
    assert from_document({"node_id": "repi"}) is None
    assert from_document({"node_id": "repi", "status": "online", "keep_alive": 5}) is None

    store = StrictStore()
    store.docs["repi"] = {"node_id": "repi"}
    repository = ElasticsearchNodeConfigurationRepository(cast(ElasticsearchStore, store))

    async def run():
        return await repository.get("repi"), await repository.list_all()

    assert asyncio.run(run()) == (None, [])
