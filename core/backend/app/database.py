"""Database: thin Elasticsearch client over its REST API (httpx, no extra library).

Shared by every module that stores data; each module's repository uses it.

Only what the repositories need: make sure an index exists, create / replace /
get / delete one document, search (whole result, page by page, aggregations),
count, and delete by query. Every network or unexpected-status problem
becomes StorageUnavailable, so the API answers 503 instead of crashing.

Indexes are created lazily, on first use, not at startup: if Elasticsearch is
down when the Core starts, the live timeline still runs and only the session
and DUT endpoints answer 503 until it is back.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.errors import StorageUnavailable

# Deleting a long session's events can take longer than one ordinary request.
DELETE_TIMEOUT_S = 120.0


class ElasticsearchStore:
    def __init__(
        self,
        base_url: str,
        user: str | None = None,
        password: str | None = None,
        timeout_s: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
        api_key: str | None = None,
    ):
        # An API key wins over user/password; with neither, no login is sent.
        headers = {"Authorization": f"ApiKey {api_key}"} if api_key else {}
        auth = (user, password) if user and password and not api_key else None
        self._client = httpx.AsyncClient(
            base_url=base_url, auth=auth, headers=headers, timeout=timeout_s, transport=transport
        )
        self._ready_indexes: set[str] = set()
        self._index_lock = asyncio.Lock()

    async def close(self) -> None:
        await self._client.aclose()

    async def ensure_index(self, index: str, mappings: dict[str, Any]) -> None:
        if index in self._ready_indexes:
            return
        async with self._index_lock:
            if index in self._ready_indexes:
                return
            response = await self._request("PUT", f"/{index}", json={"mappings": mappings})
            already_exists = (
                response.status_code == 400
                and "resource_already_exists_exception" in response.text
            )
            if response.status_code != 200 and not already_exists:
                raise _unexpected(response, f"create index {index}")
            self._ready_indexes.add(index)

    async def create(self, index: str, doc_id: str, document: dict[str, Any]) -> bool:
        """Store a new document. False if that id already exists (nothing written)."""
        response = await self._request(
            "PUT", f"/{index}/_create/{doc_id}", params={"refresh": "wait_for"}, json=document
        )
        if response.status_code == 409:
            return False
        if response.status_code != 201:
            raise _unexpected(response, f"create {index}/{doc_id}")
        return True

    async def put(self, index: str, doc_id: str, document: dict[str, Any]) -> None:
        """Create or fully replace a document."""
        response = await self._request(
            "PUT", f"/{index}/_doc/{doc_id}", params={"refresh": "wait_for"}, json=document
        )
        if response.status_code not in (200, 201):
            raise _unexpected(response, f"save {index}/{doc_id}")

    async def get(self, index: str, doc_id: str) -> dict[str, Any] | None:
        response = await self._request("GET", f"/{index}/_doc/{doc_id}")
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise _unexpected(response, f"read {index}/{doc_id}")
        return response.json()["_source"]

    async def search(
        self,
        index: str,
        query: dict[str, Any],
        sort: list[dict[str, Any]] | None,
        size: int,
    ) -> list[dict[str, Any]]:
        body: dict[str, Any] = {"query": query, "size": size}
        if sort:
            body["sort"] = sort
        response = await self._request("POST", f"/{index}/_search", json=body)
        if response.status_code != 200:
            raise _unexpected(response, f"search {index}")
        return [hit["_source"] for hit in response.json()["hits"]["hits"]]

    async def scan(
        self,
        index: str,
        query: dict[str, Any],
        sort: list[dict[str, Any]],
        limit: int,
        page_size: int = 5_000,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Every matching document in sort order, up to limit, read page by page
        (a point in time + search_after, so no page is skipped or repeated).
        Returns (sources, truncated); ([], False) if the index does not exist."""
        response = await self._request("POST", f"/{index}/_pit", params={"keep_alive": "1m"})
        if response.status_code == 404:
            return [], False
        if response.status_code != 200:
            raise _unexpected(response, f"read {index}")
        pit_id = response.json()["id"]
        sources: list[dict[str, Any]] = []
        search_after: list[Any] | None = None
        try:
            while len(sources) <= limit:          # one past the limit tells if there is more
                size = min(page_size, limit + 1 - len(sources))
                body: dict[str, Any] = {
                    "query": query, "sort": sort, "size": size, "track_total_hits": False,
                    "pit": {"id": pit_id, "keep_alive": "1m"},
                }
                if search_after is not None:
                    body["search_after"] = search_after
                response = await self._request("POST", "/_search", json=body)
                if response.status_code != 200:
                    raise _unexpected(response, f"read {index}")
                data = response.json()
                pit_id = data.get("pit_id", pit_id)
                hits = data["hits"]["hits"]
                sources.extend(hit["_source"] for hit in hits)
                if len(hits) < size:
                    break
                search_after = hits[-1]["sort"]
        finally:
            try:
                await self._request("DELETE", "/_pit", json={"id": pit_id})
            except StorageUnavailable:
                pass    # it expires by itself after keep_alive
        return sources[:limit], len(sources) > limit

    async def scan_all(
        self,
        index: str,
        query: dict[str, Any],
        sort: list[dict[str, Any]],
        page_size: int = 5_000,
        source_includes: list[str] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield every matching source in sort order using point-in-time pages."""
        response = await self._request("POST", f"/{index}/_pit", params={"keep_alive": "1m"})
        if response.status_code == 404:
            return
        if response.status_code != 200:
            raise _unexpected(response, f"read {index}")
        pit_id = response.json()["id"]
        search_after: list[Any] | None = None
        try:
            while True:
                body: dict[str, Any] = {
                    "query": query,
                    "sort": sort,
                    "size": page_size,
                    "track_total_hits": False,
                    "pit": {"id": pit_id, "keep_alive": "1m"},
                }
                if search_after is not None:
                    body["search_after"] = search_after
                if source_includes is not None:
                    body["_source"] = source_includes
                response = await self._request("POST", "/_search", json=body)
                if response.status_code != 200:
                    raise _unexpected(response, f"read {index}")
                data = response.json()
                pit_id = data.get("pit_id", pit_id)
                hits = data["hits"]["hits"]
                for hit in hits:
                    yield hit["_source"]
                if len(hits) < page_size:
                    break
                search_after = hits[-1]["sort"]
        finally:
            try:
                await self._request("DELETE", "/_pit", json={"id": pit_id})
            except StorageUnavailable:
                pass

    async def search_hits(
        self,
        index: str,
        query: dict[str, Any],
        sort: list[dict[str, Any]],
        size: int,
        search_after: list[Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Search one page of hits, continuing after a sort position.

        Args:
            index: The index to search.
            query: The Elasticsearch query.
            sort: The sort, which must give every document one position.
            size: The most hits to return.
            search_after: The sort position to continue after; None from the start.

        Returns:
            Hits, each with "_source" and "sort"; [] if the index does not exist.

        Raises:
            StorageUnavailable: If Elasticsearch cannot answer.
        """
        body: dict[str, Any] = {
            "query": query,
            "sort": sort,
            "size": size,
            "track_total_hits": False,
        }
        if search_after is not None:
            body["search_after"] = search_after
        response = await self._request("POST", f"/{index}/_search", json=body)
        if response.status_code == httpx.codes.NOT_FOUND:
            return []
        if response.status_code != httpx.codes.OK:
            raise _unexpected(response, f"read {index}")
        return response.json()["hits"]["hits"]

    async def aggregate(
        self, index: str, query: dict[str, Any], aggs: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Run aggregations over the matching documents.

        Args:
            index: The index to search.
            query: Which documents to aggregate.
            aggs: The aggregations, as Elasticsearch takes them.

        Returns:
            The aggregation results; None if the index does not exist.

        Raises:
            StorageUnavailable: If Elasticsearch cannot answer.
        """
        body = {"query": query, "aggs": aggs, "size": 0, "track_total_hits": False}
        response = await self._request("POST", f"/{index}/_search", json=body)
        if response.status_code == httpx.codes.NOT_FOUND:
            return None
        if response.status_code != httpx.codes.OK:
            raise _unexpected(response, f"read {index}")
        return response.json().get("aggregations", {})

    async def delete(self, index: str, doc_id: str) -> bool:
        """Delete one document and wait until searches no longer see it.

        Args:
            index: The index holding it.
            doc_id: The document ID.

        Returns:
            False if it was not there.

        Raises:
            StorageUnavailable: If Elasticsearch cannot answer.
        """
        response = await self._request(
            "DELETE", f"/{index}/_doc/{doc_id}", params={"refresh": "wait_for"}
        )
        if response.status_code == httpx.codes.NOT_FOUND:
            return False
        if response.status_code != httpx.codes.OK:
            raise _unexpected(response, f"delete {index}/{doc_id}")
        return True

    async def delete_by_query(
        self, index: str, query: dict[str, Any], timeout_s: float = DELETE_TIMEOUT_S
    ) -> int:
        """Delete every matching document.

        Args:
            index: The index to delete from.
            query: Which documents to delete.
            timeout_s: How long to wait; a long session takes longer than one
                ordinary request.

        Returns:
            How many were deleted; 0 if the index does not exist.

        Raises:
            StorageUnavailable: If Elasticsearch cannot answer, or any
                document could not be deleted (the caller can try again).
        """
        response = await self._request(
            "POST",
            f"/{index}/_delete_by_query",
            params={"refresh": "true", "conflicts": "proceed"},
            json={"query": query},
            timeout=timeout_s,
        )
        if response.status_code == httpx.codes.NOT_FOUND:
            return 0
        if response.status_code != httpx.codes.OK:
            raise _unexpected(response, f"delete from {index}")
        data = response.json()
        if data.get("failures") or data.get("timed_out"):
            raise StorageUnavailable(
                f"Elasticsearch deleted {data.get('deleted', 0)} documents from {index} "
                "but not all of them; try again"
            )
        return int(data.get("deleted", 0))

    async def count(self, index: str, query: dict[str, Any]) -> int:
        """How many documents match. 0 if the index does not exist yet."""
        response = await self._request("POST", f"/{index}/_count", json={"query": query})
        if response.status_code == 404:
            return 0
        if response.status_code != 200:
            raise _unexpected(response, f"count {index}")
        return int(response.json()["count"])

    async def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        try:
            return await self._client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise StorageUnavailable(
                f"Elasticsearch is unreachable ({type(exc).__name__})"
            ) from exc


def _unexpected(response: httpx.Response, action: str) -> StorageUnavailable:
    if response.status_code in (401, 403):
        return StorageUnavailable(
            f"Elasticsearch refused the login (HTTP {response.status_code}) to {action}: "
            "check ES_API_KEY (or ES_USER / ES_PASS) and its index privileges"
        )
    return StorageUnavailable(
        f"Elasticsearch could not {action}: HTTP {response.status_code} {response.text[:200]}"
    )
