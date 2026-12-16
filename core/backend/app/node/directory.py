"""Which Nodes this Core knows, and where to reach them.

NodeDirectory is the contract the session side needs: "give me every Node".
Nodes announce themselves (D-37): each Node agent sends its status, with its
NODE_NAME and its address, to the CORE_URL in its node.conf, and
AnnouncedNodeDirectory keeps the Nodes that did. A Core therefore sees only
the Nodes pointed at it. EnvNodeDirectory reads an optional fixed list from
WIRESPLOIT_NODES, for a Node that cannot reach Core:

    WIRESPLOIT_NODES="pi-a=http://<pi-host>:8701,pi-b=http://<pi-host>:8701"
"""
from __future__ import annotations

import re
from typing import Protocol
from urllib.parse import urlparse

from app.models.node import NodeTarget
from app.node.pairing_store import PairingStore

_NODE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_HOSTNAME = re.compile(rf"^{_LABEL}(?:\.{_LABEL})*$")   # also matches IPv4 addresses


class NodeDirectory(Protocol):
    async def configured_nodes(self) -> list[NodeTarget]: ...


class AnnouncedNodeDirectory:
    """The Nodes that sent this Core their status, in memory (D-37).

    A Node stays listed until Core restarts; a Node that stops reporting shows
    as Unreachable. After a restart each Node is back within 5 s, its next
    status report.
    """

    def __init__(self):
        self._nodes: dict[str, NodeTarget] = {}

    def announce(self, node_id: str, address: str) -> NodeTarget:
        """Add a Node or move it to a new address. Raises ValueError naming
        what is wrong with the node_id or address."""
        if not _NODE_ID.match(node_id):
            raise ValueError(f"node_id {node_id!r} may use only letters, digits, . _ and -")
        problem = address_problem(address)
        if problem:
            raise ValueError(f"address {address!r}: {problem}")
        target = NodeTarget(node_id, address.rstrip("/"))
        self._nodes[node_id] = target
        return target

    def known(self, node_id: str) -> bool:
        return node_id in self._nodes

    async def configured_nodes(self) -> list[NodeTarget]:
        return list(self._nodes.values())


class PairedNodeDirectory:
    """The paired Nodes, from the pairing store, each with its own token."""

    def __init__(self, store: PairingStore):
        self._store = store

    async def configured_nodes(self) -> list[NodeTarget]:
        return [NodeTarget(n.node_id, n.address, n.token) for n in self._store.all()]


class CompositeNodeDirectory:
    """Combine directories; the first one that lists a node_id wins."""

    def __init__(self, *directories: NodeDirectory):
        self._directories = directories

    async def configured_nodes(self) -> list[NodeTarget]:
        nodes: dict[str, NodeTarget] = {}
        for directory in self._directories:
            for node in await directory.configured_nodes():
                nodes.setdefault(node.node_id, node)
        return list(nodes.values())


class EnvNodeDirectory:
    """Stand-in until the Node Service exists: a fixed list from the environment."""

    def __init__(self, nodes: list[NodeTarget]):
        self._nodes = list(nodes)

    @classmethod
    def from_string(cls, raw: str) -> "EnvNodeDirectory":
        """Parse "id=url,id=url". Raises ValueError naming the bad entry."""
        nodes: list[NodeTarget] = []
        for entry in filter(None, (part.strip() for part in raw.split(","))):
            node_id, separator, address = (piece.strip() for piece in entry.partition("="))
            if not separator or not _NODE_ID.match(node_id):
                raise ValueError(f"WIRESPLOIT_NODES: bad entry {entry!r}, expected id=http://host:port")
            problem = address_problem(address)
            if problem:
                raise ValueError(f"WIRESPLOIT_NODES: bad address in {entry!r}: {problem}")
            if any(node.node_id == node_id for node in nodes):
                raise ValueError(f"WIRESPLOIT_NODES: node {node_id!r} listed twice")
            nodes.append(NodeTarget(node_id, address.rstrip("/")))
        return cls(nodes)

    async def configured_nodes(self) -> list[NodeTarget]:
        return list(self._nodes)


def address_problem(address: str) -> str | None:
    """Why a node address is not usable, or None if it is fine."""
    parsed = urlparse(address)
    if parsed.scheme not in ("http", "https"):
        return "it must start with http:// or https://"
    host = parsed.hostname or ""
    if not (_HOSTNAME.match(host) or ":" in host):   # ":" = an IPv6 address in [ ]
        return f"host {host!r} is not a host name or IP address"
    try:
        parsed.port
    except ValueError:
        port = parsed.netloc.rpartition(":")[2]
        return f"port {port!r} must be a number from 1 to 65535"
    if parsed.port == 0 or parsed.query or parsed.fragment:
        return "expected http://host:port"
    return None
