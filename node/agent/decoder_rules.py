"""Check a bus against the decoder catalog.

Module: decoder_rules
Purpose: The capture rules that depend on the decoder: which wire types a
    protocol has, which it needs, and which options it takes (D-40). Pure
    functions over a catalog from ``decoders.py``.
Owner: node

The same rules are in Core's ``app/models/capture.py`` and the web
application's ``captureConfig.js``; change the three together (D-34, D-40).

A protocol is a sigrok decoder id, or ``raw`` (not decoded, one wire
``level``). A bus needs every required channel of its decoder; a decoder with
no required channel (UART, for example) needs at least one wire. Options use
sigrok's own ids and values.
"""

RAW = "raw"
RAW_TYPES = ("level",)

# Option ids sr2es sets itself: the analyst does not choose them.
FIXED_OPTIONS = {"format"}


class RuleError(ValueError):
    """A bus that does not fit its decoder."""


def legacy_options(protocol, options):
    """Convert options saved before D-40 to sigrok's names.

    Only options that still use an old name are changed, so a converted or new
    config passes through unchanged.

    - uart: ``baud`` -> ``baudrate``; ``stop_bits`` 2 -> 1.0: sigrok's UART has
      no 2.0, and a receiver needs only the first stop bit.
    - spi: ``mode`` -> ``cpol`` and ``cpha``; ``bit_order`` -> ``bitorder``;
      ``_`` -> ``-`` in ``bitorder`` and ``cs_polarity``.
    - i2c: ``address_bits`` is dropped; sigrok reads the address width itself.
    """
    out = dict(options or {})
    if protocol == "uart":
        if "baud" in out:
            out["baudrate"] = out.pop("baud")
        if out.get("stop_bits") == 2:
            out["stop_bits"] = 1.0
    elif protocol == "spi":
        if "mode" in out:
            mode = int(out.pop("mode"))
            out["cpol"], out["cpha"] = mode >> 1, mode & 1
        if "bit_order" in out:
            out["bitorder"] = out.pop("bit_order")
        for key in ("bitorder", "cs_polarity"):
            if isinstance(out.get(key), str):
                out[key] = out[key].replace("_", "-")
    elif protocol == "i2c":
        out.pop("address_bits", None)
    return out


def decoder_for(catalog, protocol):
    """The catalog record of a protocol.

    Raises:
        RuleError: the Node's sigrok has no such decoder.
    """
    for decoder in catalog.get("decoders", []):
        if decoder["id"] == protocol:
            return decoder
    raise RuleError(f"this Node's sigrok has no decoder {protocol}")


def wire_types(catalog, protocol):
    """The wire types (channel ids) a protocol has, required ones first."""
    if protocol == RAW:
        return RAW_TYPES
    return tuple(c["id"] for c in decoder_for(catalog, protocol)["channels"])


def required_wires(catalog, protocol):
    """The wire types a bus of this protocol cannot do without."""
    if protocol == RAW:
        return ()
    return tuple(
        c["id"] for c in decoder_for(catalog, protocol)["channels"] if c["required"]
    )


def check_wires(catalog, protocol, wires):
    """Refuse a bus that misses a required wire, or has none at all.

    Raises:
        RuleError: with the wire that is missing.
    """
    needed = required_wires(catalog, protocol)
    for wire in needed:
        if wire not in wires:
            raise RuleError(f"needs a {wire} channel")
    if not needed and not wires:
        allowed = ", ".join(wire_types(catalog, protocol))
        raise RuleError(f"needs at least one of {allowed}")


def _coerce(value, default):
    """Give a value the type of the option's default, as sigrok reads it."""
    if isinstance(default, bool) or default is None:
        return value
    if isinstance(default, int) and not isinstance(value, bool):
        if isinstance(value, (int, float)) and float(value).is_integer():
            return int(value)
        if isinstance(value, str) and value.strip().lstrip("-").isdigit():
            return int(value)
        raise RuleError(f"{value!r} is not a whole number")
    if isinstance(default, float) and not isinstance(value, bool):
        try:
            return float(value)
        except (TypeError, ValueError):
            raise RuleError(f"{value!r} is not a number") from None
    if isinstance(default, str):
        return str(value)
    return value


def check_options(catalog, protocol, options):
    """Check options against the decoder and fill in its defaults.

    Returns:
        The options: every option of the decoder except the fixed ones, with
        the default where none was given.

    Raises:
        RuleError: an unknown option, a value of the wrong type, or a value
        not in the option's list.
    """
    options = legacy_options(protocol, options)
    if protocol == RAW:
        if options:
            raise RuleError("a raw bus takes no options")
        return {}
    decoder = decoder_for(catalog, protocol)
    known = {o["id"]: o for o in decoder["options"] if o["id"] not in FIXED_OPTIONS}
    for key in options:
        if key not in known:
            raise RuleError(f"{protocol} has no option {key}")
    out = {}
    for key, option in known.items():
        if key not in options:
            if option["default"] is not None:
                out[key] = option["default"]
            continue
        try:
            value = _coerce(options[key], option["default"])
        except RuleError as error:
            raise RuleError(f"option {key}: {error}") from None
        if option["values"] is not None and value not in option["values"]:
            allowed = ", ".join(str(v) for v in option["values"])
            raise RuleError(f"option {key} must be one of {allowed}, not {value}")
        out[key] = value
    return out
