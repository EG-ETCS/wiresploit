"""Integration tests: sr2es and sigrok-cli on recorded and synthetic captures.

Run: python3 -m pytest node/capture/tests/integration
 or: python3 node/capture/tests/integration/test_decode.py

Cases run the real exporter/sr2es.py command line and check its event
documents against the fixture or the values encoded into a synthetic signal.
No Fluent Bit instance is involved: --fluent-bit-url is empty, so sr2es only
writes the NDJSON file.

TestUartSamples and TestSpiSamples need sigrok-cli and are skipped without
it. TestRawSamples runs separately and needs no decoder.

After an intended change to the document shape, rewrite the expected files
with PI5LA_UPDATE_EXPECTED=1 and review the diff before committing it.
"""

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES_DIR = os.path.join(HERE, "samples")
EXPECTED_DIR = os.path.join(HERE, "expected")
NODE_DIR = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
SR2ES = os.path.join(NODE_DIR, "exporter", "sr2es.py")

SIGROK_CLI = shutil.which("sigrok-cli")
NO_SIGROK = "sigrok-cli not found on PATH (sudo apt install sigrok-cli)"
UPDATE_EXPECTED = os.environ.get("PI5LA_UPDATE_EXPECTED") == "1"
TEST_NODE_ID = "test-node"
SYNTHETIC_START_NS = 1700000000000000000


def run_sr2es(sample, out_path):
    """Run sr2es on one sample; the empty URL disables forwarding.

    node_id and dut_id are given on the command line, so the developer's own
    node.conf or environment cannot change the documents or their event_id:
    ``--dut-id=`` means no DUT ID, whatever DUT_ID is set to.
    """
    argv = [
        sys.executable, SR2ES, os.path.join(SAMPLES_DIR, sample),
        "--out", out_path,
        "--fluent-bit-url=",                # empty: write the NDJSON, forward nothing
        "--node-id", TEST_NODE_ID,
        "--dut-id=",                        # empty: no dut_id in the documents
        "--sigrok", SIGROK_CLI or "sigrok-cli",
    ]
    return subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True, timeout=300)


def read_ndjson(path):
    """Read one event document per NDJSON line."""
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def load_sidecar(sample):
    with open(os.path.join(SAMPLES_DIR, sample + ".meta.json")) as f:
        return json.load(f)


def iso_from_ns(nanos):
    whole, rest = divmod(nanos, 1000000000)
    stamp = datetime.datetime.fromtimestamp(whole, datetime.timezone.utc)
    return "%s.%09dZ" % (stamp.strftime("%Y-%m-%dT%H:%M:%S"), rest)


class SampleTestCase(unittest.TestCase):
    """Runs sr2es into a temporary folder and compares with expected/."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="test_decode.")
        self.out = os.path.join(self.tmp, "out.ndjson")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def decode(self, sample):
        done = run_sr2es(sample, self.out)
        self.assertEqual(done.returncode, 0, "sr2es failed:\n" + done.stderr)
        return read_ndjson(self.out)

    def assert_identity(self, doc, session_id):
        """node_id and session_id are top level, dut_id absent, the ID in psf."""
        self.assertEqual(doc["node_id"], TEST_NODE_ID)
        self.assertEqual(doc["session_id"], session_id)
        self.assertNotIn("dut_id", doc)
        self.assertNotIn("event_id", doc)
        self.assertEqual(len(doc["psf"]["event_id"]), 64)

    def assert_matches_expected(self, sample, docs):
        path = os.path.join(EXPECTED_DIR, sample[:-len(".sr")] + ".docs.json")
        if UPDATE_EXPECTED:
            with open(path, "w") as f:
                json.dump(docs, f, indent=2, sort_keys=True)
                f.write("\n")
        with open(path) as f:
            expected = json.load(f)
        self.assertEqual(docs, expected)


class TestUartSamples(SampleTestCase):
    @classmethod
    def setUpClass(cls):
        if not SIGROK_CLI:
            raise unittest.SkipTest(NO_SIGROK)

    def test_uart_hello_decodes_to_one_hello_document(self):
        docs = self.decode("uart_hello.sr")
        self.assertEqual(len(docs), 1)
        doc = docs[0]
        # Checked against the sample's definition, not only against expected/.
        self.assertEqual(doc["protocol"], "UART")
        self.assertEqual(doc["payload_hex"], b"hello".hex())
        self.assertEqual(doc["length_bytes"], 5)
        self.assertEqual(doc["psf"]["text"], "hello")
        self.assertEqual(doc["psf"]["baud_rate"], 115200)
        self.assertFalse(doc["psf"]["framing_error"])
        self.assertEqual(doc["psf"]["file"], "uart_hello.sr")
        self.assert_identity(doc, "uart_hello.sr")
        self.assert_matches_expected("uart_hello.sr", docs)

    def test_all_idle_decodes_to_no_document_and_fails(self):
        done = run_sr2es("all_idle.sr", self.out)
        self.assertEqual(done.returncode, 1)
        self.assertIn("no messages decoded", done.stderr)
        self.assertFalse(os.path.exists(self.out))


@unittest.skipUnless(SIGROK_CLI, NO_SIGROK)
class TestSpiSamples(SampleTestCase):
    def write_bus_sample(self, name, samples, rate_mhz, **settings):
        """Write eight channels named GPIO2–9, as recorded by pi5la."""
        capture = os.path.join(self.tmp, name)
        metadata = (
            "[global]\nsigrok version=0.5.2\n\n[device 1]\n"
            f"capturefile=logic-1\ntotal probes=8\nsamplerate={rate_mhz} MHz\n"
            "total analog=0\nunitsize=1\n"
            + "".join("probe%d=GPIO%d\n" % (ch + 1, ch + 2) for ch in range(8))
        )
        with zipfile.ZipFile(capture, "w") as archive:
            archive.writestr("version", "2")
            archive.writestr("metadata", metadata)
            archive.writestr("logic-1", samples)
        with open(capture + ".meta.json", "w") as sidecar:
            json.dump(
                dict(settings, start_time_ns=SYNTHETIC_START_NS,
                     samplerate_hz=rate_mhz * 1000000, channels=8, base_gpio=2),
                sidecar,
            )
        return capture

    def test_full_duplex_spi_preserves_payloads_and_transfer_boundaries(self):
        samples = bytearray([8] * 20)  # clock low, chip select high
        expected = [("a500", "3cff"), ("55", "aa")]
        for mosi, miso in expected:
            samples.extend([0] * 10)
            for tx, rx in zip(bytes.fromhex(mosi), bytes.fromhex(miso)):
                for bit in range(7, -1, -1):
                    data = ((tx >> bit) & 1) * 2 | ((rx >> bit) & 1) * 4
                    samples.extend([data] * 4 + [data | 1] * 4)
            samples.extend([0] * 10 + [8] * 30)
        capture = self.write_bus_sample(
            "synthetic-spi.sr", samples, 1, protocol="spi",
            spi={"clk": 0, "mosi": 1, "miso": 2, "cs": 3},
        )

        docs = self.decode(capture)
        self.assertEqual([doc["protocol"] for doc in docs], ["SPI"] * 4)
        self.assertEqual(
            [(doc["psf"]["spi_direction"], doc["payload_hex"]) for doc in docs],
            [("mosi", "a500"), ("miso", "3cff"), ("mosi", "55"), ("miso", "aa")])
        self.assertLess(docs[0]["timestamp"], docs[2]["timestamp"])
        self.assert_identity(docs[0], "synthetic-spi.sr")

    def test_overlapping_uart_and_spi_share_one_sample_clock(self):
        rate_mhz, baud = 4, 115200
        rate_hz = rate_mhz * 1000000
        ns_per_sample = 1000000000 // rate_hz
        uart = bytearray([1] * 2048)  # CH0 high while idle
        spi = bytearray([8] * len(uart))  # CH3 (CS) high while idle
        uart_start = 160
        uart_payload = b"uart"
        bit_offset = 0
        for value in uart_payload:
            bits = [0] + [(value >> bit) & 1 for bit in range(8)] + [1]
            for level in bits:
                start = uart_start + round(bit_offset * rate_hz / baud)
                bit_offset += 1
                end = uart_start + round(bit_offset * rate_hz / baud)
                uart[start:end] = bytes([level]) * (end - start)

        # Both SPI transfers overlap UART. The first starts before UART, so
        # appending all UART events ahead of SPI would give the wrong order.
        half_clock = rate_hz // (2 * 250000)
        for start, mosi, miso in [(96, "a5007e", "3cff80"), (1200, "55f0", "aa0f")]:
            levels = bytearray(half_clock)
            for tx, rx in zip(bytes.fromhex(mosi), bytes.fromhex(miso)):
                for bit in range(7, -1, -1):
                    data = (((tx >> bit) & 1) << 2) | (((rx >> bit) & 1) << 4)
                    levels.extend(bytes([data]) * half_clock)
                    levels.extend(bytes([data | 2]) * half_clock)
            levels.extend(bytes(half_clock))  # clock low before CS deasserts
            spi[start:start + len(levels)] = levels

        capture = self.write_bus_sample(
            "uart-spi.sr", bytes(u | s for u, s in zip(uart, spi)), rate_mhz,
            protocol="uart-spi", decode_channel=0, baud=baud,
            spi={"clk": 1, "mosi": 2, "cs": 3, "miso": 4, "mode": 0},
        )
        docs = self.decode(capture)
        self.assertEqual(
            [(doc["protocol"], doc["psf"]["channel"], doc["psf"].get("spi_direction"),
              doc["payload_hex"]) for doc in docs],
            [("SPI", 2, "mosi", "a5007e"), ("SPI", 4, "miso", "3cff80"),
             ("UART", 0, None, uart_payload.hex()),
             ("SPI", 2, "mosi", "55f0"), ("SPI", 4, "miso", "aa0f")],
        )
        self.assertEqual([doc["psf"]["gpio"] for doc in docs], [4, 6, 2, 4, 6])
        first_spi, _, uart_event, second_spi, _ = (doc["psf"] for doc in docs)
        self.assertEqual((first_spi["start_sample"], first_spi["end_sample"]), (96, 496))
        self.assertEqual((second_spi["start_sample"], second_spi["end_sample"]), (1200, 1472))
        self.assertLess(uart_event["start_sample"], first_spi["end_sample"])
        self.assertGreater(uart_event["end_sample"], second_spi["start_sample"])
        for doc in docs:
            self.assert_identity(doc, "uart-spi.sr")
            self.assertEqual(
                doc["timestamp"],
                iso_from_ns(SYNTHETIC_START_NS + doc["psf"]["start_sample"] * ns_per_sample),
            )


class TestRawSamples(SampleTestCase):
    def test_two_bursts_raw_gives_one_document_at_the_first_edge(self):
        docs = self.decode("two_bursts.sr")
        self.assertEqual(len(docs), 1)
        doc = docs[0]
        meta = load_sidecar("two_bursts.sr")
        self.assertEqual(doc["protocol"], "RAW")
        self.assertEqual(doc["timestamp"], iso_from_ns(meta["first_edge_time_ns"]))
        self.assertEqual(doc["duration"], meta["samples"] * 1000)    # 1 MSa/s
        self.assertEqual(doc["psf"]["edges"], 4)
        self.assertEqual(doc["psf"]["active_channels"], [0])
        self.assert_identity(doc, "two_bursts.sr")
        self.assert_matches_expected("two_bursts.sr", docs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
