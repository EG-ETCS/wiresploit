"""Where Node agents announce themselves and report their status (D-33).

``POST /api/v1/nodes/announce`` (no token): an unpaired Node says it is there,
every 5 s. Core lists it as "Not paired" for 30 s. An announce from a paired
Node means the Node was reset, so Core drops its pairing.

``PUT /api/v1/nodes/{node_id}/status`` with ``Authorization: Bearer <token>``.
The agent sends it at start, on every change and every 5 s, with its whole
status (state, session_id, capture, last_error, address, sent_at, reason).
The token is the Node's own, made when it was paired; the reply carries its
``led_color``. The shared WIRESPLOIT_NODE_TOKEN is still accepted from any
node_id, for a Node not paired (D-37); its reply has ``led_color`` null. A
wrong or missing token gets 401, which makes the agent stop sending.

A shared-token report adds the Node to this Core under its node_id (its
NODE_NAME), reached at the ``address`` in the body; a later report with a new
address moves it. A Node listed in WIRESPLOIT_NODES may leave the address out.
A paired Node's new address moves it in the pairing store. A body for another
node_id, or a missing or bad address, gets 400.
"""
import hmac
import logging
import re
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Path, Request
from pydantic import BaseModel

from app.node.client import NodeCommandError
from app.node.directory import address_problem

router = APIRouter(prefix="/api/v1/nodes", tags=["node"])
NodeId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_.-]{1,64}$")]
MAX_NAME_LENGTH = 64
log = logging.getLogger(__name__)


class Announce(BaseModel):
    node_id: str
    name: str
    address: str


def token_matches(authorization: str, token: str | None) -> bool:
    """Whether an Authorization header carries the shared Node token. An empty
    configured token matches nothing."""
    if not token or not authorization:
        return False
    scheme, _, value = authorization.partition(" ")
    return scheme.lower() == "bearer" and hmac.compare_digest(
        value.strip().encode(), token.encode()
    )


def _bearer(authorization: str) -> str:
    scheme, _, value = authorization.partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


@router.post("/announce")
async def announce_node(body: Announce, request: Request):
    """An unpaired Node says it is there. No token: it has none yet."""
    state = request.app.state
    if not re.match(r"^[A-Za-z0-9_.-]{1,64}$", body.node_id):
        raise HTTPException(400, f"node_id {body.node_id!r} may use only letters, digits, . _ and -")
    problem = address_problem(body.address)
    if problem:
        raise HTTPException(400, f"address {body.address!r}: {problem}")
    if not body.name.strip():
        raise HTTPException(400, "name must not be empty")
    if len(body.name) > MAX_NAME_LENGTH:
        raise HTTPException(400, f"name must have at most {MAX_NAME_LENGTH} characters")
    # A paired Node that announces was reset: it no longer holds its token.
    state.pairing_store.remove(body.node_id)
    state.unpaired_nodes.announce(body.node_id, body.name, body.address.rstrip("/"))
    return {"core_id": state.core_id, "paired": False}


@router.put("/{node_id}/status")
async def node_status(
    node_id: NodeId,
    status: dict[str, Any],
    request: Request,
    background_tasks: BackgroundTasks,
    authorization: str = Header(default=""),
):
    state = request.app.state
    store = state.pairing_store
    token = _bearer(authorization)
    owner = store.by_token(token) if token else None
    if owner is not None and owner.node_id != node_id:
        raise HTTPException(401, "missing or wrong Node token")
    if owner is None and not token_matches(authorization, state.node_token):
        raise HTTPException(401, "missing or wrong Node token")
    if owner is None and store.get(node_id) is not None:
        # A paired Node must use its own token, not the shared one.
        raise HTTPException(401, "missing or wrong Node token")
    nodes = state.node_service
    if status.get("node_id") not in (None, node_id):
        raise HTTPException(400, f"body is for {status.get('node_id')}, not {node_id}")
    address = status.get("address")
    if owner is not None:
        if address:
            problem = address_problem(str(address))
            if problem:
                raise HTTPException(400, f"address {address!r}: {problem}")
        try:
            store.touch(node_id, str(address).rstrip("/") if address else None)
        except OSError as error:
            log.warning("could not save the pairing file after a status from %s: %s", node_id, error)
        led_color: str | None = owner.led_color
    else:
        announced = state.announced_nodes
        if address:
            try:
                announced.announce(node_id, str(address))
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
        elif not announced.known(node_id) and node_id not in {
            node.node_id for node in await nodes.configured_nodes()
        }:
            raise HTTPException(400, "the first status from a Node must carry its address")
        led_color = None
    recorded = nodes.record_status(node_id, status)
    recovery_session = nodes.recovery_session(node_id)
    if recovery_session:
        background_tasks.add_task(
            _close_recovered_session, nodes, node_id, recovery_session
        )
    return {
        "node_id": node_id,
        "state": recorded.state.value,
        "capabilities_rev": recorded.capabilities_rev,
        "led_color": led_color,
    }


async def _close_recovered_session(nodes, node_id: str, session_id: str) -> None:
    """Finish recovery outside the heartbeat request so its short timeout is met."""
    try:
        await nodes.close_recovered_session(node_id, session_id)
    except NodeCommandError as error:
        log.warning(
            "could not close recovered session %s on %s: %s", session_id, node_id, error
        )
    else:
        nodes.confirm_recovery_closed(node_id)
