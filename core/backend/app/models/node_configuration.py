"""Node config request/response models and persistent node metadata schema."""
from __future__ import annotations

import re
from enum import Enum
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.capture import CaptureConfig, default_capture
from app.models.node import NodeState

NODE_INDEX = "wiresploit-node"
# The team's existing wiresploit-node index, field for field. Core fits its
# records into it (see configuration_repository.to_document) instead of
# changing it: address, port, link, firmware and role go inside "config",
# which is a flattened field and takes any keys.
NODE_MAPPINGS = {
    "dynamic": "strict",
    "properties": {
        "node_id": {"type": "keyword"},
        "color": {"type": "keyword"},
        "config": {"type": "flattened"},
        "description": {"type": "text"},
        "dut_id": {"type": "keyword"},
        "keep_alive": {"type": "long"},
        "session_id": {"type": "keyword"},
        "status": {"type": "keyword"},
    },
}


class NodeRole(str, Enum):
    NONE = "none"
    CAPTURE = "capture"
    SNAPSHOT = "snapshot"


class NodeSetup(BaseModel):
    """Per-node setup values. Sizes are bytes on the Core/agent JSON wire."""

    model_config = ConfigDict(extra="forbid")
    node_name: str = Field(min_length=1, max_length=64)
    max_capture_size_bytes: int = Field(ge=1_048_576, le=4_294_967_296)
    dma_buffer_size_bytes: int = Field(ge=4096, le=8_388_608)
    dma_periods: int = Field(ge=2, le=64)

    @field_validator("node_name")
    @classmethod
    def nonblank_node_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("node_name must not be blank")
        return value

    @model_validator(mode="after")
    def buffer_divisible_by_periods(self) -> "NodeSetup":
        if self.dma_buffer_size_bytes % self.dma_periods:
            raise ValueError("dma_buffer_size_bytes must divide evenly by dma_periods")
        return self


class NodeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(default="Node", min_length=1, max_length=64)
    description: str = Field(default="", max_length=80)
    color: str = "#c4a1ff"
    setup: NodeSetup = Field(default_factory=lambda: NodeSetup(
        node_name="Node", max_capture_size_bytes=268_435_456,
        dma_buffer_size_bytes=524_288, dma_periods=4,
    ))
    # The per-Node JSON sent at capture start (D-34): channels and buses.
    capture: CaptureConfig = Field(default_factory=default_capture)

    @field_validator("name")
    @classmethod
    def nonblank_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("name must not be blank")
        return value

    @field_validator("color")
    @classmethod
    def valid_color(cls, value: str) -> str:
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
            raise ValueError("color must be in #rrggbb format")
        return value.lower()

    @model_validator(mode="after")
    def setup_name_matches_node_name(self) -> "NodeConfig":
        if self.setup.node_name != self.name:
            raise ValueError("setup.node_name must match name")
        return self

    def capture_body(self) -> dict:
        """The per-Node JSON the Node agent gets at capture start. The setup
        values stay in Core: the agent has no options for them yet."""
        return self.capture.agent_body()


NodeConfig.model_rebuild()


class NodeConfigurationRecord(BaseModel):
    # Ignore a legacy config field from the earlier prototype; configs are no
    # longer persisted in this index.
    model_config = ConfigDict(extra="ignore")
    node_id: str
    address: str
    port: str = ""
    link: str = ""
    firmware: str = ""
    role: NodeRole = NodeRole.NONE

    @field_validator("address")
    @classmethod
    def valid_address(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("address must be an absolute http(s) URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("address must not include credentials, query or fragment")
        try:
            parsed.port
        except ValueError:
            raise ValueError("address has an invalid port") from None
        return value.rstrip("/")


class NodeConfigurationResponse(BaseModel):
    node_id: str
    name: str | None = None
    led_color: str | None = None
    address: str
    connection: Literal["online", "unreachable"] = "online"
    connection_note: str | None = None
    # When the Node last sent a status report (ISO 8601 UTC); None if never paired.
    last_seen: str | None = None
    state: NodeState = NodeState.ONLINE
    port: str = ""
    link: str = ""
    firmware: str = ""
    role: NodeRole = NodeRole.NONE
    task: str | None = None
    config: NodeConfig
    capabilities: list[dict[str, Any]] | None = None
    capabilities_rev: str | None = None


class NodeConfigurationList(BaseModel):
    nodes: list[NodeConfigurationResponse]


class NodeDelivery(BaseModel):
    node_id: str
    ok: bool
    error: str | None = None


class SaveNodeConfigurationResponse(BaseModel):
    node: NodeConfigurationResponse
    delivery: NodeDelivery


class NodeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    setup: NodeSetup
    capture: CaptureConfig


class ApplyAllInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    settings: NodeSettings


class ApplyAllResult(BaseModel):
    node_id: str
    ok: bool
    skipped: bool = False
    error: str | None = None


class ApplyAllResponse(BaseModel):
    nodes: list[ApplyAllResult]


class NodeRoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    node_id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    role: NodeRole
    description: str = Field(default="", max_length=80)


class NodeRolesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nodes: list[NodeRoleUpdate]


class NodeRolesResponse(BaseModel):
    nodes: list[NodeConfigurationResponse]
