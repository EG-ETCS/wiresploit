"""Node config request/response models and persistent node metadata schema."""
from __future__ import annotations

import re
from enum import Enum
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

NODE_INDEX = "wiresploit-node"
NODE_MAPPINGS = {
    "dynamic": "strict",
    "properties": {
        "node_id": {"type": "keyword"}, "address": {"type": "keyword"},
        "port": {"type": "keyword"}, "link": {"type": "keyword"},
        "firmware": {"type": "keyword"}, "role": {"type": "keyword"},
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


class ChannelTrigger(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["immediate", "rising", "falling", "any_edge"] = "immediate"


class ChannelConfiguration(BaseModel):
    """One decoded channel; protocol_config carries protocol-specific options."""

    model_config = ConfigDict(extra="forbid")
    channel: int = Field(ge=0, le=7)
    trigger: ChannelTrigger = Field(default_factory=ChannelTrigger)
    protocol: Literal["uart", "spi", "i2c"] = "uart"
    type: str = Field(default="data", min_length=1, max_length=32)
    baud: int | None = Field(default=9600, ge=1, le=10_000_000)
    clock_hz: int | None = Field(default=None, ge=1, le=100_000_000)
    protocol_type: str = Field(default="8N1", min_length=1, max_length=32)
    protocol_config: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def protocol_timing_is_present(self) -> "ChannelConfiguration":
        if self.protocol == "uart" and self.baud is None:
            raise ValueError("UART channel requires baud")
        if self.protocol in {"spi", "i2c"} and self.clock_hz is None:
            raise ValueError(f"{self.protocol.upper()} channel requires clock_hz")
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
    capture: "CaptureConfiguration" = Field(default_factory=lambda: CaptureConfiguration(
        channels=[ChannelConfiguration(channel=0)],
    ))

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
        channel_ids = [channel.channel for channel in self.capture.channels]
        if len(channel_ids) != len(set(channel_ids)):
            raise ValueError("capture.channels must not contain duplicate channel numbers")
        return self

    def node_agent_payload(self) -> dict:
        """Only the agreed hardware configuration is sent to the Node Agent."""
        return {"setup": self.setup.model_dump(mode="json"),
                "capture": self.capture.model_dump(mode="json")}


class CaptureConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sampling_rate_hz: Literal[1_000_000, 2_000_000, 3_000_000, 4_000_000,
                              5_000_000, 6_000_000, 8_000_000, 10_000_000] = 1_000_000
    gap_time_ms: int = Field(default=10, ge=0, le=60_000)
    pre_time_ms: int = Field(default=100, ge=0, le=60_000)
    post_time_ms: int = Field(default=100, ge=0, le=60_000)
    max_duration_ms: int | None = Field(default=None, ge=1, le=86_400_000)
    silence_timeout_ms: int | None = Field(default=None, ge=1, le=3_600_000)
    channels: list[ChannelConfiguration] = Field(min_length=1, max_length=8)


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
    address: str
    connection: Literal["online", "unreachable"] = "online"
    connection_note: str | None = None
    state: Literal["online", "ready", "recording", "error"] = "online"
    port: str = ""
    link: str = ""
    firmware: str = ""
    role: NodeRole = NodeRole.NONE
    task: str | None = None
    config: NodeConfig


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
    capture: CaptureConfiguration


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
