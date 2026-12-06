"""Turn a capture config into a capture plan.

Module: capture_plan
Purpose: Check that a capture config's channels and buses agree, work out
    which channels PIO records and which rates that allows, and decide what
    pi5la decodes today. Pure functions: no files, no processes.
Owner: node

The plan is written to ``<session folder>/capture_plan.json`` before pi5la
starts. sr2es will read it to decode every bus of a burst (POC 3). Until then
pi5la decodes one UART bus, as before, and ships every other plan raw.

Rules (the same as Core's channel screen, docs/proposals/node-channel-config/):

- PIO records a contiguous block of 1, 2, 4 or 8 channels from GPIO 2, so the
  highest channel that is on sets the block size.
- Rates are 200 MHz divided by a whole number (D-05), at most 50 MSa/s for 8
  channels, 100 for 4, and 200 for 1 or 2 (50 MB/s of packed samples).
- Every channel belongs to exactly one bus of the same protocol, and the bus
  lists it as the wire of its type. A bus has the types its protocol needs.
"""

PIO_CLOCK_HZ = 200_000_000
BASE_GPIO = 2
BLOCK_SIZES = (1, 2, 4, 8)
MAX_RATE_HZ = {1: 200_000_000, 2: 200_000_000, 4: 100_000_000, 8: 50_000_000}
PLAN_FILE_NAME = "capture_plan.json"
PLAN_VERSION = 1

# The channel types each protocol has, and the ones a bus cannot do without.
TYPES = {
    "uart": ("rx", "tx"),
    "spi": ("clk", "mosi", "miso", "cs"),
    "i2c": ("scl", "sda"),
    "raw": ("level",),
}
REQUIRED = {"uart": ("rx",), "spi": ("clk",), "i2c": ("scl", "sda"), "raw": ()}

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


def check_channels(channels):
    """Check each channel on its own: no repeats, a type its protocol has."""
    seen = set()
    for index, channel in enumerate(channels):
        number = channel["channel"]
        if number in seen:
            raise PlanError(f"channels.{index}.channel", f"ch{number} is listed twice")
        seen.add(number)
        if channel["type"] not in TYPES[channel["protocol"]]:
            allowed = ", ".join(TYPES[channel["protocol"]])
            raise PlanError(
                f"channels.{index}.type",
                f"ch{number} is {channel['protocol']}, so its type must be one of "
                f"{allowed}, not {channel['type']}",
            )


def check_buses(channels, buses):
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
        for wire in REQUIRED[bus["protocol"]]:
            if wire not in wires:
                raise PlanError(
                    f"buses.{index}.wires", f"bus {name} needs a {wire} channel"
                )
        if bus["protocol"] == "spi" and "mosi" not in wires and "miso" not in wires:
            raise PlanError(
                f"buses.{index}.wires", f"bus {name} needs a mosi or miso channel"
            )


def decode_choice(buses):
    """What pi5la decodes today, and the warnings for what it does not.

    Until sr2es reads the plan (POC 3), pi5la decodes one UART bus, on its rx
    channel, as 8N1, when it is the only bus that needs decoding. Raw buses
    are still recorded in every burst. Any other plan is shipped raw.

    Returns:
        ``(decode, warnings)``: ``decode`` is ``{"protocol": "uart",
        "channel": n, "baud": b}`` or ``{"protocol": "raw"}``.
    """
    decoded = [bus for bus in buses if bus["protocol"] != "raw"]
    raw = [bus["bus_name"] for bus in buses if bus["protocol"] == "raw"]
    if len(decoded) == 1 and decoded[0]["protocol"] == "uart":
        bus = decoded[0]
        options = bus["options"]
        warnings = []
        if raw:
            warnings.append(
                f"raw bus {', '.join(raw)} is recorded in every burst, but gets no "
                "document of its own until the multi-bus decoder (POC 3)."
            )
        if "tx" in bus["wires"]:
            warnings.append(
                f"bus {bus['bus_name']}: only rx (ch{bus['wires']['rx']}) is decoded for "
                f"now; tx (ch{bus['wires']['tx']}) is recorded but not decoded."
            )
        frame = (options["data_bits"], options["parity"], options["stop_bits"])
        if frame != (8, "none", 1):
            warnings.append(
                f"bus {bus['bus_name']}: decoded as 8N1 for now; its "
                f"{frame[0]}{frame[1][0].upper()}{frame[2]} setting is kept in the plan."
            )
        return {
            "protocol": "uart",
            "bus_name": bus["bus_name"],
            "channel": bus["wires"]["rx"],
            "baud": options["baud"],
        }, warnings

    warnings = []
    if decoded:
        names = ", ".join(bus["bus_name"] for bus in decoded)
        warnings.append(
            f"bursts are shipped raw for now: decoding {names} together needs the "
            "multi-bus decoder (POC 3). The plan is kept in capture_plan.json."
        )
    return {"protocol": "raw"}, warnings


def build_plan(config):
    """Check a capture config and turn it into a capture plan.

    Args:
        config: A capture config as a dict, already checked by
            ``agent_models.CaptureConfig``.

    Returns:
        ``(plan, warnings)``. ``plan`` holds the recorded block (``width``,
        ``base_gpio``), the rate in Hz, the channels, the buses and the
        ``decode`` choice for pi5la.

    Raises:
        PlanError: the config cannot be recorded; ``field`` names the part.
    """
    channels = config["channels"]
    buses = config.get("buses", [])
    check_channels(channels)
    check_buses(channels, buses)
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
