"""Node Client (Integration layer): the only code that calls a Node agent over HTTP.

Plain REST, Core -> Node, under ``/api/v1`` with ``Authorization: Bearer
<WIRESPLOIT_NODE_TOKEN>`` (D-33). Fluent Bit is not involved: it only carries
events in the other direction. Any 2xx answer means the Node accepted the
order; anything else, or no answer within the timeout, is a NodeCommandError
carrying a message the analyst can read.

Two JSON objects go to each Node (D-33, D-34):

- the common session config, the same for every Node, when the session is
  set up (``POST /api/v1/sessions``): session name, analyst and DUT;
- the Node's own capture config at Start
  (``POST /api/v1/sessions/{id}/capture/start``): its channels and buses.

Stop is ``capture/stop`` then ``close``; undoing a failed Start only stops
Capture, so the session stays open on the Node.
"""
from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from app.models.node import NodeTarget

API = "/api/v1"

log = logging.getLogger(__name__)


class NodeCommandError(Exception):
    pass


class NodeCommandRefused(NodeCommandError):
    """The Node was reached and returned a non-success HTTP response."""

    def __init__(self, message: str, status: int, body: dict[str, Any]):
        super().__init__(message)
        self.status = status
        self.body = body


class NodeClient:
    def __init__(
        self,
        timeout_s: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
        token: str | None = None,
    ):
        # A capture stop waits for pi5la to exit (up to 10 s on the Node).
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_s, read=max(timeout_s, 15.0)), transport=transport
        )
        self._token = token

    async def close(self) -> None:
        await self._client.aclose()

    async def open_session(self, node: NodeTarget, session_id: str, config: dict[str, Any]) -> None:
        """Send the common session config. A session the Node still holds from
        an earlier setup that never started is closed first."""
        body = {"session_id": session_id, "config": config}
        try:
            await self._send(node, "POST", f"{API}/sessions", body)
        except NodeCommandRefused as exc:
            other = exc.body.get("session_id") if exc.status == 409 else None
            if not other or other == session_id or exc.body.get("state") == "Running":
                raise
            await self._send(node, "POST", f"{API}/sessions/{other}/close", None)
            await self._send(node, "POST", f"{API}/sessions", body)

    async def start_capture(self, node: NodeTarget, session_id: str, capture: dict[str, Any]) -> None:
        """Send the Node's own capture config and start Capture."""
        await self._send(node, "POST", f"{API}/sessions/{session_id}/capture/start", capture)

    async def stop_capture(self, node: NodeTarget, session_id: str, close: bool = True) -> None:
        """Stop Capture, then close the session unless it is to stay open."""
        await self._send(node, "POST", f"{API}/sessions/{session_id}/capture/stop", None)
        if close:
            await self._send(node, "POST", f"{API}/sessions/{session_id}/close", None)

    async def close_session(self, node: NodeTarget, session_id: str) -> None:
        """Stop Capture and close this Node session, including on recovery."""
        await self._send(node, "POST", f"{API}/sessions/{session_id}/close", None)

    async def describe(self, node: NodeTarget) -> dict[str, Any]:
        """Read the Node's identity and state (``GET /api/v1/node``)."""
        response = await self._send(node, "GET", f"{API}/node", None)
        try:
            data = response.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    async def pair(
        self, address: str, code: str, token: str, core_id: str, led_color: str
    ) -> None:
        """Give an unpaired Node its token and colour (``POST /api/v1/pair``).

        Raises NodeCommandRefused with the Node's status when it refuses: 403
        for a wrong code, 409 when it is already paired.
        """
        body = {"code": code, "token": token, "core_id": core_id, "led_color": led_color}
        await self._send(NodeTarget("", address), "POST", f"{API}/pair", body, shared=False)

    async def identify(self, address: str, color: str, seconds: int, token: str | None) -> None:
        """Light the Node's LED in ``color`` for ``seconds`` (``POST /api/v1/identify``)."""
        await self._send(
            NodeTarget("", address, token),
            "POST",
            f"{API}/identify",
            {"color": color, "seconds": seconds},
            shared=False,
        )

    async def unpair(self, node: NodeTarget) -> None:
        """Tell a paired Node to forget Core (``DELETE /api/v1/pairing``)."""
        await self._send(node, "DELETE", f"{API}/pairing", None, shared=False)

    def _headers_for(self, node: NodeTarget, shared: bool = True) -> dict[str, str]:
        """The Node's own token when it has one, otherwise the shared token.

        Pairing calls pass ``shared=False``: an unpaired Node gets no token.
        """
        token = node.token or (self._token if shared else None)
        return {"Authorization": f"Bearer {token}"} if token else {}

    async def _send(
        self,
        node: NodeTarget,
        method: str,
        path: str,
        body: dict[str, Any] | None,
        shared: bool = True,
    ) -> httpx.Response:
        started = time.perf_counter()
        try:
            response = await self._client.request(
                method, node.address + path, json=body, headers=self._headers_for(node, shared)
            )
        except httpx.TimeoutException as exc:
            _log_request(node, method, path, started, "timeout")
            raise NodeCommandError("did not answer in time") from exc
        except httpx.HTTPError as exc:
            _log_request(node, method, path, started, type(exc).__name__)
            raise NodeCommandError(f"unreachable ({type(exc).__name__})") from exc
        except (httpx.InvalidURL, ValueError) as exc:
            # A bad address must fail this node only, never the whole request.
            raise NodeCommandError(f"bad node address {node.address!r}") from exc
        _log_request(node, method, path, started, f"HTTP {response.status_code}")
        if not response.is_success:
            data = _json(response)
            raise NodeCommandRefused(
                f"refused: HTTP {response.status_code} {_reason(response, data)}".rstrip(),
                response.status_code,
                data,
            )
        return response


def _log_request(node: NodeTarget, method: str, path: str, started: float, outcome: str) -> None:
    """Log how long one request to a Node took: orders at INFO, reads at DEBUG.

    The time includes opening a new connection when the old one was closed,
    so a slow network shows up here and not in the Node's own timing.
    """
    level = logging.DEBUG if method == "GET" else logging.INFO
    elapsed_ms = (time.perf_counter() - started) * 1000
    log.log(
        level,
        "node_request node_id=%s %s %s %s in %.0f ms",
        node.node_id, method, path, outcome, elapsed_ms,
    )


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _reason(response: httpx.Response, data: dict[str, Any]) -> str:
    """The Node's own explanation: D-33's {"error", "detail", "field"}, or FastAPI's {"detail"}."""
    if not data:
        return response.text[:200]
    reason = data.get("detail") or data.get("error") or ""
    if not isinstance(reason, str):
        reason = str(reason)[:200]
    field = data.get("field")
    if field and field not in reason:
        reason = f"{reason} (field {field})"
    return reason
