"""Turn a capture config into a capture plan.

Module: capture_plan
Purpose: Check that a capture config's channels and buses agree, work out
    which channels PIO records and which rates that allows, and decide what
    pi5la records in each sidecar. Pure functions: no files, no processes.
Owner: node

The plan is written to ``<session folder>/capture_plan.json`` before pi5la
starts. sr2es reads it and decodes every bus of each burst: UART (rx and tx),
SPI and I2C in detail, any other sigrok decoder with its generic runner, and
raw buses as one document per burst.

Rules (the same as Core's channel screen, docs/proposals/node-channel-config/):

- PIO records a contiguous block of 1, 2, 4 or 8 channels from GPIO 2, so the
  highest channel that is on sets the block size.
- Rates are 200 MHz divided by a whole number (D-05), at most 50 MSa/s for 8
  channels, 100 for 4, and 200 for 1 or 2 (50 MB/s of packed samples).
- Every channel belongs to exactly one bus of the same protocol, and the bus
  lists it as the wire of its type. A bus has the types its protocol needs.
- A protocol is a decoder this Node's sigrok has, or raw; wire types and
  options come from that decoder (``decoder_rules``, D-40).
"""

from decoder_rules import RuleError, check_options, check_wires, decoder_for, wire_types

PIO_CLOCK_HZ = 200_000_000
BASE_GPIO = 2
BLOCK_SIZES = (1, 2, 4, 8)
MAX_RATE_HZ = {1: 200_000_000, 2: 200_000_000, 4: 100_000_000, 8: 50_000_000}
PLAN_FILE_NAME = "capture_plan.json"
PLAN_VERSION = 2

SI_SUFFIXES = {"": 1, "k": 1_000, "M": 1_000_000, "G": 1_000_000_000}


class PlanError(ValueError):
    """A capture config the Node cannot record.

    Attributes:
        field: The request field at fault, for example ``buses.0.wires``.
    """

    def __init__(self, field, detail):
        super().__init__(detail)
        self.field = field


def rate_hz(rate):
    """Return a rate such as ``"4M"`` or ``"500k"`` in Hz.

    The model has already checked the pattern, so only the suffix is read.
    """
    suffix = rate[-1] if rate[-1] in "kMG" else ""
    number = rate[:-1] if suffix else rate
    return round(float(number) * SI_SUFFIXES[suffix])


def block_size(channel_numbers):
    """Return how many channels PIO records for these channels.

    Args:
        channel_numbers: The channel numbers that are on.

    Returns:
        The smallest of 1, 2, 4 or 8 that holds the highest channel.
    """
    highest = max(channel_numbers) + 1
    return next(size for size in BLOCK_SIZES if size >= highest)


def check_rate(hz, width):
    """Refuse a rate that is not clean, or too fast for the channel count.

    Raises:
        PlanError: on field ``rate``.
    """
    if hz <= 0 or PIO_CLOCK_HZ % hz:
        raise PlanError(
            "rate",
            f"rate {hz} Hz is not 200 MHz divided by a whole number "
            "(for example 50M, 40M, 25M, 20M, 10M)",
        )
    limit = MAX_RATE_HZ[width]
    if hz > limit:
        raise PlanError(
            "rate",
            f"rate {hz // 1_000_000} MSa/s is over the {limit // 1_000_000} MSa/s "
            f"limit for {width} recorded channels",
        )


def check_channels(channels, catalog):
    """Check each channel on its own: no repeats, a type its protocol has."""
    seen = set()
    for index, channel in enumerate(channels):
        number = channel["channel"]
        if number in seen:
            raise PlanError(f"channels.{index}.channel", f"ch{number} is listed twice")
        seen.add(number)
        try:
            types = wire_types(catalog, channel["protocol"])
        except RuleError as error:
            raise PlanError(
                f"channels.{index}.protocol", f"ch{number}: {error}"
            ) from None
        if channel["type"] not in types:
            allowed = ", ".join(types)
            raise PlanError(
                f"channels.{index}.type",
                f"ch{number} is {channel['protocol']}, so its type must be one of "
                f"{allowed}, not {channel['type']}",
            )


def check_buses(channels, buses, catalog):
    """Check that the buses and the channels describe the same wiring."""
    by_name = {}
    for index, bus in enumerate(buses):
        name = bus["bus_name"]
        if name in by_name:
            raise PlanError(f"buses.{index}.bus_name", f"bus {name} is listed twice")
        by_name[name] = (index, bus)

    used = {}  # bus name -> {type: channel}, as the channels say
    for index, channel in enumerate(channels):
        name, number = channel["bus_name"], channel["channel"]
        if name not in by_name:
            raise PlanError(
                f"channels.{index}.bus_name",
                f"ch{number} is on bus {name}, which is not in buses",
            )
        _, bus = by_name[name]
        if bus["protocol"] != channel["protocol"]:
            raise PlanError(
                f"channels.{index}.protocol",
                f"ch{number} is {channel['protocol']}, but bus {name} is {bus['protocol']}",
            )
        wires = used.setdefault(name, {})
        if channel["type"] in wires:
            raise PlanError(
                f"channels.{index}.type",
                f"ch{wires[channel['type']]} and ch{number} are both {channel['type']} "
                f"on bus {name}",
            )
        wires[channel["type"]] = number

    for name, (index, bus) in by_name.items():
        wires = used.get(name, {})
        if not wires:
            raise PlanError(f"buses.{index}", f"bus {name} has no channel that is on")
        if bus["wires"] != wires:
            raise PlanError(
                f"buses.{index}.wires",
                f"bus {name} lists wires {bus['wires']}, but its channels give {wires}",
            )
        try:
            check_wires(catalog, bus["protocol"], wires)
        except RuleError as error:
            raise PlanError(f"buses.{index}.wires", f"bus {name} {error}") from None


def normal_buses(buses, catalog):
    """The buses as the plan holds them: options checked and filled in with
    the decoder's defaults, and the decoder's name for sr2es's events."""
    out = []
    for index, bus in enumerate(buses):
        try:
            options = check_options(catalog, bus["protocol"], bus.get("options"))
        except RuleError as error:
            raise PlanError(
                f"buses.{index}.options", f"bus {bus['bus_name']}: {error}"
            ) from None
        normal = dict(bus, options=options)
        if bus["protocol"] != "raw":
            normal["decoder_name"] = decoder_for(catalog, bus["protocol"])["name"]
        out.append(normal)
    return out


def decode_choice(buses):
    """What pi5la is told to decode, as a fallback for tools without the plan.

    sr2es decodes every bus of a burst from ``capture_plan.json`` (D-34), so
    this only sets the single protocol pi5la records in each sidecar: the one
    UART bus on its rx channel when it is the only bus to decode, else raw. A
    tool that reads only the sidecar then still sees something true.

    Returns:
        ``(decode, warnings)``: ``decode`` is ``{"protocol": "uart",
        "bus_name": name, "channel": n, "baud": b}`` or ``{"protocol": "raw"}``;
        ``warnings`` is empty.
    """
    decoded = [bus for bus in buses if bus["protocol"] != "raw"]
    if (
        len(decoded) == 1
        and decoded[0]["protocol"] == "uart"
        and "rx" in decoded[0]["wires"]
    ):
        bus = decoded[0]
        return {
            "protocol": "uart",
            "bus_name": bus["bus_name"],
            "channel": bus["wires"]["rx"],
            "baud": bus["options"]["baudrate"],
        }, []
    return {"protocol": "raw"}, []


def build_plan(config, catalog=None):
    """Check a capture config and turn it into a capture plan.

    Args:
        config: A capture config as a dict, already checked by
            ``agent_models.CaptureConfig``.
        catalog: This Node's decoder catalog (``decoders.py``); None uses the
            builtin UART, SPI and I2C catalog.

    Returns:
        ``(plan, warnings)``. ``plan`` holds the recorded block (``width``,
        ``base_gpio``), the rate in Hz, the channels, the buses and the
        ``decode`` choice for pi5la.

    Raises:
        PlanError: the config cannot be recorded; ``field`` names the part.
    """
    if catalog is None:
        from decoders import builtin_catalog

        catalog = builtin_catalog("no catalog given")
    channels = config["channels"]
    buses = config.get("buses", [])
    check_channels(channels, catalog)
    check_buses(channels, buses, catalog)
    buses = normal_buses(buses, catalog)
    width = block_size([channel["channel"] for channel in channels])
    hz = rate_hz(config["rate"])
    check_rate(hz, width)
    decode, warnings = decode_choice(buses)
    plan = {
        "version": PLAN_VERSION,
        "rate": config["rate"],
        "rate_hz": hz,
        "width": width,
        "base_gpio": BASE_GPIO,
        "gpio": {str(ch["channel"]): BASE_GPIO + ch["channel"] for ch in channels},
        "gap": config.get("gap", "100ms"),
        "pre": config.get("pre", "10ms"),
        "post": config.get("post", "50ms"),
        "channels": channels,
        "buses": buses,
        "decode": decode,
    }
    return plan, warnings
