"""Tests for the capture plan: channels against buses, rates and decoding.

Module: test_capture_plan
Purpose: Check ``capture_plan.build_plan()`` with the same rules as Core's
    channel screen (docs/proposals/node-channel-config/). Pure functions, no
    files and no pi5la.
Owner: node

Plain unittest, so it runs with ``python3 <file>`` as well as pytest.
"""

import copy
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from capture_plan import PlanError, block_size, build_plan, rate_hz


def channel(number, name, protocol, kind, bus):
    return {
        "channel": number,
        "name": name,
        "protocol": protocol,
        "type": kind,
        "bus_name": bus,
    }


UART = {"baud": 115200, "data_bits": 8, "parity": "none", "stop_bits": 1}
SPI = {"mode": 0, "bit_order": "msb_first", "cs_polarity": "active_low"}

# The example from POC 1: a UART console and an SPI flash on ch0-ch3.
CONFIG = {
    "rate": "50M",
    "gap": "100ms",
    "pre": "10ms",
    "post": "50ms",
    "channels": [
        channel(0, "console_rx", "uart", "rx", "console"),
        channel(1, "console_tx", "uart", "tx", "console"),
        channel(2, "flash_clk", "spi", "clk", "flash"),
        channel(3, "flash_mosi", "spi", "mosi", "flash"),
    ],
    "buses": [
        {
            "bus_name": "console",
            "protocol": "uart",
            "wires": {"rx": 0, "tx": 1},
            "options": UART,
        },
        {
            "bus_name": "flash",
            "protocol": "spi",
            "wires": {"clk": 2, "mosi": 3},
            "options": SPI,
        },
    ],
}


def config(**changes):
    result = copy.deepcopy(CONFIG)
    result.update(changes)
    return result


class TestRates(unittest.TestCase):
    def test_rate_hz_reads_suffixes(self):
        self.assertEqual(rate_hz("50M"), 50_000_000)
        self.assertEqual(rate_hz("500k"), 500_000)
        self.assertEqual(rate_hz("2.5M"), 2_500_000)
        self.assertEqual(rate_hz("1000"), 1000)

    def test_block_size_follows_the_highest_channel(self):
        self.assertEqual(block_size([0]), 1)
        self.assertEqual(block_size([1]), 2)
        self.assertEqual(block_size([0, 3]), 4)
        self.assertEqual(block_size([0, 4]), 8)
        self.assertEqual(block_size([7]), 8)

    def test_limits_follow_the_block(self):
        plan, _ = build_plan(config(rate="100M"))
        self.assertEqual(plan["width"], 4)
        with self.assertRaises(PlanError) as caught:
            build_plan(config(rate="200M"))
        self.assertEqual(caught.exception.field, "rate")
        self.assertIn("100 MSa/s", str(caught.exception))

    def test_eight_channels_stop_at_50_msa(self):
        reset = channel(7, "reset", "raw", "level", "reset")
        bus = {
            "bus_name": "reset",
            "protocol": "raw",
            "wires": {"level": 7},
            "options": {},
        }
        wide = config(
            channels=CONFIG["channels"] + [reset], buses=CONFIG["buses"] + [bus]
        )
        plan, _ = build_plan(wide)
        self.assertEqual(plan["width"], 8)
        with self.assertRaises(PlanError):
            build_plan(dict(wide, rate="100M"))

    def test_rate_must_be_a_whole_divider(self):
        for rate in ("3M", "6M", "30M"):
            with self.subTest(rate=rate), self.assertRaises(PlanError) as caught:
                build_plan(config(rate=rate))
            self.assertIn("whole number", str(caught.exception))
        for rate in ("1M", "4M", "25M", "40M", "50M"):
            with self.subTest(rate=rate):
                build_plan(config(rate=rate))


class TestWiring(unittest.TestCase):
    def assertPlanError(self, field, cfg):
        with self.assertRaises(PlanError) as caught:
            build_plan(cfg)
        self.assertEqual(caught.exception.field, field)
        return caught.exception

    def test_example_plan(self):
        plan, _ = build_plan(CONFIG)
        self.assertEqual(plan["width"], 4)
        self.assertEqual(plan["base_gpio"], 2)
        self.assertEqual(plan["gpio"], {"0": 2, "1": 3, "2": 4, "3": 5})
        self.assertEqual(plan["rate_hz"], 50_000_000)
        self.assertEqual([b["bus_name"] for b in plan["buses"]], ["console", "flash"])
        self.assertEqual(plan["buses"][0]["decoder_name"], "UART")
        # Options saved before D-40 come out under sigrok's names.
        self.assertEqual(plan["buses"][0]["options"]["baudrate"], 115200)
        self.assertEqual(plan["buses"][1]["options"]["cpol"], 0)
        self.assertEqual(plan["buses"][1]["options"]["bitorder"], "msb-first")
        self.assertEqual(plan["version"], 2)

    def test_channel_listed_twice(self):
        channels = CONFIG["channels"] + [channel(0, "again", "uart", "rx", "console")]
        self.assertPlanError("channels.4.channel", config(channels=channels))

    def test_type_must_belong_to_protocol(self):
        channels = copy.deepcopy(CONFIG["channels"])
        channels[0]["type"] = "clk"
        error = self.assertPlanError("channels.0.type", config(channels=channels))
        self.assertIn("rx, tx", str(error))

    def test_channel_on_unknown_bus(self):
        channels = copy.deepcopy(CONFIG["channels"])
        channels[3]["bus_name"] = "eeprom"
        self.assertPlanError("channels.3.bus_name", config(channels=channels))

    def test_protocol_must_match_bus(self):
        channels = copy.deepcopy(CONFIG["channels"])
        channels[2]["protocol"] = "uart"
        channels[2]["type"] = "rx"
        self.assertPlanError("channels.2.protocol", config(channels=channels))

    def test_two_channels_of_one_type(self):
        channels = copy.deepcopy(CONFIG["channels"])
        channels[3]["type"] = "clk"
        error = self.assertPlanError("channels.3.type", config(channels=channels))
        self.assertIn("ch2 and ch3", str(error))

    def test_wires_must_match_channels(self):
        buses = copy.deepcopy(CONFIG["buses"])
        buses[1]["wires"] = {"clk": 2, "mosi": 4}
        self.assertPlanError("buses.1.wires", config(buses=buses))

    def test_bus_without_channels(self):
        extra = {
            "bus_name": "spare",
            "protocol": "raw",
            "wires": {"level": 6},
            "options": {},
        }
        self.assertPlanError("buses.2", config(buses=CONFIG["buses"] + [extra]))

    def test_required_types(self):
        channels = [channel(0, "sda", "i2c", "sda", "sensor")]
        buses = [
            {
                "bus_name": "sensor",
                "protocol": "i2c",
                "wires": {"sda": 0},
                "options": {"address_bits": 7},
            }
        ]
        error = self.assertPlanError(
            "buses.0.wires", config(channels=channels, buses=buses)
        )
        self.assertIn("scl", str(error))

    def test_protocol_must_be_a_known_decoder(self):
        channels = [channel(0, "bus", "can", "can_rx", "car")]
        buses = [{"bus_name": "car", "protocol": "can", "wires": {"can_rx": 0},
                  "options": {}}]
        error = self.assertPlanError(
            "channels.0.protocol", config(channels=channels, buses=buses)
        )
        self.assertIn("no decoder can", str(error))

    def test_unknown_option_is_refused(self):
        buses = copy.deepcopy(CONFIG["buses"])
        buses[1]["options"] = {"cpol": 0, "speed": 9}
        error = self.assertPlanError("buses.1.options", config(buses=buses))
        self.assertIn("no option speed", str(error))

    def test_option_value_must_be_a_choice(self):
        buses = copy.deepcopy(CONFIG["buses"])
        buses[0]["options"] = {"baudrate": 9600, "parity": "mark"}
        error = self.assertPlanError("buses.0.options", config(buses=buses))
        self.assertIn("parity", str(error))

    def test_bus_listed_twice(self):
        self.assertPlanError("buses.1.bus_name", config(buses=[CONFIG["buses"][0]] * 2))


class TestDecodeChoice(unittest.TestCase):
    def test_one_uart_bus_is_decoded_on_rx(self):
        cfg = config(channels=CONFIG["channels"][:2], buses=CONFIG["buses"][:1])
        plan, warnings = build_plan(cfg)
        self.assertEqual(
            plan["decode"],
            {"protocol": "uart", "bus_name": "console", "channel": 0, "baud": 115200},
        )
        self.assertEqual(warnings, [])

    def test_uart_with_a_raw_bus_still_decodes_uart(self):
        channels = [
            channel(0, "rx", "uart", "rx", "console"),
            channel(1, "reset", "raw", "level", "reset"),
        ]
        buses = [
            {
                "bus_name": "console",
                "protocol": "uart",
                "wires": {"rx": 0},
                "options": UART,
            },
            {
                "bus_name": "reset",
                "protocol": "raw",
                "wires": {"level": 1},
                "options": {},
            },
        ]
        plan, warnings = build_plan(config(channels=channels, buses=buses))
        self.assertEqual(plan["decode"]["protocol"], "uart")
        self.assertEqual(warnings, [])

    def test_framing_is_kept_in_the_plan(self):
        options = dict(UART, parity="even")
        cfg = config(
            channels=CONFIG["channels"][:1],
            buses=[
                {
                    "bus_name": "console",
                    "protocol": "uart",
                    "wires": {"rx": 0},
                    "options": options,
                }
            ],
        )
        plan, warnings = build_plan(cfg)
        self.assertEqual(plan["buses"][0]["options"]["parity"], "even")
        self.assertEqual(warnings, [])

    def test_several_buses_record_raw_in_the_sidecar(self):
        plan, warnings = build_plan(CONFIG)
        self.assertEqual(plan["decode"], {"protocol": "raw"})
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()
