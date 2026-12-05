"""Node Client (Integration layer): the only code that calls a Node Agent over HTTP.

Plain REST, Core -> Node. Fluent Bit is not involved (it only carries
events in the other direction). Any 2xx answer means the node accepted the
command; anything else, or no answer within the timeout, is a
NodeCommandError carrying a message the analyst can read.
"""
from __future__ import annotations

from typing import Any

import httpx

from app.models.node import NodeTarget


class NodeCommandError(Exception):
    pass


class NodeClient:
    def __init__(self, timeout_s: float = 5.0, transport: httpx.AsyncBaseTransport | None = None):
        self._client = httpx.AsyncClient(timeout=timeout_s, transport=transport)

    async def close(self) -> None:
        await self._client.aclose()

    async def put_session(self, node: NodeTarget, body: dict[str, Any]) -> None:
        """Send the session + DUT info (JSON 2)."""
        await self._send(node, "PUT", "/session", body)

    async def start(self, node: NodeTarget, body: dict[str, Any]) -> None:
        await self._send(node, "POST", "/start", body)

    async def stop(self, node: NodeTarget, body: dict[str, Any]) -> None:
        await self._send(node, "POST", "/stop", body)

    async def _send(self, node: NodeTarget, method: str, path: str, body: dict[str, Any]) -> None:
        try:
            response = await self._client.request(method, node.address + path, json=body)
        except httpx.TimeoutException as exc:
            raise NodeCommandError("did not answer in time") from exc
        except httpx.HTTPError as exc:
            raise NodeCommandError(f"unreachable ({type(exc).__name__})") from exc
        except (httpx.InvalidURL, ValueError) as exc:
            # A bad address must fail this node only, never the whole request.
            raise NodeCommandError(f"bad node address {node.address!r}") from exc
        if not response.is_success:
            raise NodeCommandError(f"refused: HTTP {response.status_code} {_reason(response)}".rstrip())


def _reason(response: httpx.Response) -> str:
    """The node's own explanation, if it sent one ({"detail": ...} or {"error": ...})."""
    try:
        data = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(data, dict):
        reason = data.get("detail") or data.get("error") or ""
        return reason if isinstance(reason, str) else str(reason)[:200]
    return ""
