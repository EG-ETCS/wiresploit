"""Where Node agents report their status (D-33).

``PUT /api/v1/nodes/{node_id}/status`` with ``Authorization: Bearer
<WIRESPLOIT_NODE_TOKEN>``. The agent sends it at start, on every change and
every 5 s, with its whole status (state, session_id, capture, last_error,
address, sent_at, reason). A wrong or missing token gets 401, which makes the
agent stop sending.

The first report from a Node adds it to this Core under its node_id (its
NODE_NAME), reached at the ``address`` in the body; a later report with a new
address moves it (D-37). A Node listed in WIRESPLOIT_NODES may leave the
address out. A body for another node_id, or a missing or bad address, gets 400.
"""
import hmac
from typing import Annotated, Any

from fastapi import APIRouter, Header, HTTPException, Path, Request

router = APIRouter(prefix="/api/v1/nodes", tags=["node"])
NodeId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_.-]{1,64}$")]


def token_matches(authorization: str, token: str | None) -> bool:
    """Whether an Authorization header carries the shared Node token. An empty
    configured token matches nothing."""
    if not token or not authorization:
        return False
    scheme, _, value = authorization.partition(" ")
    return scheme.lower() == "bearer" and hmac.compare_digest(
        value.strip().encode(), token.encode()
    )


@router.put("/{node_id}/status")
async def node_status(
    node_id: NodeId,
    status: dict[str, Any],
    request: Request,
    authorization: str = Header(default=""),
):
    if not token_matches(authorization, request.app.state.node_token):
        raise HTTPException(401, "missing or wrong Node token")
    nodes = request.app.state.node_service
    if status.get("node_id") not in (None, node_id):
        raise HTTPException(400, f"body is for {status.get('node_id')}, not {node_id}")
    announced = request.app.state.announced_nodes
    address = status.get("address")
    if address:
        try:
            announced.announce(node_id, str(address))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
    elif not announced.known(node_id) and node_id not in {
        node.node_id for node in await nodes.configured_nodes()
    }:
        raise HTTPException(400, "the first status from a Node must carry its address")
    recorded = nodes.record_status(node_id, status)
    return {
        "node_id": node_id,
        "state": recorded.state.value,
        "capabilities_rev": recorded.capabilities_rev,
    }
