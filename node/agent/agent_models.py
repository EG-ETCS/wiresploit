"""Request bodies the Node agent accepts.

Module: agent_models
Purpose: Pydantic models for the common session config and the capture
    config. FastAPI checks every request against them, and they are the source
    of the ``openapi.json`` the Core team codes against.
Owner: node

The fields follow the examples in the Core-controlled Node proposal
(docs/proposals/core-node-control/, D-33). They are the first version of the
schemas: unknown fields are refused, so a typo in Core is reported instead of
being ignored. Range checks that depend on each other (rate, channels, GPIO)
stay in ``args.capture_command()``, the same rules the test page uses.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Becomes a folder name under CAPTURES_DIR and sr2es's session_id, so no dots,
# slashes or spaces.
SESSION_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
# Same rule as DUT_ID_RE in web_ui/args.py and valid_dut_id in sr2es.py.
DUT_ID_PATTERN = r"^[A-Za-z0-9._:-]{1,64}$"
# A number with an optional k/M/G suffix, as pi5la's parse_si reads it.
RATE_PATTERN = r"^\d+(\.\d+)?[kMG]?$"
# 500ms, 10s, 2m or a bare number of seconds, as pi5la's parse_duration reads it.
DURATION_PATTERN = r"^\d+(\.\d+)?(ms|s|m)?$"


class StrictModel(BaseModel):
    """Base model that refuses fields it does not know."""

    model_config = ConfigDict(extra="forbid")


class TimeConfig(StrictModel):
    """Time reference every Node in a session uses (BR-MON-04)."""

    ntp_server: str | None = Field(default=None, max_length=253)
    max_clock_error_ms: float | None = Field(default=None, gt=0)


class LimitsConfig(StrictModel):
    """Limits that stop a session from filling the Node."""

    max_duration_s: int | None = Field(default=None, gt=0)
    max_disk_mb: int | None = Field(default=None, gt=0)


class SessionConfig(StrictModel):
    """The common session config: the same object for every Node."""

    dut_id: str | None = Field(default=None, pattern=DUT_ID_PATTERN)
    analyst: str | None = Field(default=None, max_length=64)
    time: TimeConfig | None = None
    limits: LimitsConfig | None = None


class CreateSession(StrictModel):
    """Body of ``POST /api/v1/sessions``."""

    session_id: str = Field(pattern=SESSION_ID_PATTERN)
    config: SessionConfig = Field(default_factory=SessionConfig)


class UartOptions(StrictModel):
    """Decoder options for a UART bus."""

    baud: int = Field(default=115200, ge=50, le=20_000_000)
    format: Literal["8N1"] = "8N1"


class Bus(StrictModel):
    """One bus the capture records and decodes."""

    bus_name: str = Field(pattern=r"^[A-Za-z0-9._-]{1,32}$")
    protocol: Literal["uart", "raw"]
    channel: int = Field(ge=0, le=7)
    options: UartOptions | None = None


class CaptureConfig(StrictModel):
    """Body of ``POST /api/v1/sessions/{session_id}/capture/start``.

    Today pi5la and sr2es decode one bus per session, so ``buses`` holds
    exactly one entry.
    """

    rate: str = Field(pattern=RATE_PATTERN)
    channels: Literal[1, 2, 4, 8] = 8
    base_gpio: int = Field(default=2, ge=0, le=27)
    mode: Literal["monitor"] = "monitor"
    gap: str = Field(default="100ms", pattern=DURATION_PATTERN)
    pre: str = Field(default="10ms", pattern=DURATION_PATTERN)
    post: str = Field(default="50ms", pattern=DURATION_PATTERN)
    buses: list[Bus] = Field(min_length=1, max_length=1)
