"""Request bodies the Node agent accepts.

Module: agent_models
Purpose: Pydantic models for the common session config and the capture
    config. FastAPI checks every request against them, and they are the source
    of the ``openapi.json`` the Core team codes against.
Owner: node

The fields follow the examples in the Core-controlled Node proposal
(docs/proposals/core-node-control/, D-33). They are the first version of the
schemas: unknown fields are refused, so a typo in Core is reported instead of
being ignored. Checks that need several fields (channels against buses, the
rate against the channel count) are in ``capture_plan.build_plan()``; pi5la's
own range checks stay in ``args.capture_command()``, as on the test page.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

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


class DutInfo(StrictModel):
    """The device under test, as Core saved it. Kept in session.json."""

    dut_id: str = Field(pattern=DUT_ID_PATTERN)
    name: str = Field(min_length=1, max_length=128)
    model: str | None = Field(default=None, max_length=128)
    # The 74LVC245 buffer accepts DUT logic from 1.8 V to 5 V (Core's rule).
    voltage_v: float | None = Field(default=None, ge=1.8, le=5.0)
    notes: str | None = Field(default=None, max_length=2000)


class SessionConfig(StrictModel):
    """The common session config: the same object for every Node."""

    name: str | None = Field(default=None, max_length=128)
    dut_id: str | None = Field(default=None, pattern=DUT_ID_PATTERN)
    analyst: str | None = Field(default=None, max_length=64)
    dut: DutInfo | None = None
    time: TimeConfig | None = None
    limits: LimitsConfig | None = None

    @model_validator(mode="after")
    def dut_ids_agree(self):
        """``dut.dut_id`` and ``dut_id`` name the same DUT; either may be left out."""
        if self.dut is not None:
            if self.dut_id is None:
                self.dut_id = self.dut.dut_id
            elif self.dut_id != self.dut.dut_id:
                raise ValueError(
                    f"dut_id {self.dut_id} does not match dut.dut_id {self.dut.dut_id}"
                )
        return self


class CreateSession(StrictModel):
    """Body of ``POST /api/v1/sessions``."""

    session_id: str = Field(pattern=SESSION_ID_PATTERN)
    config: SessionConfig = Field(default_factory=SessionConfig)


# A channel name or bus name: shown in Core and written into every event.
NAME_PATTERN = r"^[A-Za-z0-9._-]{1,32}$"
Protocol = Literal["uart", "spi", "i2c", "raw"]


class UartOptions(StrictModel):
    """Decoder settings for a UART bus."""

    baud: int = Field(default=115200, ge=50, le=20_000_000)
    data_bits: Literal[5, 6, 7, 8] = 8
    parity: Literal["none", "even", "odd"] = "none"
    stop_bits: Literal[1, 2] = 1


class SpiOptions(StrictModel):
    """Decoder settings for an SPI bus."""

    mode: Literal[0, 1, 2, 3] = 0
    bit_order: Literal["msb_first", "lsb_first"] = "msb_first"
    cs_polarity: Literal["active_low", "active_high"] = "active_low"


class I2cOptions(StrictModel):
    """Decoder settings for an I2C bus."""

    address_bits: Literal[7, 10] = 7


class RawOptions(StrictModel):
    """A raw bus is not decoded, so it takes no settings."""


OPTIONS_MODELS = {
    "uart": UartOptions,
    "spi": SpiOptions,
    "i2c": I2cOptions,
    "raw": RawOptions,
}


class Channel(StrictModel):
    """One recorded channel: which wire it is and which bus it belongs to."""

    channel: int = Field(ge=0, le=7)
    name: str = Field(pattern=NAME_PATTERN)
    protocol: Protocol
    type: str = Field(min_length=1, max_length=16)
    bus_name: str = Field(pattern=NAME_PATTERN)


class Bus(StrictModel):
    """One decoder: a protocol, the channel each of its wires is on, and its
    settings. ``options`` is checked against the protocol's own model."""

    bus_name: str = Field(pattern=NAME_PATTERN)
    protocol: Protocol
    wires: dict[str, int] = Field(min_length=1, max_length=4)
    options: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def options_match_protocol(self):
        """Check ``options`` with the protocol's model and fill in defaults."""
        model = OPTIONS_MODELS[self.protocol]
        self.options = model.model_validate(self.options).model_dump()
        return self


class CaptureConfig(StrictModel):
    """Body of ``POST /api/v1/sessions/{session_id}/capture/start``.

    The same body Core's channel screen builds (docs/proposals/
    node-channel-config/). ``channels`` lists the channels that are on;
    ``buses`` groups them into decoders. ``capture_plan.build_plan()`` checks
    that the two agree, and the rate against the recorded channel count.
    """

    rate: str = Field(pattern=RATE_PATTERN)
    mode: Literal["monitor"] = "monitor"
    gap: str = Field(default="100ms", pattern=DURATION_PATTERN)
    pre: str = Field(default="10ms", pattern=DURATION_PATTERN)
    post: str = Field(default="50ms", pattern=DURATION_PATTERN)
    channels: list[Channel] = Field(min_length=1, max_length=8)
    buses: list[Bus] = Field(default_factory=list, max_length=8)


# The identify LED colours, in the palette's order. White is never assigned.
LED_COLORS = ("red", "green", "blue", "yellow", "cyan", "magenta", "orange", "purple")


class PairBody(StrictModel):
    """Body of ``POST /api/v1/pair``. ``led_color`` is checked against
    ``LED_COLORS`` by the route, so a bad colour answers 422."""

    code: str = Field(max_length=64)
    token: str = Field(min_length=1, max_length=256)
    core_id: str = Field(min_length=1, max_length=128)
    led_color: str


class IdentifyBody(StrictModel):
    """Body of ``POST /api/v1/identify``. The route checks ``color`` against
    ``LED_COLORS`` and ``seconds`` against 1 to 30, so a bad value answers 422."""

    color: str
    seconds: int
