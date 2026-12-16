"""Pair, identify and forget a Node (spec: Node pairing).

These routes are for the web application, which reaches the Backend without
``/api`` (the proxy strips it), so they sit at ``/nodes`` like the other
web-application routes. Include this router before the configuration router:
``GET /nodes/unpaired`` must win over ``GET /nodes/{node_id}``.

``GET /nodes/unpaired``: the Nodes that announced in the last 30 s and are not
paired.

``POST /nodes/{node_id}/pair`` with ``{"code"}``: Core makes the token
and LED colour, sends them to the unpaired Node with the sticker code, and
saves the record only when the Node answers 200. 403 means the Node said the
code is wrong, 409 that it is already paired, 404 that Core has no such
unpaired Node, 502 that the Node did not answer or refused another way.

``POST /nodes/{node_id}/identify`` lights the Node's LED for 5 s: in
this Core's next free colour for an unpaired Node, in its own colour for a
paired one.

``DELETE /nodes/{node_id}/pairing`` tells the Node to forget Core and
removes the record even when the Node cannot be reached; the reply says
whether it was.
"""

import logging
import secrets
from dataclasses import asdict
from typing import Annotated

import httpx
from fastapi import APIRouter, HTTPException, Path, Request
from pydantic import BaseModel

from app.models.node import NodeTarget
from app.node.client import NodeCommandError, NodeCommandRefused
from app.node.pairing_store import pick_color

router = APIRouter(prefix="/nodes", tags=["node"])
NodeId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_.-]{1,64}$")]
IDENTIFY_SECONDS = 5
log = logging.getLogger(__name__)


class PairRequest(BaseModel):
    code: str


@router.get("/unpaired")
async def list_unpaired(request: Request):
    """The Nodes that announced in the last 30 s and are not paired."""
    return {"nodes": request.app.state.unpaired_nodes.list()}


@router.post("/{node_id}/pair")
async def pair_node(node_id: NodeId, body: PairRequest, request: Request):
    """Pair an unpaired Node with the sticker code."""
    state = request.app.state
    store = state.pairing_store
    if store.get(node_id) is not None:
        raise HTTPException(409, f"Node {node_id} is already paired")
    entry = state.unpaired_nodes.get(node_id)
    if entry is None:
        raise HTTPException(404, f"Node {node_id} is not in the Not paired list")
    token = secrets.token_urlsafe(32)
    color = pick_color(store.all())
    try:
        await state.node_client.pair(
            entry["address"], body.code, token, state.core_id, color
        )
    except NodeCommandRefused as error:
        if error.status in (403, 409):
            raise HTTPException(error.status, str(error)) from None
        raise HTTPException(502, f"Node {node_id} {error}") from None
    except NodeCommandError as error:
        raise HTTPException(502, f"Node {node_id} {error}") from None
    except httpx.HTTPError as error:  # a transport error the client did not wrap
        raise HTTPException(
            502, f"Node {node_id} unreachable ({type(error).__name__})"
        ) from None
    try:
        paired = store.add(
            node_id, entry["name"], entry["address"], token=token, led_color=color
        )
    except OSError as error:
        log.error("could not save the pairing file for %s: %s", node_id, error)
        raise HTTPException(500, "could not save the pairing file") from None
    state.unpaired_nodes.remove(node_id)
    result = asdict(paired)
    del result["token"]
    return result


@router.post("/{node_id}/identify")
async def identify_node(node_id: NodeId, request: Request):
    """Light the Node's LED for 5 s."""
    state = request.app.state
    store = state.pairing_store
    paired = store.get(node_id)
    if paired is not None:
        address, color, token = paired.address, paired.led_color, paired.token
    else:
        entry = state.unpaired_nodes.get(node_id)
        if entry is None:
            raise HTTPException(404, f"Node {node_id} is not known to this Core")
        address, color, token = entry["address"], pick_color(store.all()), None
    try:
        await state.node_client.identify(address, color, IDENTIFY_SECONDS, token)
    except NodeCommandError as error:
        raise HTTPException(502, f"Node {node_id} {error}") from None
    except httpx.HTTPError as error:
        raise HTTPException(
            502, f"Node {node_id} unreachable ({type(error).__name__})"
        ) from None
    return {"node_id": node_id, "color": color, "seconds": IDENTIFY_SECONDS}


@router.delete("/{node_id}/pairing")
async def forget_node(node_id: NodeId, request: Request):
    """Unpair a Node. The record goes even when the Node cannot be reached."""
    state = request.app.state
    paired = state.pairing_store.get(node_id)
    if paired is None:
        raise HTTPException(404, f"Node {node_id} is not paired")
    reached = True
    try:
        await state.node_client.unpair(
            NodeTarget(node_id, paired.address, paired.token)
        )
    except (NodeCommandError, httpx.HTTPError) as error:
        log.warning("Node %s did not confirm unpairing: %s", node_id, error)
        reached = False
    try:
        state.pairing_store.remove(node_id)
    except OSError as error:
        log.error("could not save the pairing file for %s: %s", node_id, error)
        raise HTTPException(500, "could not save the pairing file") from None
    return {"node_reached": reached}
