"""Tests for sr2es decoding every bus of a burst from a capture plan (D-34).

Module: test_sr2es_plan
Purpose: Check plan-driven decoding of UART, SPI, I2C and raw buses. The unit
    tests replay annotation lines recorded from sigrok-cli 0.7.2. The
    integration test draws bursts with srgen and runs the real sigrok-cli; it
    is skipped when none is found (set SIGROK_CLI to point at one).
Owner: node

Run: python3 -m pytest node/exporter/tests
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from typing import ClassVar
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import sr2es
from srgen import Burst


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

# UART console on ch0-1, SPI flash on ch2-5, I2C EEPROM on ch6-7.
PLAN = {
    "version": 1,
    "rate": "4M",
    "rate_hz": 4_000_000,
    "width": 8,
    "base_gpio": 2,
    "channels": [
        channel(0, "console_rx", "uart", "rx", "console"),
        channel(1, "console_tx", "uart", "tx", "console"),
        channel(2, "flash_clk", "spi", "clk", "flash"),
        channel(3, "flash_mosi", "spi", "mosi", "flash"),
        channel(4, "flash_miso", "spi", "miso", "flash"),
        channel(5, "flash_cs", "spi", "cs", "flash"),
        channel(6, "eeprom_scl", "i2c", "scl", "eeprom"),
        channel(7, "eeprom_sda", "i2c", "sda", "eeprom"),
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
            "wires": {"clk": 2, "mosi": 3, "miso": 4, "cs": 5},
            "options": SPI,
        },
        {
            "bus_name": "eeprom",
            "protocol": "i2c",
            "wires": {"scl": 6, "sda": 7},
            "options": {"address_bits": 7},
        },
    ],
}

# What sigrok-cli 0.7.2 printed for srgen's demo burst, per run.
RECORDED = {
    ("uart", "rx-data"): [
        "835-1113 uart-1: 6C",
        "1185-1463 uart-1: 6F",
        "1535-1813 uart-1: 67",
    ],
    ("uart", "tx-data"): [
        "3035-3313 uart-1: 72",
        "3420-3698 uart-1: 6F",
        "40000-40278 uart-1: 74",
    ],
    ("spi", "mosi-transfer"): ["5340-5548 spi-1: 9F 00 00 00"],
    ("spi", "miso-transfer"): ["5340-5548 spi-1: 00 EF 40 18"],
    ("i2c", "start"): [
        "6376-6376 i2c-1: Start",
        "6696-6736 i2c-1: Write",
        "6416-6696 i2c-1: Address write: 50",
        "6736-6776 i2c-1: ACK",
        "6776-7096 i2c-1: Data write: 00",
        "7096-7136 i2c-1: ACK",
        "7516-7516 i2c-1: Stop",
        "8356-8356 i2c-1: Start",
        "8396-8676 i2c-1: Address read: 50",
        "8716-8756 i2c-1: ACK",
        "8756-9076 i2c-1: Data read: A5",
        "9076-9116 i2c-1: ACK",
        "9116-9436 i2c-1: Data read: 5A",
        "9436-9476 i2c-1: NACK",
        "9496-9496 i2c-1: Stop",
    ],
}


def fake_sigrok(path, decoder, pins, options, classes, sigrok):
    if classes is None:
        return RECORDED.get((decoder, None), [])
    return RECORDED.get((decoder, classes[0]), [])


# What a generic run could print for a CAN frame: bits, fields and a break.
RECORDED[("can", None)] = [
    "100-108 can-1: Start of frame",
    "108-116 can-1: 0",
    "108-196 can-1: Identifier: 291 (0x123)",
    "200-232 can-1: DLC: 1",
    "232-296 can-1: Data byte 0: 0x11",
    "5000-5008 can-1: Start of frame",
    "5008-5096 can-1: Identifier: 292 (0x124)",
]


class Opts:
    """Stand-in for the parsed command line."""

    protocol = "uart"
    baud = 115200
    channel = 0
    base_gpio = 2
    gap_bytes = 10.0
    uart_type = "TTL-3V3"
    port = None
    fluent_bit_url = None
    sigrok = "sigrok-cli"
    current_file = ""
    node_id = "pi5la-02"
    session_id = None
    dut_id = None


class PlanFolder(unittest.TestCase):
    """A session folder with one burst sidecar (and an empty .sr) and a plan."""

    plan: ClassVar[dict] = PLAN

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sr2es-plan-")
        self.folder = os.path.join(self.tmp, "S-3f9a1c2b7d4e")
        os.makedirs(self.folder)
        self.sr = os.path.join(self.folder, "burst-0001.sr")
        open(self.sr, "wb").close()
        with open(self.sr + ".meta.json", "w") as f:
            json.dump(
                {
                    "samplerate_hz": 4_000_000,
                    "channels": 8,
                    "base_gpio": 2,
                    "burst": "burst-0001.sr",
                    "samples": 50_000,
                    "start_time_ns": 1_765_000_000_000_000_000,
                    "first_edge_time_ns": 1_765_000_000_000_200_000,
                    "protocol": "raw",
                    "dut_id": "router-a",
                    "active_channels": [0, 1, 2, 3, 4, 5, 6, 7],
                },
                f,
            )
        self.write_plan(self.plan)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_plan(self, plan):
        with open(os.path.join(self.folder, "capture_plan.json"), "w") as f:
            json.dump(plan, f)

    def documents(self):
        with mock.patch.object(sr2es, "run_sigrok", side_effect=fake_sigrok):
            return sr2es.documents_for(self.sr, Opts())


class TestPlanDecoding(PlanFolder):
    def test_every_bus_is_decoded_in_time_order(self):
        docs = self.documents()
        summary = [
            (
                d["protocol"],
                d["psf"]["bus_name"],
                d["psf"]["direction"],
                d["payload_hex"],
            )
            for d in docs
        ]
        self.assertEqual(
            summary,
            [
                ("UART", "console", "rx", "6c6f67"),
                ("UART", "console", "tx", "726f"),
                ("SPI", "flash", "mosi", "9f000000"),
                ("SPI", "flash", "miso", "00ef4018"),
                ("I2C", "eeprom", "write", "00"),
                ("I2C", "eeprom", "read", "a55a"),
                ("UART", "console", "tx", "74"),
            ],
        )

    def test_identity_and_channel_names(self):
        doc = self.documents()[0]
        self.assertEqual(doc["session_id"], "S-3f9a1c2b7d4e")
        self.assertEqual(doc["dut_id"], "router-a")
        self.assertEqual(doc["node_id"], "pi5la-02")
        psf = doc["psf"]
        self.assertEqual(psf["channel"], 0)
        self.assertEqual(psf["gpio"], 2)
        self.assertEqual(psf["port"], "console_rx")
        self.assertEqual(psf["uart_rx_channel"], 0)
        self.assertEqual(psf["uart_tx_channel"], 1)
        self.assertEqual(psf["channel_names"], "ch0=console_rx,ch1=console_tx")
        self.assertEqual(psf["baud_rate"], 115200)
        self.assertTrue(psf["event_id"])

    def test_spi_fields(self):
        mosi = next(d for d in self.documents() if d["psf"].get("direction") == "mosi")
        self.assertEqual(mosi["psf"]["channel"], 3)
        self.assertEqual(mosi["psf"]["spi_mode"], 0)
        self.assertEqual(mosi["psf"]["spi_cs_channel"], 5)
        self.assertEqual(mosi["length_bytes"], 4)

    def test_i2c_transactions(self):
        reads = [d for d in self.documents() if d["psf"].get("i2c_rw") == "read"]
        self.assertEqual(len(reads), 1)
        psf = reads[0]["psf"]
        self.assertEqual(psf["i2c_address"], "0x50")
        self.assertEqual(psf["i2c_nack_count"], 1)
        self.assertEqual(psf["channel"], 7)
        self.assertEqual(reads[0]["timestamp"], "2025-12-06T05:46:40.002089000Z")

    def test_a_long_silence_starts_a_new_message(self):
        tx = [d for d in self.documents() if d["psf"].get("direction") == "tx"]
        self.assertEqual([d["payload_hex"] for d in tx], ["726f", "74"])

    def test_event_ids_are_stable(self):
        first = [d["psf"]["event_id"] for d in self.documents()]
        again = [d["psf"]["event_id"] for d in self.documents()]
        self.assertEqual(first, again)
        self.assertEqual(len(set(first)), len(first))

    def test_samples_are_dropped_once_shipped_when_something_decodes(self):
        self.assertFalse(sr2es.plan_keeps_samples(PLAN))
        raw_only = dict(
            PLAN,
            buses=[
                {
                    "bus_name": "reset",
                    "protocol": "raw",
                    "wires": {"level": 7},
                    "options": {},
                }
            ],
        )
        self.assertTrue(sr2es.plan_keeps_samples(raw_only))

    def test_preview_names_every_protocol(self):
        docs = self.documents()
        path = sr2es.write_preview(self.sr, docs)
        with open(path) as f:
            self.assertEqual(json.load(f)["protocol"], "UART + SPI + I2C")


class TestRawBus(PlanFolder):
    plan: ClassVar[dict] = dict(
        PLAN,
        channels=[channel(7, "reset", "raw", "level", "reset")],
        buses=[
            {
                "bus_name": "reset",
                "protocol": "raw",
                "wires": {"level": 7},
                "options": {},
            }
        ],
    )

    def test_raw_bus_gives_one_document_when_its_channel_moved(self):
        docs = self.documents()
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0]["protocol"], "RAW")
        self.assertEqual(docs[0]["psf"]["bus_name"], "reset")
        self.assertEqual(docs[0]["psf"]["port"], "reset")
        self.assertEqual(docs[0]["psf"]["channel"], 7)

    def test_quiet_raw_channel_gives_nothing(self):
        with open(self.sr + ".meta.json") as f:
            meta = json.load(f)
        meta["active_channels"] = [0]
        with open(self.sr + ".meta.json", "w") as f:
            json.dump(meta, f)
        self.assertEqual(self.documents(), [])


class TestPlanErrors(PlanFolder):
    def test_generic_decoder_groups_annotations(self):
        plan = {
            "version": 2,
            "base_gpio": 2,
            "channels": [channel(0, "can_rx", "can", "can_rx", "car")],
            "buses": [{"bus_name": "car", "protocol": "can", "wires": {"can_rx": 0},
                       "decoder_name": "CAN", "options": {"nominal_bitrate": 500000}}],
        }
        self.write_plan(plan)
        docs = self.documents()
        self.assertEqual([d["protocol"] for d in docs], ["CAN", "CAN"])
        psf = docs[0]["psf"]
        self.assertEqual(psf["decoder"], "can")
        self.assertEqual(psf["annotations"][:2], ["Start of frame", "Identifier: 291 (0x123)"])
        self.assertNotIn("0", psf["annotations"])
        self.assertEqual(psf["can_can_rx_channel"], 0)

    def test_version_1_options_are_converted(self):
        plan = sr2es.load_plan(self.sr)
        uart, spi, i2c = (bus["options"] for bus in plan["buses"])
        self.assertEqual(uart["baudrate"], 115200)
        self.assertNotIn("baud", uart)
        self.assertEqual((spi["cpol"], spi["cpha"], spi["bitorder"]), (0, 0, "msb-first"))
        self.assertEqual(i2c, {})

    def test_unknown_plan_version_is_an_error(self):
        self.write_plan(dict(PLAN, version=99))
        with self.assertRaises(sr2es.Error):
            self.documents()

    def test_bus_beyond_the_recorded_channels_is_an_error(self):
        with open(self.sr + ".meta.json") as f:
            meta = json.load(f)
        meta["channels"] = 4
        with open(self.sr + ".meta.json", "w") as f:
            json.dump(meta, f)
        with self.assertRaises(sr2es.Error) as caught:
            self.documents()
        self.assertIn("recorded 4 channel", str(caught.exception))

    def test_no_plan_keeps_the_sidecar_protocol(self):
        os.unlink(os.path.join(self.folder, "capture_plan.json"))
        self.assertIsNone(sr2es.load_plan(self.sr))


class TestSigrokArguments(unittest.TestCase):
    def test_spi_options_and_pins(self):
        calls = []

        def record(path, decoder, pins, options, classes, sigrok):
            calls.append((decoder, pins, options, classes))
            return []

        with mock.patch.object(sr2es, "run_sigrok", side_effect=record):
            sr2es.decode_bus(
                "b.sr",
                dict(
                    PLAN["buses"][1],
                    options={"cpol": 1, "cpha": 1, "bitorder": "lsb-first",
                             "cs_polarity": "active-low"},
                ),
                2,
                "sigrok-cli",
            )
        _, pins, options, classes = calls[0]
        self.assertEqual(
            pins, {"clk": "GPIO4", "mosi": "GPIO5", "miso": "GPIO6", "cs": "GPIO7"}
        )
        self.assertEqual(options["cpol"], 1)
        self.assertEqual(options["cpha"], 1)
        self.assertEqual(options["bitorder"], "lsb-first")
        self.assertEqual(classes[0], "mosi-transfer")
        self.assertEqual(calls[1][3][0], "miso-transfer")

    def test_spi_without_cs_reads_bytes(self):
        bus = {
            "bus_name": "f",
            "protocol": "spi",
            "wires": {"clk": 0, "mosi": 1},
            "options": SPI,
        }
        calls = []
        with mock.patch.object(
            sr2es, "run_sigrok", side_effect=lambda *a: calls.append(a[4]) or []
        ):
            sr2es.decode_bus("b.sr", bus, 2, "sigrok-cli")
        self.assertEqual(calls, [["mosi-data", "warnings"]])

    def test_uart_framing_reaches_sigrok(self):
        bus = dict(PLAN["buses"][0], options=dict(UART, parity="even", stop_bits=2))
        seen = {}
        with mock.patch.object(
            sr2es, "run_sigrok", side_effect=lambda *a: seen.update(a[3]) or []
        ):
            sr2es.decode_bus("b.sr", bus, 2, "sigrok-cli")
        self.assertEqual(seen["parity"], "even")
        self.assertEqual(seen["stop_bits"], "2.0")


def find_sigrok():
    """sigrok-cli to test against: SIGROK_CLI, else one on PATH, else None."""
    command = os.environ.get("SIGROK_CLI") or shutil.which("sigrok-cli")
    if not command:
        return None
    try:
        subprocess.run(
            [command, "--version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return command


SIGROK = find_sigrok()


@unittest.skipIf(SIGROK is None, "sigrok-cli not found (set SIGROK_CLI)")
class TestRealSigrok(unittest.TestCase):
    """srgen draws the bursts; the real sigrok-cli decodes them."""

    def setUp(self):
        # Under the system temp folder, which a sigrok in a container also
        # sees when the folder is mounted at the same path.
        base = os.environ.get("SR2ES_TEST_TMP") or None
        self.tmp = tempfile.mkdtemp(prefix="sr2es-real-", dir=base)
        self.folder = os.path.join(self.tmp, "S-real")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def decode(self, burst, plan):
        sr = burst.write(self.folder, 1, dut_id="router-a")
        with open(os.path.join(self.folder, "capture_plan.json"), "w") as f:
            json.dump(plan, f)
        opts = Opts()
        opts.sigrok = SIGROK
        return sr2es.documents_for(sr, opts)

    def test_uart_spi_and_i2c_in_one_burst(self):
        burst = Burst(4_000_000, 8)
        burst.idle_low(2, 3, 4)
        burst.uart(0, b"login: ")
        burst.uart(1, b"root\r\n")
        burst.spi(
            clk=2,
            mosi=3,
            miso=4,
            cs=5,
            data=b"\x9f\x00\x00\x00",
            reply=b"\x00\xef\x40\x18",
        )
        burst.i2c(scl=6, sda=7, address=0x50, data=b"\x00\x10")
        burst.i2c(scl=6, sda=7, address=0x50, data=b"\xa5\x5a", read=True)
        docs = self.decode(burst, PLAN)
        got = [
            (d["protocol"], d["psf"]["direction"], bytes.fromhex(d["payload_hex"]))
            for d in docs
        ]
        self.assertEqual(
            got,
            [
                ("UART", "rx", b"login: "),
                ("UART", "tx", b"root\r\n"),
                ("SPI", "mosi", b"\x9f\x00\x00\x00"),
                ("SPI", "miso", b"\x00\xef\x40\x18"),
                ("I2C", "write", b"\x00\x10"),
                ("I2C", "read", b"\xa5\x5a"),
            ],
        )
        self.assertEqual(docs[-1]["psf"]["i2c_address"], "0x50")

    def test_uart_parity_and_stop_bits(self):
        burst = Burst(4_000_000, 1)
        burst.uart(0, b"AT\r\n", parity="even", stop_bits=2)
        plan = {
            "version": 1,
            "base_gpio": 2,
            "channels": [channel(0, "rx", "uart", "rx", "modem")],
            "buses": [
                {
                    "bus_name": "modem",
                    "protocol": "uart",
                    "wires": {"rx": 0},
                    "options": dict(UART, parity="even", stop_bits=2),
                }
            ],
        }
        docs = self.decode(burst, plan)
        self.assertEqual([bytes.fromhex(d["payload_hex"]) for d in docs], [b"AT\r\n"])
        self.assertFalse(docs[0]["psf"]["error"])

    def test_spi_without_chip_select(self):
        burst = Burst(4_000_000, 2)
        burst.idle_low(0, 1)
        burst.spi(clk=0, mosi=1, data=b"\x03\x00\x10\x00")
        plan = {
            "version": 1,
            "base_gpio": 2,
            "channels": [
                channel(0, "clk", "spi", "clk", "flash"),
                channel(1, "mosi", "spi", "mosi", "flash"),
            ],
            "buses": [
                {
                    "bus_name": "flash",
                    "protocol": "spi",
                    "wires": {"clk": 0, "mosi": 1},
                    "options": SPI,
                }
            ],
        }
        docs = self.decode(burst, plan)
        self.assertEqual(
            [bytes.fromhex(d["payload_hex"]) for d in docs], [b"\x03\x00\x10\x00"]
        )

    def test_version_2_plan_with_sigrok_options(self):
        burst = Burst(4_000_000, 1)
        burst.uart(0, b"AT\r\n", baud=9600, parity="odd")
        plan = {
            "version": 2,
            "base_gpio": 2,
            "channels": [channel(0, "rx", "uart", "rx", "modem")],
            "buses": [{
                "bus_name": "modem", "protocol": "uart", "wires": {"rx": 0},
                "decoder_name": "UART",
                "options": {"baudrate": 9600, "data_bits": 8, "parity": "odd",
                            "stop_bits": 1.0, "bit_order": "lsb-first"},
            }],
        }
        docs = self.decode(burst, plan)
        self.assertEqual([bytes.fromhex(d["payload_hex"]) for d in docs], [b"AT\r\n"])
        self.assertEqual(docs[0]["psf"]["baud_rate"], 9600)
        self.assertEqual(docs[0]["psf"]["stop_bits"], 1)

    def test_generic_decoder(self):
        """A decoder sr2es has no description for: UART with its description
        taken away, so the real sigrok-cli prints every annotation class."""
        burst = Burst(4_000_000, 1)
        burst.uart(0, b"OK")
        plan = {
            "version": 2,
            "base_gpio": 2,
            "channels": [channel(0, "rx", "uart", "rx", "modem")],
            "buses": [{
                "bus_name": "modem", "protocol": "uart", "wires": {"rx": 0},
                "decoder_name": "UART",
                "options": {"baudrate": 115200},
            }],
        }
        with mock.patch.dict(sr2es.BUS_DECODERS, clear=True):
            docs = self.decode(burst, plan)
        self.assertEqual(len(docs), 1)
        psf = docs[0]["psf"]
        self.assertEqual(psf["decoder"], "uart")
        self.assertEqual(bytes.fromhex(docs[0]["payload_hex"]), b"OK")
        self.assertIn("4F", psf["annotations"])
        self.assertIn("Start bit", psf["annotations"])


if __name__ == "__main__":
    unittest.main()
