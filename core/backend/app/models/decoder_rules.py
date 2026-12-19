"""The capture rules that depend on the decoder (D-40).

A protocol is a sigrok decoder id from the Node's decoder catalog, or ``raw``.
The catalog is the ``sigrok`` capability record the Node reports: its
``detail.decoders`` lists each decoder's channels (wire types, some required)
and options (sigrok's ids, with a default and sometimes a list of values).

The same rules are in the agent's ``node/agent/decoder_rules.py`` and the web
application's ``captureConfig.js``; change the three together (D-34, D-40).
``decoders_builtin.json`` is a copy of the agent's: the UART, SPI and I2C
descriptions sigrok-cli 0.7.2 gives, used while a Node's catalog is unknown.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

RAW = "raw"
RAW_TYPES = ("level",)
# Options sr2es sets itself; the analyst does not choose them.
FIXED_OPTIONS = {"format"}
BUILTIN_FILE = Path(__file__).with_name("decoders_builtin.json")

Catalog = dict[str, dict[str, Any]]


def builtin_catalog() -> Catalog:
    """``{id: decoder}`` for the recorded UART, SPI and I2C decoders."""
    data = json.loads(BUILTIN_FILE.read_text(encoding="utf-8"))
    return {d["id"]: d for d in data["decoders"]}


BUILTIN = builtin_catalog()


def node_catalog(capabilities: list[dict[str, Any]] | None) -> Catalog | None:
    """``{id: decoder}`` from a Node's capabilities, or None when it reported none."""
    if not isinstance(capabilities, list):
        return None
    record = next((c for c in capabilities if isinstance(c, dict) and c.get("id") == "sigrok"), None)
    decoders = (record or {}).get("detail", {}).get("decoders")
    if not isinstance(decoders, list):
        return None
    return {d["id"]: d for d in decoders if isinstance(d, dict) and "id" in d}


def legacy_options(protocol: str, options: dict[str, Any] | None) -> dict[str, Any]:
    """Options saved before D-40 -> sigrok's names (as the agent does).

    uart: baud -> baudrate, stop_bits 2 -> 1.0; spi: mode -> cpol and cpha,
    bit_order -> bitorder, ``_`` -> ``-``; i2c: address_bits dropped.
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


def decoder_for(catalog: Catalog, protocol: str) -> dict[str, Any]:
    if protocol not in catalog:
        raise ValueError(f"this Node's sigrok has no decoder {protocol}")
    return catalog[protocol]


def wire_types(catalog: Catalog, protocol: str) -> tuple[str, ...]:
    if protocol == RAW:
        return RAW_TYPES
    return tuple(c["id"] for c in decoder_for(catalog, protocol)["channels"])


def required_wires(catalog: Catalog, protocol: str) -> tuple[str, ...]:
    if protocol == RAW:
        return ()
    return tuple(c["id"] for c in decoder_for(catalog, protocol)["channels"] if c["required"])


def _coerce(value: Any, default: Any) -> Any:
    if isinstance(default, bool) or default is None:
        return value
    if isinstance(default, int) and not isinstance(value, bool):
        if isinstance(value, (int, float)) and float(value).is_integer():
            return int(value)
        if isinstance(value, str) and value.strip().lstrip("-").isdigit():
            return int(value)
        raise ValueError(f"{value!r} is not a whole number")
    if isinstance(default, float) and not isinstance(value, bool):
        try:
            return float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{value!r} is not a number") from None
    if isinstance(default, str):
        return str(value)
    return value


def check_options(catalog: Catalog, protocol: str, options: dict[str, Any]) -> dict[str, Any]:
    """Check options against the decoder and fill in its defaults."""
    options = legacy_options(protocol, options)
    if protocol == RAW:
        if options:
            raise ValueError("a raw bus takes no options")
        return {}
    decoder = decoder_for(catalog, protocol)
    known = {o["id"]: o for o in decoder["options"] if o["id"] not in FIXED_OPTIONS}
    for key in options:
        if key not in known:
            raise ValueError(f"{protocol} has no option {key}")
    out: dict[str, Any] = {}
    for key, option in known.items():
        if key not in options:
            if option.get("default") is not None:
                out[key] = option["default"]
            continue
        try:
            value = _coerce(options[key], option.get("default"))
        except ValueError as error:
            raise ValueError(f"option {key}: {error}") from None
        if option.get("values") is not None and value not in option["values"]:
            allowed = ", ".join(str(v) for v in option["values"])
            raise ValueError(f"option {key} must be one of {allowed}, not {value}")
        out[key] = value
    return out
