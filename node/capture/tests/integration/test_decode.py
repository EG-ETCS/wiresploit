"""Integration tests: sr2es and sigrok-cli on the committed sample captures.

Run: python3 -m pytest node/capture/tests/integration
 or: python3 node/capture/tests/integration/test_decode.py

Each case runs the real exporter/sr2es.py command line on a file in samples/
and compares the event documents it writes with expected/<sample>.docs.json.
No Fluent Bit instance is involved: --fluent-bit-url is empty, so sr2es only
writes the NDJSON file.

TestUartSamples needs sigrok-cli and is skipped without it. TestRawSamples
never runs a decoder, so it always runs. ctest runs the two classes as
separate tests (test_decode_raw, test_decode_uart), so a skipped decoder
never hides a failure in the raw case.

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

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES_DIR = os.path.join(HERE, "samples")
EXPECTED_DIR = os.path.join(HERE, "expected")
NODE_DIR = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
SR2ES = os.path.join(NODE_DIR, "exporter", "sr2es.py")

SIGROK_CLI = shutil.which("sigrok-cli")
NO_SIGROK = "sigrok-cli not found on PATH (sudo apt install sigrok-cli)"
UPDATE_EXPECTED = os.environ.get("PI5LA_UPDATE_EXPECTED") == "1"
TEST_NODE_ID = "test-node"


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
