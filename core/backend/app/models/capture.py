"""A Node's capture configuration: the per-Node JSON sent at capture start.

The shape the Nodes panel builds (docs/proposals/node-channel-config/) and the
Node agent accepts at ``POST /api/v1/sessions/{id}/capture/start`` (D-34):
the channels that are on, and the buses they form. The rules here are the
same as the agent's ``capture_plan.py``, so the analyst sees a mistake when
saving, not at Start. The agent checks again.

- PIO records channels 0 to N-1 (N = 1, 2, 4 or 8) from GPIO 2; the highest
  channel that is on sets N.
- The rate is 200 MHz divided by a whole number, at most 50 MSa/s for 8
  channels, 100 for 4, 200 for 1 or 2 (D-05).
- Each channel belongs to one bus of the same protocol, as the wire of its
  type; a bus has the wires its protocol needs.
- A protocol is a sigrok decoder id or raw; its wire types and options come
  from the Node's decoder catalog (app/models/decoder_rules.py, D-40).
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.decoder_rules import (
    BUILTIN, RAW, Catalog, check_options, legacy_options, required_wires, wire_types,
)

NAME_PATTERN = r"^[A-Za-z0-9._-]{1,32}$"
RATE_PATTERN = r"^\d+(\.\d+)?[kMG]?$"
DURATION_PATTERN = r"^\d+(\.\d+)?(ms|s|m)?$"
PIO_CLOCK_HZ = 200_000_000
MAX_RATE_HZ = {1: 200_000_000, 2: 200_000_000, 4: 100_000_000, 8: 50_000_000}
BLOCK_SIZES = (1, 2, 4, 8)

# A sigrok decoder id (uart, spi, can, onewire_link, ...) or raw (D-40).
PROTOCOL_PATTERN = r"^[A-Za-z0-9_.-]{1,32}$"
OptionValue = int | float | str
_SUFFIX = {"": 1, "k": 1_000, "M": 1_000_000, "G": 1_000_000_000}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CaptureChannel(_Strict):
    """One channel that is on: its name, protocol, wire type and bus."""

    channel: int = Field(ge=0, le=7)
    name: str = Field(pattern=NAME_PATTERN)
    protocol: str = Field(pattern=PROTOCOL_PATTERN)
    type: str = Field(min_length=1, max_length=32)
    bus_name: str = Field(pattern=NAME_PATTERN)


class CaptureBus(_Strict):
    """One decoder: its wires (type -> channel) and its settings, under
    sigrok's own option ids (D-40). Options saved before D-40 are converted."""

    bus_name: str = Field(pattern=NAME_PATTERN)
    protocol: str = Field(pattern=PROTOCOL_PATTERN)
    wires: dict[str, int] = Field(min_length=1, max_length=8)
    options: dict[str, OptionValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def sigrok_option_names(self) -> "CaptureBus":
        self.options = legacy_options(self.protocol, self.options)
        return self


class CaptureConfig(_Strict):
    """The per-Node capture configuration."""

    rate: str = Field(default="4M", pattern=RATE_PATTERN)
    mode: Literal["monitor"] = "monitor"
    gap: str = Field(default="100ms", pattern=DURATION_PATTERN)
    pre: str = Field(default="10ms", pattern=DURATION_PATTERN)
    post: str = Field(default="50ms", pattern=DURATION_PATTERN)
    channels: list[CaptureChannel] = Field(min_length=1, max_length=8)
    buses: list[CaptureBus] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def wiring_and_rate_fit(self) -> "CaptureConfig":
        check_wiring(self)
        check_decoders(self, BUILTIN, strict=False)
        check_rate(rate_hz(self.rate), recorded_width(self))
        return self

    def agent_body(self) -> dict:
        """The body of the agent's capture start, exactly as it accepts it."""
        return self.model_dump(mode="json")


def default_capture() -> CaptureConfig:
    """What a Node records until the analyst saves its configuration: one
    UART receive line on channel 0 at 115200 baud, 4 MSa/s."""
    return CaptureConfig(
        channels=[CaptureChannel(channel=0, name="uart_rx", protocol="uart", type="rx",
                                 bus_name="uart0")],
        buses=[CaptureBus(bus_name="uart0", protocol="uart", wires={"rx": 0})],
    )


def rate_hz(rate: str) -> int:
    suffix = rate[-1] if rate[-1] in "kMG" else ""
    return round(float(rate[:-1] if suffix else rate) * _SUFFIX[suffix])


def recorded_width(config: CaptureConfig) -> int:
    highest = max(ch.channel for ch in config.channels) + 1
    return next(size for size in BLOCK_SIZES if size >= highest)


def check_rate(hz: int, width: int) -> None:
    if hz <= 0 or PIO_CLOCK_HZ % hz:
        raise ValueError(
            f"rate {hz} Hz is not 200 MHz divided by a whole number "
            "(for example 50M, 40M, 25M, 20M, 10M)"
        )
    limit = MAX_RATE_HZ[width]
    if hz > limit:
        raise ValueError(
            f"rate {hz // 1_000_000} MSa/s is over the {limit // 1_000_000} MSa/s limit "
            f"for {width} recorded channels"
        )


def check_wiring(config: CaptureConfig) -> None:
    """Channels and buses must describe the same wiring (agent's capture_plan)."""
    seen: set[int] = set()
    for ch in config.channels:
        if ch.channel in seen:
            raise ValueError(f"ch{ch.channel} is listed twice")
        seen.add(ch.channel)
    buses = {}
    for bus in config.buses:
        if bus.bus_name in buses:
            raise ValueError(f"bus {bus.bus_name} is listed twice")
        buses[bus.bus_name] = bus
    used: dict[str, dict[str, int]] = {}
    for ch in config.channels:
        bus = buses.get(ch.bus_name)
        if bus is None:
            raise ValueError(f"ch{ch.channel} is on bus {ch.bus_name}, which is not in buses")
        if bus.protocol != ch.protocol:
            raise ValueError(f"ch{ch.channel} is {ch.protocol}, but bus {bus.bus_name} is {bus.protocol}")
        wires = used.setdefault(bus.bus_name, {})
        if ch.type in wires:
            raise ValueError(
                f"ch{wires[ch.type]} and ch{ch.channel} are both {ch.type} on bus {bus.bus_name}"
            )
        wires[ch.type] = ch.channel
    for name, bus in buses.items():
        wires = used.get(name, {})
        if not wires:
            raise ValueError(f"bus {name} has no channel that is on")
        if bus.wires != wires:
            raise ValueError(f"bus {name} lists wires {bus.wires}, but its channels give {wires}")


def check_decoders(config: CaptureConfig, catalog: Catalog, strict: bool = True) -> None:
    """Check wire types, required wires and options against a decoder catalog,
    and fill each bus's options with its decoder's defaults.

    ``strict`` False skips protocols the catalog does not have: the model
    checks with the builtin UART, SPI and I2C catalog, and a decoder only the
    Node knows is checked when its catalog is known (on Save) or by the agent.
    """
    def known(protocol: str) -> bool:
        return protocol == RAW or protocol in catalog

    for ch in config.channels:
        if not strict and not known(ch.protocol):
            continue
        types = wire_types(catalog, ch.protocol)
        if ch.type not in types:
            raise ValueError(
                f"ch{ch.channel} is {ch.protocol}, so its type must be one of "
                f"{', '.join(types)}, not {ch.type}"
            )
    for bus in config.buses:
        if not strict and not known(bus.protocol):
            continue
        for wire in required_wires(catalog, bus.protocol):
            if wire not in bus.wires:
                raise ValueError(f"bus {bus.bus_name} needs a {wire} channel")
        try:
            bus.options = check_options(catalog, bus.protocol, bus.options)
        except ValueError as error:
            raise ValueError(f"bus {bus.bus_name}: {error}") from None
