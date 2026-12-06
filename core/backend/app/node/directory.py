"""Which nodes are configured, and where to reach them.

NodeDirectory is the contract the session side needs from the Node Service:
"give me every node that has its node configuration (JSON 1)". The Node
Service owner implements it once node registration and node configuration
exist; until then EnvNodeDirectory reads a fixed list from WIRESPLOIT_NODES:

    WIRESPLOIT_NODES="pi-a=http://10.0.0.11:9000,pi-b=http://10.0.0.12:9000"
"""
from __future__ import annotations

import re
from typing import Protocol
from urllib.parse import urlparse

from app.models.node import NodeTarget

_NODE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_HOSTNAME = re.compile(rf"^{_LABEL}(?:\.{_LABEL})*$")   # also matches IPv4 addresses


class NodeDirectory(Protocol):
    async def configured_nodes(self) -> list[NodeTarget]: ...


class CompositeNodeDirectory:
    """Combine Core-managed Nodes with the legacy environment-based list."""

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
            problem = _address_problem(address)
            if problem:
                raise ValueError(f"WIRESPLOIT_NODES: bad address in {entry!r}: {problem}")
            if any(node.node_id == node_id for node in nodes):
                raise ValueError(f"WIRESPLOIT_NODES: node {node_id!r} listed twice")
            nodes.append(NodeTarget(node_id, address.rstrip("/")))
        return cls(nodes)

    async def configured_nodes(self) -> list[NodeTarget]:
        return list(self._nodes)


def _address_problem(address: str) -> str | None:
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
