"""Tests for the decoder catalog and the rules that use it.

Module: test_decoders
Purpose: Check that sigrok-cli's output is read into the catalog Core gets,
    that a crashing decoder is skipped, and that buses are checked against the
    catalog (D-40). The parsers run on output recorded from sigrok-cli 0.7.2
    in ``fixtures/sigrok/``; one test runs the real sigrok-cli when found.
Owner: node

Plain unittest, so it runs with ``python3 <file>`` as well as pytest.
"""

import copy
import json
import os
import shutil
import sys
import unittest
from typing import ClassVar

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import decoders
from capture_plan import PlanError, build_plan
from decoder_rules import RuleError, check_options, legacy_options

FIXTURES = os.path.join(HERE, "fixtures", "sigrok")
SHOWN = ("uart", "spi", "i2c", "can", "jtag", "onewire_link", "eeprom24xx")


def fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
        return handle.read()


def fake_run(crash=()):
    """A stand-in for sigrok-cli that answers from the fixtures.

    ``--show`` prints the decoders asked for in order and stops, with exit
    code 139, at the first one in ``crash``, as sigrok-cli 0.7.2 does on
    cc1101.
    """
    calls = []

    def run(command):
        calls.append(command)
        if command[1] == "-V":
            return 0, fixture("version.txt")
        if command[1] == "-L":
            lines = ["Supported protocol decoders:"]
            lines += [f"  {i:<20} {i.upper()}" for i in ("cc1101",) + SHOWN]
            return 0, "\n".join(lines) + "\n\n"
        out = []
        for ident in command[2].split(","):
            if ident in crash:
                return 139, "".join(out)
            out.append(fixture(f"show_{ident}.txt"))
        return 0, "".join(out)

    run.calls = calls
    return run


def catalog():
    return decoders.read_catalog(run=fake_run(crash=("cc1101",)))


class TestParsers(unittest.TestCase):
    def test_version(self):
        self.assertEqual(
            decoders.parse_version(fixture("version.txt")),
            {"sigrok_cli": "0.7.2", "libsigrokdecode": "0.5.3"},
        )

    def test_list(self):
        ids = decoders.parse_list(fixture("list.txt"))
        self.assertEqual(len(ids), 111)
        self.assertIn("uart", ids)
        self.assertEqual(ids[-1], "z80")

    def test_uart(self):
        (uart,) = decoders.parse_show(fixture("show_uart.txt"))
        self.assertEqual(uart["id"], "uart")
        self.assertEqual(uart["name"], "UART")
        self.assertEqual(
            [(c["id"], c["required"]) for c in uart["channels"]],
            [("rx", False), ("tx", False)],
        )
        options = {o["id"]: o for o in uart["options"]}
        self.assertEqual(
            options["baudrate"],
            {"id": "baudrate", "desc": "Baud rate", "default": 115200, "values": None},
        )
        self.assertEqual(options["stop_bits"]["values"], [0.0, 0.5, 1.0, 1.5])
        self.assertEqual(options["parity"]["default"], "none")
        self.assertEqual(
            options["rx_packet_delim"]["desc"], "RX packet delimiter (decimal)"
        )
        self.assertEqual(options["rx_packet_delim"]["default"], -1)

    def test_option_with_units_in_its_description(self):
        (can,) = decoders.parse_show(fixture("show_can.txt"))
        self.assertEqual(can["channels"][0]["id"], "can_rx")
        self.assertTrue(can["channels"][0]["required"])
        options = {o["id"]: o for o in can["options"]}
        self.assertEqual(options["nominal_bitrate"]["desc"], "Nominal bitrate (bits/s)")
        self.assertEqual(options["sample_point"]["default"], 70.0)

    def test_decoder_without_options(self):
        (jtag,) = decoders.parse_show(fixture("show_jtag.txt"))
        self.assertEqual(jtag["options"], [])
        self.assertEqual(
            [c["id"] for c in jtag["channels"] if c["required"]],
            ["tdi", "tdo", "tck", "tms"],
        )

    def test_stacked_decoders_are_left_out(self):
        shown = decoders.parse_show(
            fixture("show_eeprom24xx.txt") + fixture("show_can.txt")
        )
        self.assertEqual([d["id"] for d in decoders.logic_decoders(shown)], ["can"])


class TestReadCatalog(unittest.TestCase):
    def test_crashing_decoder_is_skipped(self):
        run = fake_run(crash=("cc1101",))
        result = decoders.read_catalog(run=run)
        self.assertEqual(result["source"], "sigrok-cli")
        self.assertEqual(result["skipped"], ["cc1101"])
        ids = [d["id"] for d in result["decoders"]]
        self.assertEqual(ids, sorted(set(SHOWN) - {"eeprom24xx"}))
        shows = [c for c in run.calls if c[-1] == "--show"]
        self.assertEqual(len(shows), 3)

    def test_missing_sigrok_gives_the_builtin_catalog(self):
        result = decoders.read_catalog(sigrok="no-such-sigrok-cli")
        self.assertEqual(result["source"], "builtin")
        self.assertIn("cannot run", result["reason"])
        self.assertEqual([d["id"] for d in result["decoders"]], ["i2c", "spi", "uart"])

    def test_builtin_matches_the_recorded_output(self):
        shown = decoders.parse_show(
            "".join(fixture(f"show_{i}.txt") for i in ("i2c", "spi", "uart"))
        )
        builtin = decoders.builtin_catalog("test")
        self.assertEqual(builtin["decoders"], decoders.logic_decoders(shown))

    def test_capability_record(self):
        record = decoders.capability_record(catalog())
        self.assertEqual(record["id"], "sigrok")
        self.assertEqual(record["kind"], "decoders")
        self.assertEqual(record["name"], "sigrok-cli 0.7.2")
        self.assertEqual(record["detail"]["libsigrokdecode"], "0.5.3")
        self.assertEqual(record["detail"]["skipped"], ["cc1101"])
        json.dumps(record)  # it goes to Core as JSON

    def test_cache_reads_once(self):
        reads = []
        cache = decoders.CatalogCache(
            "no-such-sigrok-cli", reader=lambda s: reads.append(s) or {"decoders": []}
        )
        cache.get()
        cache.get()
        self.assertEqual(len(reads), 1)

    @unittest.skipUnless(
        shutil.which(os.environ.get("SIGROK_CLI", "sigrok-cli")),
        "sigrok-cli not installed",
    )
    def test_real_sigrok(self):
        result = decoders.read_catalog(os.environ.get("SIGROK_CLI", "sigrok-cli"))
        self.assertEqual(result["source"], "sigrok-cli")
        ids = {d["id"] for d in result["decoders"]}
        self.assertTrue({"uart", "spi", "i2c", "can", "onewire_link"} <= ids)
        self.assertNotIn("eeprom24xx", ids)
        self.assertGreater(len(ids), 50)


class TestRules(unittest.TestCase):
    def test_legacy_options(self):
        self.assertEqual(
            legacy_options(
                "uart", {"baud": 9600, "data_bits": 8, "parity": "none", "stop_bits": 2}
            ),
            {"baudrate": 9600, "data_bits": 8, "parity": "none", "stop_bits": 1.0},
        )
        self.assertEqual(
            legacy_options(
                "spi",
                {"mode": 3, "bit_order": "lsb_first", "cs_polarity": "active_high"},
            ),
            {
                "cpol": 1,
                "cpha": 1,
                "bitorder": "lsb-first",
                "cs_polarity": "active-high",
            },
        )
        self.assertEqual(legacy_options("i2c", {"address_bits": 7}), {})
        new = {"baudrate": 9600, "stop_bits": 1.0}
        self.assertEqual(legacy_options("uart", new), new)

    def test_defaults_are_filled_in_and_format_is_left_to_sr2es(self):
        options = check_options(catalog(), "uart", {"baudrate": 9600})
        self.assertEqual(options["baudrate"], 9600)
        self.assertEqual(options["parity"], "none")
        self.assertNotIn("format", options)

    def test_numbers_take_the_default_type(self):
        # JSON from a browser sends 1.0 as 1 and 75.0 as 75.
        options = check_options(catalog(), "uart", {"stop_bits": 1})
        self.assertIsInstance(options["stop_bits"], float)
        options = check_options(catalog(), "can", {"sample_point": 75})
        self.assertEqual(options["sample_point"], 75.0)
        with self.assertRaises(RuleError):
            check_options(catalog(), "can", {"nominal_bitrate": "fast"})

    def test_raw_takes_no_options(self):
        self.assertEqual(check_options(catalog(), "raw", {}), {})
        with self.assertRaises(RuleError):
            check_options(catalog(), "raw", {"x": 1})


class TestGenericPlan(unittest.TestCase):
    CONFIG: ClassVar[dict] = {
        "rate": "10M",
        "channels": [
            {
                "channel": 0,
                "name": "can_rx",
                "protocol": "can",
                "type": "can_rx",
                "bus_name": "car",
            },
        ],
        "buses": [
            {
                "bus_name": "car",
                "protocol": "can",
                "wires": {"can_rx": 0},
                "options": {"nominal_bitrate": 500000},
            },
        ],
    }

    def test_can_bus(self):
        plan, _ = build_plan(self.CONFIG, catalog())
        (bus,) = plan["buses"]
        self.assertEqual(bus["decoder_name"], "CAN")
        self.assertEqual(bus["options"]["nominal_bitrate"], 500000)
        self.assertEqual(bus["options"]["sample_point"], 70.0)
        self.assertEqual(plan["decode"], {"protocol": "raw"})

    def test_jtag_needs_every_required_wire(self):
        cfg = copy.deepcopy(self.CONFIG)
        cfg["channels"] = [
            {
                "channel": 0,
                "name": "tck",
                "protocol": "jtag",
                "type": "tck",
                "bus_name": "j",
            },
        ]
        cfg["buses"] = [{"bus_name": "j", "protocol": "jtag", "wires": {"tck": 0}}]
        with self.assertRaises(PlanError) as caught:
            build_plan(cfg, catalog())
        self.assertEqual(caught.exception.field, "buses.0.wires")
        self.assertIn("tdi", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
