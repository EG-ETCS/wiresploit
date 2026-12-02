"""Unit tests for exporter/sr2es.py. Run: python3 -m pytest node/exporter/tests"""

import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import sr2es

URL = "http://fluent-bit.example:9880/wiresploit.events"


def make_event(n, pad=0):
    """A valid event document with its psf.event_id; pad adds payload hex."""
    event = {"timestamp": "2026-01-01T00:00:%02d.000000000Z" % (n % 60),
             "node_id": "test-node", "session_id": "test-session", "dut_id": "test-dut",
             "duration": 0,
             "event_type": "onboard", "protocol": "RAW", "length_bytes": 0,
             "payload_hex": "ab" * pad, "psf": {"burst": "b%d" % n}}
    return sr2es.stamp_event_id(event)


class Response:
    """Stand-in for the object urlopen returns."""

    def __init__(self, status=201):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def getcode(self):
        return self.status


class Recorder:
    """Stand-in for urlopen: records each request and plays back outcomes.

    Each outcome is an HTTP status to answer with, or an exception to raise.
    Once the outcomes run out every request is answered with 201.
    """

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        outcome = self.outcomes.pop(0) if self.outcomes else 201
        if isinstance(outcome, BaseException):
            raise outcome
        return Response(outcome)

    def documents(self):
        """The JSON document each request carried, in request order."""
        return [json.loads(r.data.decode("utf-8")) for r in self.requests]


def http_error(code, reason="", body=b""):
    return urllib.error.HTTPError("http://fluent-bit", code, reason, {},
                                  io.BytesIO(body))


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
    current_file = "/captures/cap.sr"
    node_id = None
    session_id = None
    dut_id = None


def ids_opts(node_id="bench-node", session_id="mon-20260921-112520", dut_id="dut-7"):
    """Opts with the three identity fields set."""
    opts = Opts()
    opts.node_id, opts.session_id, opts.dut_id = node_id, session_id, dut_id
    return opts


class TestParsing(unittest.TestCase):
    def test_annotation_lines_with_class(self):
        lines = [
            "sigrok-cli 0.7.2",                       # header, ignored
            "100-1000 uart-1: rx-data: 68",
            "1100-2000 uart-1: rx-data: 65",
            "not an annotation",
            "2100-3000 uart-1: rx-packet-error: frame error",
        ]
        events = sr2es.parse_annotations(lines)
        self.assertEqual(len(events), 3)
        self.assertEqual(events[0], {"start": 100, "end": 1000, "byte": 0x68,
                                     "error": False, "text": "68"})
        self.assertTrue(events[2]["error"])

    def test_annotation_lines_without_class(self):
        """sigrok 0.7 on the Pi prints no class name: '20018-20157 uart-1: 68'."""
        lines = [
            "20018-20157 uart-1: 68",
            "20191-20330 uart-1: 6C",                 # uppercase hex
            "20365-20504 uart-1: frame error",
        ]
        events = sr2es.parse_annotations(lines)
        self.assertEqual(len(events), 3)
        self.assertEqual(events[0]["byte"], 0x68)
        self.assertEqual(events[0]["start"], 20018)
        self.assertEqual(events[1]["byte"], 0x6C)
        self.assertTrue(events[2]["error"])
        self.assertIsNone(events[2]["byte"])

    def test_out_of_order_lines_are_sorted(self):
        events = sr2es.parse_annotations(["500-600 uart-1: rx-data: 02",
                                          "100-200 uart-1: rx-data: 01"])
        self.assertEqual([e["byte"] for e in events], [1, 2])

    def test_grouping_by_gap(self):
        events = [
            {"start": 0, "end": 100, "byte": 1, "error": False, "text": "01"},
            {"start": 150, "end": 250, "byte": 2, "error": False, "text": "02"},
            {"start": 5000, "end": 5100, "byte": 3, "error": False, "text": "03"},
        ]
        messages = sr2es.group_messages(events, gap_samples=1000)
        self.assertEqual([len(m) for m in messages], [2, 1])
        # A larger gap threshold keeps everything together.
        self.assertEqual(len(sr2es.group_messages(events, gap_samples=10000)), 1)


class TestSpi(unittest.TestCase):
    def test_sidecar_mapping_controls_both_directions_and_preview(self):
        sidecar = {
            "start_time_ns": 1700000000000000000, "samplerate_hz": 1000000,
            "protocol": "spi", "base_gpio": 4, "channels": 4,
            "spi": {"clk": 0, "mosi": 1, "miso": 2, "cs": 3, "mode": 3},
        }
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "burst-0001.sr")
            with open(path + ".meta.json", "w") as file:
                json.dump(sidecar, file)
            opts = Opts()
            opts.spi = {"clk": 4, "mosi": 5}
            with mock.patch.object(sr2es, "run_decoder", side_effect=[
                ["10-90 spi-1: mosi-transfer: A5 00", "110-150 spi-1: 55"],
                ["10-90 spi-1: 3C FF", "110-150 spi-1: miso-transfer: AA"],
            ]) as run:
                docs = sr2es.documents_for(path, opts)
            self.assertEqual(
                [(doc["protocol"], doc["psf"]["spi_direction"], doc["payload_hex"])
                 for doc in docs],
                [("SPI", "mosi", "a500"), ("SPI", "miso", "3cff"),
                 ("SPI", "mosi", "55"), ("SPI", "miso", "aa")])
            self.assertEqual(docs[0]["timestamp"], "2023-11-14T22:13:20.000010000Z")
            self.assertEqual(docs[1]["psf"]["gpio"], 6)
            argv = run.call_args_list[0].args[0]
            self.assertIn("spi:clk=GPIO4:mosi=GPIO5:miso=GPIO6:cs=GPIO7"
                          ":cpol=1:cpha=1:bitorder=msb-first:cs_polarity=active-low:wordsize=8",
                          argv)
            with open(sr2es.write_preview(path, docs)) as file:
                preview = json.load(file)
            self.assertEqual(preview["directions"]["mosi"]["bytes_hex"], "A5 00 55")
            self.assertEqual(preview["directions"]["miso"]["bytes_hex"], "3C FF AA")

    def test_without_chip_select_words_are_joined_by_direction(self):
        opts = Opts()
        opts.spi = {"clk": 0, "miso": 1}
        with mock.patch.object(sr2es, "run_decoder", return_value=[
            "20-29 spi-1: 7C", "10-19 spi-1: miso-data: 01",
        ]) as run:
            frames = sr2es.spi_messages("capture.sr", opts, {}, 1000000)
        self.assertIn("spi=miso-data", run.call_args.args[0])
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0][0]["payload"], b"\x01\x7c")


class TestDocuments(unittest.TestCase):
    def message(self, payload, start=1000, bit_samples=100):
        events = []
        pos = start
        for b in payload:
            events.append({"start": pos, "end": pos + 10 * bit_samples, "byte": b,
                           "error": False, "text": "%02x" % b})
            pos += 10 * bit_samples
        return events

    def test_fields_match_the_mapping(self):
        # 2 MSa/s, message starts 1000 samples (0.5 ms) into the capture.
        doc = sr2es.build_document(self.message(b"hi"), start_ns=1000000000 * 1000000000,
                                   rate_hz=2e6, opts=Opts(), extra_psf={})
        self.assertEqual(sorted(doc), ["duration", "event_type",
                                       "length_bytes", "payload_hex", "protocol",
                                       "psf", "timestamp"])
        self.assertNotIn("event_id", doc)          # the strict index has none
        self.assertEqual(list(doc["psf"])[-1], "event_id")
        without_id = dict(doc, psf={key: value for key, value in doc["psf"].items()
                                    if key != "event_id"})
        self.assertEqual(doc["psf"]["event_id"], sr2es.stable_event_id(without_id))
        self.assertEqual(doc["protocol"], "UART")     # uppercase, like "TCP"
        self.assertEqual(doc["event_type"], "onboard")   # as the index already uses
        self.assertEqual(doc["payload_hex"], "6869")
        self.assertEqual(doc["length_bytes"], 2)
        # 2 bytes x 10 bits x 100 samples = 2000 samples = 1 ms = 1e6 ns
        self.assertEqual(doc["duration"], 1000000)
        self.assertEqual(doc["timestamp"], "2001-09-09T01:46:40.000500000Z")

    def test_psf_is_flat(self):
        """
        psf carries a common core and the protocol's own fields side by side,
        with no psd, capture or clock sub-object to reach through.
        """
        doc = sr2es.build_document(self.message(b"ok\r\n"), 10 ** 18, 2e6, Opts(),
                                   {"burst": "burst-0001.sr", "gap_before_s": 2.95,
                                    "first_edge_time_ns": 1789986306522345678,
                                    "clock_synchronised": True,
                                    "clock_max_error_us": 1234,
                                    "clock_drift_ns": -41200})
        psf = doc["psf"]
        self.assertNotIn("psd", psf)
        self.assertNotIn("capture", psf)
        self.assertNotIn("clock", psf)
        for value in psf.values():
            self.assertNotIsInstance(value, dict)

        # UART's own fields.
        self.assertEqual(psf["baud_rate"], 115200)      # not "baud"
        self.assertEqual(psf["uart_type"], "TTL-3V3")
        self.assertEqual(psf["data_bits"], 8)
        self.assertEqual(psf["parity"], "none")
        self.assertEqual(psf["stop_bits"], 1)
        self.assertIs(psf["framing_error"], False)

        # The common core, flat beside them.
        self.assertEqual(psf["port"], "ch0")
        self.assertEqual(psf["channel"], 0)
        self.assertEqual(psf["gpio"], 2)
        self.assertEqual(psf["byte_count"], 4)
        self.assertEqual(psf["text"], "ok\\r\\n")
        self.assertEqual(psf["file"], "cap.sr")
        self.assertEqual(psf["burst"], "burst-0001.sr")
        self.assertEqual(psf["gap_before_s"], 2.95)
        self.assertEqual(psf["samplerate_hz"], 2000000)
        self.assertEqual(psf["first_edge_time_ns"], 1789986306522345678)
        self.assertIs(psf["clock_synchronised"], True)
        self.assertEqual(psf["clock_max_error_us"], 1234)
        self.assertEqual(psf["clock_drift_ns"], -41200)

    def test_protocol_fields_never_shadow_the_core(self):
        """psf being flat means a careless new protocol could overwrite a core
        field; the table asserts it cannot, so check that guard holds."""
        for name, spec in sr2es.PROTOCOLS.items():
            clash = set(spec.fields(Opts(), {})) & set(sr2es.CORE_FIELDS)
            self.assertEqual(clash, set(), "%s shadows %s" % (name, clash))

    def test_raw_document_needs_no_decoder(self):
        """An unknown bus still gets a timestamped document, from the sidecar."""
        opts = Opts()
        opts.protocol = "raw"
        doc = sr2es.build_raw_document(
            10 ** 18, 2e6, opts,
            {"burst": "burst-0002.sr", "first_edge_time_ns": 1789986306522345678,
             "_edges": 214, "_active_channels": [0, 3]},
            samples=121552)
        self.assertEqual(doc["protocol"], "RAW")
        self.assertEqual(doc["length_bytes"], 0)
        self.assertNotIn("payload_hex", doc)
        # Stamped at the first edge, not at the pre-roll the file starts with.
        self.assertEqual(doc["timestamp"], sr2es.iso_nanos(1789986306522345678))
        self.assertEqual(doc["psf"]["edges"], 214)
        self.assertEqual(doc["psf"]["active_channels"], [0, 3])
        # No UART field leaks into a bus that has none.
        for key in ("baud_rate", "data_bits", "parity", "stop_bits", "uart_type"):
            self.assertNotIn(key, doc["psf"])

    def test_errors_are_listed_in_psf(self):
        message = self.message(b"x")
        message.append({"start": 3000, "end": 4000, "byte": None, "error": True,
                        "text": "frame error"})
        doc = sr2es.build_document(message, 10 ** 18, 2e6, Opts(), {})
        self.assertEqual(doc["event_type"], "onboard")
        self.assertIs(doc["psf"]["framing_error"], True)
        self.assertIs(doc["psf"]["error"], True)
        self.assertEqual(doc["psf"]["errors"], ["frame error"])
        self.assertEqual(doc["length_bytes"], 1)

    def test_long_payloads_are_truncated(self):
        doc = sr2es.build_document(self.message(b"A" * 40000), 10 ** 18, 2e6, Opts(), {})
        self.assertEqual(len(doc["payload_hex"]), sr2es.MAX_PAYLOAD_HEX)
        self.assertTrue(doc["psf"]["payload_truncated"])
        self.assertLessEqual(len(doc["psf"]["text"]), sr2es.MAX_TEXT)
        self.assertEqual(doc["length_bytes"], 40000)     # the true length is kept

    def test_iso_nanos(self):
        self.assertEqual(sr2es.iso_nanos(0), "1970-01-01T00:00:00.000000000Z")
        self.assertEqual(sr2es.iso_nanos(1000000001), "1970-01-01T00:00:01.000000001Z")
        self.assertEqual(sr2es.epoch_nanos(1.5), 1500000000)
        # A double cannot hold nanoseconds at epoch scale, so the timestamp is
        # built from integers: this must be exact, not 36 ns out.
        self.assertEqual(sr2es.epoch_nanos(1789986306.5) + 500000,
                         1789986306500500000)

    def test_iso_nanos_zero_pads_single_digit_seconds(self):
        self.assertEqual(sr2es.iso_nanos(8 * 10 ** 9),
                         "1970-01-01T00:00:08.000000000Z")

    def test_iso_nanos_preserves_all_nanosecond_digits(self):
        self.assertEqual(sr2es.iso_nanos(8 * 10 ** 9 + 123456789),
                         "1970-01-01T00:00:08.123456789Z")

    def test_iso_nanos_is_explicitly_utc(self):
        self.assertTrue(sr2es.iso_nanos(8 * 10 ** 9).endswith("Z"))

    def test_timestamp_validation_accepts_date_nanos_format(self):
        timestamp = "2026-11-28T12:45:08.123456789Z"
        self.assertEqual(sr2es.validate_timestamp(timestamp), timestamp)

    def test_timestamp_validation_rejects_unpadded_or_invalid_values(self):
        for timestamp in (
                "2026-11-28T12:45:8Z",
                "2026-02-30T12:45:08Z",
                "2026-11-28T12:45:08+00:00",
                None):
            with self.subTest(timestamp=timestamp), self.assertRaises(sr2es.Error):
                sr2es.validate_timestamp(timestamp)

    def test_printable(self):
        self.assertEqual(sr2es.printable(b"ab\r\n\x00\xff"), "ab\\r\\n\\x00\\xff")


class TestEventFile(unittest.TestCase):
    def test_ndjson_has_one_event_document_per_line(self):
        docs = [sr2es.build_document([{"start": 0, "end": 10, "byte": 0x41,
                                       "error": False, "text": "41"}],
                                     1e9, 2e6, Opts(), {})]
        with tempfile.TemporaryDirectory() as d:
            path = sr2es.write_ndjson(docs, os.path.join(d, "out.ndjson"))
            with open(path) as f:
                lines = f.read().splitlines()
        self.assertEqual(len(lines), 1)
        event = json.loads(lines[0])
        self.assertEqual(event["payload_hex"], "41")
        self.assertTrue(event["psf"]["event_id"])
        self.assertNotIn("event_id", event)

    def test_a_legacy_top_level_event_id_moves_into_psf(self):
        """An event file from the previous sr2es, still awaiting a retry."""
        legacy = {"timestamp": "2026-01-01T00:00:00.000000000Z",
                  "node_id": "test-node", "session_id": "test-session",
                  "dut_id": "test-dut", "duration": 0,
                  "event_type": "onboard", "protocol": "RAW", "length_bytes": 0,
                  "psf": {"burst": "burst-0001.sr"}, "event_id": "abc123"}
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "burst-0001.sr.ndjson")
            with open(path, "w") as f:
                f.write(json.dumps(legacy) + "\n")
            events = sr2es.read_event_ndjson(path)
            recorder = Recorder()
            sr2es.forward_ndjson(path, URL, urlopen=recorder)
        self.assertEqual(len(events), 1)
        self.assertNotIn("event_id", events[0])
        self.assertEqual(events[0]["psf"]["event_id"], "abc123")    # value kept
        self.assertEqual(list(events[0]["psf"])[-1], "event_id")
        sent = recorder.documents()[0]
        self.assertNotIn("event_id", sent)
        self.assertEqual(sent["psf"]["event_id"], "abc123")

    def test_an_event_without_an_id_gets_one_in_psf(self):
        event = {"timestamp": "2026-01-01T00:00:00.000000000Z", "psf": {"a": 1}}
        sr2es.stamp_event_id(event)
        self.assertEqual(event["psf"]["event_id"], sr2es.stable_event_id(
            {"timestamp": "2026-01-01T00:00:00.000000000Z", "psf": {"a": 1}}))
        with self.assertRaises(sr2es.Error):
            sr2es.stamp_event_id({"timestamp": "x", "psf": "not an object"})


class TestIdentityFields(unittest.TestCase):
    """node_id, session_id and dut_id: where an event came from."""

    def message(self):
        return [{"start": 1000, "end": 2000, "byte": 0x41, "error": False,
                 "text": "41"}]

    def test_fields_are_top_level_and_in_order(self):
        doc = sr2es.build_document(self.message(), 10 ** 18, 2e6, ids_opts(), {})
        self.assertEqual(list(doc), [
            "timestamp", "node_id", "session_id", "dut_id", "event_type",
            "protocol", "duration", "length_bytes", "payload_hex", "psf"])
        self.assertEqual(doc["node_id"], "bench-node")
        self.assertEqual(doc["session_id"], "mon-20260921-112520")
        self.assertEqual(doc["dut_id"], "dut-7")
        for key in ("node_id", "session_id", "dut_id"):
            self.assertNotIn(key, doc["psf"])

        opts = ids_opts()
        opts.protocol = "raw"
        raw = sr2es.build_raw_document(10 ** 18, 2e6, opts, {}, samples=100)
        self.assertEqual(list(raw), [
            "timestamp", "node_id", "session_id", "dut_id", "event_type",
            "protocol", "duration", "length_bytes", "psf"])
        self.assertEqual(list(raw["psf"])[-1], "event_id")

    def test_empty_values_are_left_out(self):
        doc = sr2es.build_document(self.message(), 10 ** 18, 2e6,
                                   ids_opts(node_id="", dut_id=""), {})
        self.assertNotIn("dut_id", doc)
        self.assertNotIn("node_id", doc)
        self.assertEqual(list(doc)[:2], ["timestamp", "session_id"])

    def test_event_id_covers_the_identity_and_is_stable(self):
        first = sr2es.build_document(self.message(), 10 ** 18, 2e6, ids_opts(), {})
        again = sr2es.build_document(self.message(), 10 ** 18, 2e6, ids_opts(), {})
        other = sr2es.build_document(self.message(), 10 ** 18, 2e6,
                                     ids_opts(node_id="other-node"), {})
        other_dut = sr2es.build_document(self.message(), 10 ** 18, 2e6,
                                         ids_opts(dut_id="dut-8"), {})
        self.assertEqual(first, again)
        self.assertEqual(first["psf"]["event_id"], again["psf"]["event_id"])
        self.assertNotEqual(first["psf"]["event_id"], other["psf"]["event_id"])
        self.assertNotEqual(first["psf"]["event_id"], other_dut["psf"]["event_id"])
        # Hashing a stamped document again gives its own ID: the hash leaves
        # psf.event_id out.
        self.assertEqual(sr2es.stable_event_id(first), first["psf"]["event_id"])

    def test_session_id_from_the_path(self):
        with tempfile.TemporaryDirectory() as d:
            session = os.path.join(d, "mon-20260921-112520")
            os.mkdir(session)
            burst = os.path.join(session, "burst-0003.sr")
            single = os.path.join(d, "capture.sr")
            for path in (burst, single):
                open(path, "wb").close()
            self.assertEqual(sr2es.session_id_for(session), "mon-20260921-112520")
            self.assertEqual(sr2es.session_id_for(session + "/"),
                             "mon-20260921-112520")
            # A burst sent by hand belongs to its session, as with --ship.
            self.assertEqual(sr2es.session_id_for(burst), "mon-20260921-112520")
            self.assertEqual(sr2es.session_id_for(single), "capture.sr")

    def write_burst(self, d, n, **meta):
        name = os.path.join(d, "burst-%04d.sr" % n)
        open(name, "wb").close()
        body = {"samplerate_hz": 2000000, "samples": 100,
                "start_time_ns": 10 ** 18, "protocol": "raw", "edges": 2}
        body.update(meta)
        with open(name + ".meta.json", "w") as f:
            json.dump(body, f)
        return name

    def test_the_sidecar_dut_id_wins_over_the_flag(self):
        opts = ids_opts(session_id=None, dut_id="flag-dut")
        opts.protocol = "raw"
        with tempfile.TemporaryDirectory() as d:
            session = os.path.join(d, "mon-20260921-112520")
            os.mkdir(session)
            self.write_burst(session, 1, dut_id="captured-dut")
            self.write_burst(session, 2)
            with mock.patch("sys.stderr", new_callable=io.StringIO):
                docs = sr2es.documents_for(session, opts)
        self.assertEqual([doc["dut_id"] for doc in docs], ["captured-dut", "flag-dut"])
        self.assertEqual([doc["session_id"] for doc in docs],
                         ["mon-20260921-112520"] * 2)
        self.assertNotIn("dut_id", docs[0]["psf"])
        # The next sweep starts from the flag again.
        self.assertEqual(opts.dut_id, "flag-dut")
        self.assertIsNone(opts.session_id)

    def test_a_recorded_empty_dut_id_is_not_filled_in_later(self):
        """Captured with no DUT: a DUT_ID set since must not change the event."""
        opts = ids_opts(session_id=None, dut_id="set-later")
        opts.protocol = "raw"
        with tempfile.TemporaryDirectory() as d:
            sr = self.write_burst(d, 1, dut_id="")
            docs = sr2es.documents_for(sr, opts)
        self.assertNotIn("dut_id", docs[0])
        self.assertEqual(opts.dut_id, "set-later")

    def test_no_dut_id_anywhere_leaves_it_out(self):
        opts = ids_opts(session_id=None, dut_id="")
        opts.protocol = "raw"
        with tempfile.TemporaryDirectory() as d:
            sr = self.write_burst(d, 1)
            docs = sr2es.documents_for(sr, opts)
        self.assertNotIn("dut_id", docs[0])

    def test_an_invalid_sidecar_dut_id_is_an_error(self):
        opts = ids_opts(session_id=None)
        opts.protocol = "raw"
        with tempfile.TemporaryDirectory() as d:
            sr = self.write_burst(d, 1, dut_id="has space")
            with self.assertRaises(sr2es.Error):
                sr2es.documents_for(sr, opts)

    def test_the_index_dut_id_is_used_without_sidecars(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "burst-0001.sr"), "wb").close()
            with open(os.path.join(d, "index.json"), "w") as f:
                json.dump({"samplerate_hz": 2000000, "dut_id": "index-dut",
                           "bursts": [{"file": "burst-0001.sr", "start_time": 1.0}]},
                          f)
            items = sr2es.load_meta(d)
        self.assertEqual(items[0][3]["_dut_id"], "index-dut")

    def test_valid_dut_ids(self):
        for good in ("x", "bench-dut_01:A.b", "a" * 64):
            self.assertTrue(sr2es.valid_dut_id(good), good)
        for bad in ("", "a" * 65, "has space", 'quote"', "slash/no", None, 7):
            self.assertFalse(sr2es.valid_dut_id(bad), bad)


class TestCommandLine(unittest.TestCase):
    """main(): --node-id and --dut-id against node.conf and the environment."""

    def run_main(self, argv, environ=None, config=None):
        """Run main() on a raw capture; return (exit code, docs, stderr)."""
        with tempfile.TemporaryDirectory() as d:
            sr = os.path.join(d, "capture.sr")
            open(sr, "wb").close()
            with open(sr + ".meta.json", "w") as f:
                json.dump({"samplerate_hz": 2000000, "samples": 100,
                           "start_time_ns": 10 ** 18, "protocol": "raw"}, f)
            out = os.path.join(d, "out.ndjson")
            fake = FakeConfig(config or {}) if config is not None else None
            stderr = io.StringIO()
            with mock.patch.object(sys, "argv",
                                   ["sr2es", sr, "--out", out, "--fluent-bit-url=",
                                    "--protocol", "raw"] + argv), \
                    mock.patch.object(sr2es, "_load_node_config", return_value=fake), \
                    mock.patch.dict(os.environ, environ or {}, clear=False), \
                    mock.patch("sys.stdout", new_callable=io.StringIO), \
                    mock.patch("sys.stderr", stderr):
                try:
                    code = sr2es.main()
                except SystemExit as e:
                    code = e.code
            docs = sr2es.read_event_ndjson(out) if os.path.exists(out) else []
        return code, docs, stderr.getvalue()

    def test_node_id_flag_overrides_the_config(self):
        code, docs, _ = self.run_main(["--node-id", "test-node"],
                                      config={"NODE_NAME": "bench-1"})
        self.assertEqual(code, 0)
        self.assertEqual(docs[0]["node_id"], "test-node")
        code, docs, _ = self.run_main([], config={"NODE_NAME": "bench-1"})
        self.assertEqual(docs[0]["node_id"], "bench-1")
        self.assertEqual(docs[0]["session_id"], "capture.sr")

    def test_dut_id_flag_then_config(self):
        code, docs, _ = self.run_main(["--dut-id", "flag-dut"],
                                      config={"DUT_ID": "conf-dut"})
        self.assertEqual(docs[0]["dut_id"], "flag-dut")
        code, docs, _ = self.run_main([], config={"DUT_ID": "conf-dut"})
        self.assertEqual(docs[0]["dut_id"], "conf-dut")
        # An empty flag means none, whatever is configured.
        code, docs, _ = self.run_main(["--dut-id="], config={"DUT_ID": "conf-dut"})
        self.assertEqual(code, 0)
        self.assertNotIn("dut_id", docs[0])

    def test_a_bad_dut_id_is_a_usage_error(self):
        for bad in ("has space", "a" * 65, "slash/no"):
            code, docs, stderr = self.run_main(["--dut-id", bad], config={})
            self.assertEqual(code, 2, bad)
            self.assertIn("not a valid DUT ID", stderr)
            self.assertEqual(docs, [])
        code, _, stderr = self.run_main([], config={"DUT_ID": "bad id"})
        self.assertEqual(code, 2)
        self.assertIn("not a valid DUT ID", stderr)

    def test_outside_a_node_the_environment_is_read(self):
        code, docs, _ = self.run_main([], config=None,
                                      environ={"NODE_NAME": "env-node",
                                               "DUT_ID": "env-dut"})
        self.assertEqual(code, 0)
        self.assertEqual((docs[0]["node_id"], docs[0]["dut_id"]),
                         ("env-node", "env-dut"))


class FakeConfig:
    """Stand-in for node_config.NodeConfig: get() returns "" when unset."""

    def __init__(self, values):
        self.values = values

    def get(self, key):
        return self.values.get(key, "")


class TestMetadata(unittest.TestCase):
    def test_sidecar_is_used(self):
        with tempfile.TemporaryDirectory() as d:
            sr = os.path.join(d, "cap.sr")
            with open(sr, "wb") as f:
                f.write(b"not really a zip")
            with open(sr + ".meta.json", "w") as f:
                json.dump({"samplerate_hz": 2000000, "start_time": 1789986306.5,
                           "start_sample": 0, "samples": 100}, f)
            items = sr2es.load_meta(sr)
        self.assertEqual(len(items), 1)
        path, start_ns, rate, extra = items[0]
        self.assertEqual(path, sr)
        self.assertEqual(start_ns, 1789986306500000000)
        self.assertEqual(rate, 2000000.0)

    def test_integer_nanoseconds_win_over_the_float(self):
        """
        A double holds only ~240 ns at epoch scale, so start_time_ns is what
        makes a stamp exact. It must be preferred whenever it is there.
        """
        exact = 1789986306512345678
        with tempfile.TemporaryDirectory() as d:
            sr = os.path.join(d, "cap.sr")
            open(sr, "wb").close()
            with open(sr + ".meta.json", "w") as f:
                json.dump({"samplerate_hz": 2000000, "start_time": 1789986306.512345,
                           "start_time_ns": exact, "samples": 100}, f)
            items = sr2es.load_meta(sr)
        self.assertEqual(items[0][1], exact)

    def test_monitor_session_prefers_per_burst_sidecars(self):
        """
        index.json is rewritten on every burst, so a sweep can read it
        mid-write; each burst's own sidecar is written once and never touched.
        """
        with tempfile.TemporaryDirectory() as d:
            for i, name in enumerate(("burst-0001.sr", "burst-0002.sr")):
                with open(os.path.join(d, name), "wb") as f:
                    f.write(b"x")
                with open(os.path.join(d, name + ".meta.json"), "w") as f:
                    json.dump({"samplerate_hz": 2000000, "channels": 8,
                               "burst": name, "samples": 100,
                               "start_time_ns": 100000000000 + i * 3000000000,
                               "first_edge_time_ns": 100010000000 + i * 3000000000,
                               "gap_before_s": 2.9 + i, "protocol": "uart",
                               "decode_channel": 0, "baud": 115200,
                               "clock_synchronised": True}, f)
            items = sr2es.load_meta(d)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[1][1], 103000000000)
        self.assertEqual(items[1][3]["burst"], "burst-0002.sr")
        self.assertEqual(items[1][3]["first_edge_time_ns"], 103010000000)
        self.assertIs(items[1][3]["clock_synchronised"], True)
        self.assertEqual(items[1][3]["_protocol"], "uart")

    def test_monitor_session_falls_back_to_the_index(self):
        """Sessions recorded before sidecars existed still have to work."""
        with tempfile.TemporaryDirectory() as d:
            for name in ("burst-0001.sr", "burst-0002.sr"):
                with open(os.path.join(d, name), "wb") as f:
                    f.write(b"x")
            with open(os.path.join(d, "index.json"), "w") as f:
                json.dump({"samplerate_hz": 2000000, "channels": 8, "bursts": [
                    {"file": "burst-0001.sr", "start_time": 100.0, "gap_before_s": 2.9},
                    {"file": "burst-0002.sr", "start_time": 103.0, "gap_before_s": 3.0},
                ]}, f)
            items = sr2es.load_meta(d)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[1][1], 103000000000)
        self.assertEqual(items[1][3]["burst"], "burst-0002.sr")

    def test_the_sidecar_baud_wins_over_the_flag(self):
        """Re-shipping with a default --baud must decode at the captured baud."""
        calls = []

        def decode_uart(path, channel, baud, base_gpio, sigrok):
            calls.append((os.path.basename(path), channel, baud))
            return ["1000-1100 uart-1: 41", "1200-1300 uart-1: 42"]

        gaps = []
        real_group = sr2es.group_messages

        def group_messages(events, gap_samples):
            gaps.append(gap_samples)
            return real_group(events, gap_samples)

        opts = Opts()
        opts.baud = 115200
        with tempfile.TemporaryDirectory() as d:
            for n, meta in ((1, {"baud": 9600, "decode_channel": 1}), (2, {})):
                name = os.path.join(d, "burst-%04d.sr" % n)
                open(name, "wb").close()
                body = {"samplerate_hz": 2000000, "samples": 100,
                        "start_time_ns": 10 ** 18, "protocol": "uart"}
                body.update(meta)
                with open(name + ".meta.json", "w") as f:
                    json.dump(body, f)
            with mock.patch.object(sr2es, "decode_uart", side_effect=decode_uart), \
                    mock.patch.object(sr2es, "group_messages",
                                      side_effect=group_messages):
                docs = sr2es.documents_for(d, opts)
        self.assertEqual(calls, [("burst-0001.sr", 1, 9600),
                                 ("burst-0002.sr", 0, 115200)])
        self.assertAlmostEqual(gaps[0], 10.0 * 10.0 / 9600 * 2e6)
        self.assertAlmostEqual(gaps[1], 10.0 * 10.0 / 115200 * 2e6)
        self.assertEqual([doc["psf"]["baud_rate"] for doc in docs], [9600, 115200])
        # The next sweep's burst starts from the flags again.
        self.assertEqual((opts.baud, opts.channel), (115200, 0))

    def test_missing_index_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(sr2es.Error):
                sr2es.load_meta(d)


class TestShipping(unittest.TestCase):
    """
    --ship uses the directory itself as its work queue: what is on disk says
    what still has to go. These cover each of the three states it tells apart.
    """

    def burst(self, d, n, sr=True, sidecar=True, ndjson=False, **meta):
        name = os.path.join(d, "burst-%04d.sr" % n)
        if sr:
            with open(name, "wb") as f:
                f.write(b"x")
        if sidecar:
            body = {"samplerate_hz": 2000000, "channels": 8, "samples": 100,
                    "start_time_ns": 10 ** 18, "protocol": "uart"}
            body.update(meta)
            with open(name + ".meta.json", "w") as f:
                json.dump(body, f)
        if ndjson:
            with open(name + ".ndjson", "w") as f:
                f.write('{"a": 1}\n')
        return name

    def test_pending_finds_unshipped_bursts_in_order(self):
        with tempfile.TemporaryDirectory() as d:
            self.burst(d, 2)
            self.burst(d, 1)
            work = sr2es.pending_bursts(d)
        self.assertEqual([os.path.basename(w["sr"]) for w in work],
                         ["burst-0001.sr", "burst-0002.sr"])
        self.assertTrue(all(w["decode"] for w in work))

    def test_a_burst_still_being_written_is_skipped(self):
        """No sidecar means the .sr is not final yet: never decode it."""
        with tempfile.TemporaryDirectory() as d:
            self.burst(d, 1, sidecar=False)
            self.assertEqual(sr2es.pending_bursts(d), [])

    def test_a_shipped_burst_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            self.burst(d, 1, shipped=True)
            self.assertEqual(sr2es.pending_bursts(d), [])

    def test_a_failed_forward_is_retried_without_decoding_again(self):
        """.ndjson but no .sr: decoding worked, only forwarding did not."""
        with tempfile.TemporaryDirectory() as d:
            self.burst(d, 1, sr=False, sidecar=False, ndjson=True)
            work = sr2es.pending_bursts(d)
        self.assertEqual(len(work), 1)
        self.assertFalse(work[0]["decode"])

    def test_an_existing_ndjson_is_not_decoded_twice(self):
        """Re-running sigrok over a burst already decoded buys nothing."""
        with tempfile.TemporaryDirectory() as d:
            self.burst(d, 1)
            self.assertTrue(sr2es.pending_bursts(d)[0]["decode"])
            self.burst(d, 1, ndjson=True)
            self.assertFalse(sr2es.pending_bursts(d)[0]["decode"])

    def test_ndjson_is_written_atomically(self):
        """A killed shipper must not leave a partial event file for the next run."""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.ndjson")
            docs = [sr2es.build_document([{"start": 0, "end": 10, "byte": 0x41,
                                           "error": False, "text": "41"}],
                                         10 ** 18, 2e6, Opts(), {})]
            sr2es.write_ndjson(docs, path)
            self.assertFalse(os.path.exists(path + ".tmp"))
            self.assertEqual(sr2es.count_ndjson(path), 1)

    def test_ndjson_is_synced_before_it_is_renamed(self):
        """The data and the rename both reach the disk, so no empty file is left."""
        calls = []
        real_fsync, real_replace = os.fsync, os.replace

        def fsync(fd):
            calls.append("fsync-dir" if calls and calls[-1] == "replace"
                         else "fsync-file")
            real_fsync(fd)

        def replace(src, dst):
            calls.append("replace")
            real_replace(src, dst)

        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.ndjson")
            with mock.patch.object(sr2es.os, "fsync", side_effect=fsync), \
                    mock.patch.object(sr2es.os, "replace", side_effect=replace):
                sr2es.write_ndjson([make_event(1)], path)
            self.assertEqual(sr2es.count_ndjson(path), 1)
        self.assertEqual(calls, ["fsync-file", "replace", "fsync-dir"])

    def test_a_folder_that_cannot_be_synced_is_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.ndjson")
            real_fsync = os.fsync
            seen = []

            def fsync(fd):
                seen.append(fd)
                if len(seen) > 1:
                    raise OSError("not supported")
                real_fsync(fd)

            with mock.patch.object(sr2es.os, "fsync", side_effect=fsync):
                sr2es.write_ndjson([make_event(1)], path)
            self.assertEqual(sr2es.count_ndjson(path), 1)
        self.assertEqual(len(seen), 2)

    def test_lock_excludes_a_second_shipper(self):
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1)
            first = sr2es.take_lock(sr)
            self.assertIsNotNone(first)
            self.assertIsNone(sr2es.take_lock(sr))     # someone else has it
            os.unlink(first)
            self.assertIsNotNone(sr2es.take_lock(sr))  # released

    def test_a_stale_lock_is_taken_over(self):
        """A shipper killed mid-flight must not strand its burst forever."""
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1)
            lock = sr2es.take_lock(sr)
            old = time.time() - sr2es.STALE_LOCK_S - 60
            os.utime(lock, (old, old))
            self.assertIsNotNone(sr2es.take_lock(sr))

    def test_fluent_bit_acknowledgement_deletes_the_samples(self):
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1, ndjson=True)
            sr2es.mark_shipped(sr, docs=3, keep_sr=False)
            self.assertFalse(os.path.exists(sr))
            self.assertFalse(os.path.exists(sr + ".ndjson"))
            # The sidecar is the tombstone: it says the burst existed.
            meta = sr2es.load_sidecar(sr)
        self.assertTrue(meta["shipped"])
        self.assertEqual(meta["shipped_docs"], 3)

    def test_successful_forward_marks_burst_shipped(self):
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1, ndjson=True)
            opts = Opts()
            opts.fluent_bit_url = URL
            with mock.patch.object(sr2es, "forward_ndjson", return_value=1):
                self.assertEqual(sr2es.ship_directory(d, opts), 0)
            self.assertFalse(os.path.exists(sr))
            self.assertFalse(os.path.exists(sr + ".ndjson"))
            self.assertTrue(sr2es.load_sidecar(sr)["shipped"])

    def test_a_raw_burst_keeps_its_samples(self):
        """A raw document carries no payload, so its .sr is the only copy."""
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1, ndjson=True, protocol="raw")
            sr2es.mark_shipped(sr, docs=1, keep_sr=True)
            self.assertTrue(os.path.exists(sr))
            self.assertFalse(os.path.exists(sr + ".ndjson"))
            self.assertEqual(sr2es.pending_bursts(d), [])   # still not re-shipped

    def test_a_shipped_spi_burst_keeps_its_waveform(self):
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1, ndjson=True, protocol="spi")
            opts = Opts()
            opts.fluent_bit_url = URL
            with mock.patch.object(sr2es, "forward_ndjson", return_value=1):
                self.assertEqual(sr2es.ship_directory(d, opts), 0)
            self.assertTrue(os.path.isfile(sr))
            self.assertFalse(os.path.exists(sr + ".ndjson"))
            self.assertEqual(sr2es.pending_bursts(d), [])

    def test_the_sidecar_decides_the_protocol(self):
        """The flag is a default; whoever captured the burst knew the bus."""
        opts = Opts()
        opts.protocol = "uart"
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1, protocol="raw")
            self.assertEqual(sr2es.declared_protocol(sr, opts), "raw")

    def test_shipped_log_records_forwarding(self):
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1)
            sr2es.log_shipped(d, sr, 2, 7)
            with open(os.path.join(d, sr2es.SHIPPED_LOG)) as f:
                line = json.loads(f.read().strip())
        self.assertEqual(line["burst"], "burst-0001.sr")
        self.assertEqual(line["documents"], 2)
        self.assertEqual(line["destination"], "fluent-bit")

    def test_failed_forward_keeps_capture_and_ndjson(self):
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1, ndjson=True)
            opts = Opts()
            opts.fluent_bit_url = URL
            with mock.patch.object(sr2es, "forward_ndjson",
                                   side_effect=sr2es.Error("connection refused",
                                                           retryable=True)):
                self.assertEqual(sr2es.ship_directory(d, opts), 1)
            self.assertTrue(os.path.exists(sr))
            self.assertTrue(os.path.exists(sr + ".ndjson"))
            self.assertFalse(sr2es.load_sidecar(sr).get("shipped"))

    def write_events(self, sr, events):
        with open(sr + ".ndjson", "w") as f:
            for event in events:
                f.write(json.dumps(event) + "\n")

    def ship_with(self, d, recorder):
        """Run ship_directory with the real forwarding code and a fake socket."""
        opts = ids_opts()
        opts.fluent_bit_url = URL
        opener = mock.Mock()
        opener.open.side_effect = recorder
        with mock.patch.object(sr2es.urllib.request, "build_opener",
                               return_value=opener) as build, \
                mock.patch.object(sr2es.time, "sleep"), \
                mock.patch("sys.stderr", new_callable=io.StringIO), \
                mock.patch("sys.stdout", new_callable=io.StringIO):
            code = sr2es.ship_directory(d, opts)
        for call in build.call_args_list:
            self.assertIsInstance(call.args[0], sr2es.NoRedirectHandler)
        return code

    def test_each_event_in_a_burst_is_a_separate_request(self):
        with tempfile.TemporaryDirectory() as d:
            first = self.burst(d, 1)
            second = self.burst(d, 2)
            first_events = [make_event(n) for n in range(3)]
            second_events = [make_event(n) for n in range(3, 5)]
            self.write_events(first, first_events)
            self.write_events(second, second_events)
            recorder = Recorder()
            self.assertEqual(self.ship_with(d, recorder), 0)
            self.assertTrue(sr2es.load_sidecar(first)["shipped"])
            self.assertEqual(sr2es.load_sidecar(second)["shipped_docs"], 2)
        self.assertEqual(recorder.documents(), first_events + second_events)
        for request in recorder.requests:
            self.assertEqual(request.get_header("Content-type"), "application/json")

    def test_http_400_keeps_capture_and_ndjson_without_retrying(self):
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1)
            events = [make_event(1), make_event(2)]
            self.write_events(sr, events)
            recorder = Recorder(201, http_error(400, "bad request", b"bad JSON"))
            self.assertEqual(self.ship_with(d, recorder), 1)
            self.assertTrue(os.path.exists(sr))
            self.assertTrue(os.path.exists(sr + ".ndjson"))
            self.assertFalse(sr2es.load_sidecar(sr).get("shipped"))
        self.assertEqual(recorder.documents(), events)

    def test_redirect_keeps_capture_and_ndjson(self):
        """NoRedirectHandler turns a 302 into an HTTPError: never an acceptance."""
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1)
            self.write_events(sr, [make_event(1)])
            recorder = Recorder(http_error(302, "Found"))
            self.assertEqual(self.ship_with(d, recorder), 1)
            self.assertTrue(os.path.exists(sr + ".ndjson"))
            self.assertFalse(sr2es.load_sidecar(sr).get("shipped"))
        self.assertEqual(len(recorder.requests), 1)

    def test_missing_url_is_a_clear_ship_error(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(sr2es.ship_directory(d, Opts()), 1)

    def test_an_empty_ndjson_beside_its_sr_is_decoded_again(self):
        """
        A power cut can leave an empty .ndjson under its final name. Sending
        it would forward nothing and delete the samples, so decode the .sr.
        """
        for content in ("", '{"timestamp": "2026-'):
            with self.subTest(content=content), tempfile.TemporaryDirectory() as d:
                sr = self.burst(d, 1, protocol="raw", edges=12,
                                active_channels=[0], dut_id="test-dut")
                with open(sr + ".ndjson", "w") as f:
                    f.write(content)
                self.assertFalse(sr2es.pending_bursts(d)[0]["decode"])
                recorder = Recorder()
                self.assertEqual(self.ship_with(d, recorder), 0)
                meta = sr2es.load_sidecar(sr)
                self.assertTrue(meta["shipped"])
                self.assertEqual(meta["shipped_docs"], 1)
                self.assertTrue(os.path.exists(sr))     # raw keeps its samples
                self.assertFalse(os.path.exists(sr + ".ndjson"))
            [sent] = recorder.documents()
            self.assertEqual(sent["protocol"], "RAW")
            self.assertEqual(sent["psf"]["edges"], 12)

    def test_an_empty_ndjson_whose_burst_decodes_to_nothing_keeps_the_sr(self):
        """The decode-again path keeps the rule for a burst with no messages."""
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1)
            open(sr + ".ndjson", "w").close()
            recorder = Recorder()
            with mock.patch.object(sr2es, "decode_uart", return_value=[]):
                self.assertEqual(self.ship_with(d, recorder), 0)
            meta = sr2es.load_sidecar(sr)
            self.assertTrue(meta["shipped"])
            self.assertEqual(meta["shipped_docs"], 0)
            self.assertTrue(os.path.exists(sr))
        self.assertEqual(recorder.requests, [])

    def test_a_corrupt_sidecar_does_not_stop_the_sweep(self):
        """A sidecar pi5la is still writing is left alone; the rest still ship."""
        with tempfile.TemporaryDirectory() as d:
            bad = self.burst(d, 1, sidecar=False)
            with open(bad + ".meta.json", "w") as f:
                f.write('{"samplerate_hz": 20')
            good = self.burst(d, 2)
            self.write_events(good, [make_event(1)])
            recorder = Recorder()
            self.assertEqual(self.ship_with(d, recorder), 1)
            self.assertTrue(sr2es.load_sidecar(good)["shipped"])
            self.assertFalse(os.path.exists(good))
            self.assertTrue(os.path.exists(bad))
            with open(bad + ".meta.json") as f:
                self.assertEqual(f.read(), '{"samplerate_hz": 20')
            self.assertEqual(sorted(os.listdir(d)),
                             ["burst-0001.sr", "burst-0001.sr.meta.json",
                              "burst-0002.sr.meta.json", sr2es.SHIPPED_LOG])
        self.assertEqual(len(recorder.requests), 1)


def uart_doc(payload):
    """A UART document carrying these bytes, one sample apart."""
    message = [
        {
            "start": i * 10,
            "end": i * 10 + 9,
            "byte": b,
            "error": False,
            "text": f"{b:02X}",
        }
        for i, b in enumerate(payload)
    ]
    return sr2es.build_document(message, 10**18, 2e6, Opts(), {})


class TestPreview(unittest.TestCase):
    """The preview file keeps a burst's first bytes after its .sr is deleted."""

    burst = TestShipping.burst

    def read(self, sr):
        with open(sr + ".preview.json") as f:
            return json.load(f)

    def test_preview_holds_the_bytes_as_hex_and_ascii(self):
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 7)
            path = sr2es.write_preview(sr, [uart_doc(b"Hi\n"), uart_doc(b"\x00~\xff")])
            self.assertEqual(path, os.path.join(d, "burst-0007.sr.preview.json"))
            self.assertFalse(os.path.exists(path + ".tmp"))
            preview = self.read(sr)
        self.assertEqual(
            preview,
            {
                "protocol": "UART",
                "events": 2,
                "bytes_hex": "48 69 0A 00 7E FF",
                "ascii": "Hi..~.",
                "truncated": False,
            },
        )

    def test_preview_keeps_the_first_256_bytes(self):
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1)
            sr2es.write_preview(sr, [uart_doc(b"A" * 200), uart_doc(b"B" * 100)])
            preview = self.read(sr)
        kept = preview["bytes_hex"].split(" ")
        self.assertEqual(len(kept), sr2es.PREVIEW_MAX_BYTES)
        self.assertEqual(kept[199:201], ["41", "42"])
        self.assertEqual(preview["ascii"], "A" * 200 + "B" * 56)
        self.assertTrue(preview["truncated"])
        self.assertEqual(preview["events"], 2)

    def test_exactly_256_bytes_is_not_truncated(self):
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1)
            sr2es.write_preview(sr, [uart_doc(b"A" * sr2es.PREVIEW_MAX_BYTES)])
            preview = self.read(sr)
        self.assertEqual(len(preview["ascii"]), sr2es.PREVIEW_MAX_BYTES)
        self.assertFalse(preview["truncated"])

    def test_odd_payload_hex_is_parsed_without_failing(self):
        self.assertEqual(sr2es.payload_bytes("48 69 0"), b"Hi")
        self.assertEqual(sr2es.payload_bytes("4a6B"), b"Jk")
        self.assertEqual(sr2es.payload_bytes(None), b"")
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1)
            docs = [
                {"protocol": "UART", "payload_hex": "zz 41"},
                {"protocol": "UART", "payload_hex": 7},
            ]
            sr2es.write_preview(sr, docs)
            preview = self.read(sr)
        self.assertEqual(preview["bytes_hex"], "41")
        self.assertEqual(preview["events"], 2)

    def test_a_raw_burst_gets_no_preview(self):
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1, protocol="raw")
            doc = sr2es.build_raw_document(10**18, 2e6, Opts(), {}, 100)
            self.assertIsNone(sr2es.write_preview(sr, [doc]))
            self.assertFalse(os.path.exists(sr + ".preview.json"))

    def test_the_preview_survives_mark_shipped(self):
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1, ndjson=True)
            sr2es.write_preview(sr, [uart_doc(b"Hi")])
            sr2es.mark_shipped(sr, docs=1, keep_sr=False)
            self.assertFalse(os.path.exists(sr))
            self.assertFalse(os.path.exists(sr + ".ndjson"))
            self.assertEqual(self.read(sr)["bytes_hex"], "48 69")
            self.assertEqual(sr2es.pending_bursts(d), [])

    def test_a_preview_is_never_taken_for_work(self):
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 1, sr=False, sidecar=False)
            for name in (".preview.json", ".preview.json.tmp"):
                with open(sr + name, "w") as f:
                    f.write("{}\n")
            self.assertEqual(sr2es.pending_bursts(d), [])

    def ship(self, d, sr, **patches):
        """Run ship_burst on one burst with decoding and forwarding faked."""
        opts = Opts()
        opts.fluent_bit_url = URL
        work = {"sr": sr, "ndjson": sr + ".ndjson", "decode": True}
        patches.setdefault("documents_for", mock.Mock(return_value=[uart_doc(b"Hi")]))
        patches.setdefault("forward_ndjson", mock.Mock(return_value=1))
        with contextlib.ExitStack() as stack:
            for name, value in patches.items():
                stack.enter_context(mock.patch.object(sr2es, name, value))
            stack.enter_context(mock.patch.object(sys, "stdout", io.StringIO()))
            err = stack.enter_context(mock.patch.object(sys, "stderr", io.StringIO()))
            ok = sr2es.ship_burst(d, work, opts)
        return ok, err.getvalue()

    def test_ship_burst_writes_the_preview(self):
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 3)
            ok, err = self.ship(d, sr)
            self.assertTrue(ok)
            self.assertEqual(err, "")
            self.assertFalse(os.path.exists(sr))
            self.assertTrue(sr2es.load_sidecar(sr)["shipped"])
            self.assertEqual(self.read(sr)["ascii"], "Hi")

    def test_a_preview_failure_does_not_fail_the_burst(self):
        with tempfile.TemporaryDirectory() as d:
            sr = self.burst(d, 3)
            ok, err = self.ship(
                d, sr, write_preview=mock.Mock(side_effect=OSError("disk full"))
            )
            self.assertTrue(ok)
            self.assertTrue(sr2es.load_sidecar(sr)["shipped"])
            self.assertFalse(os.path.exists(sr + ".preview.json"))
        self.assertEqual(
            err, "sr2es: cannot write burst-0003.sr.preview.json: disk full\n"
        )


class TestForwarding(unittest.TestCase):
    def ndjson(self, d, events):
        return sr2es.write_ndjson(events, os.path.join(d, "events.ndjson"))

    def test_missing_and_invalid_urls_are_rejected(self):
        for url in ("", "fluent-bit:8888", "ftp://fluent-bit:21",
                    "http://fluent-bit.example:bad/events"):
            with self.subTest(url=url), self.assertRaises(sr2es.Error):
                sr2es.validate_fluent_bit_url(url)

    def test_url_with_a_query_or_fragment_is_rejected(self):
        for suffix in ("?", "?a=1", "#", "#a"):
            with self.subTest(suffix=suffix), self.assertRaises(sr2es.Error):
                sr2es.validate_fluent_bit_url(URL + suffix)

    def test_any_path_is_accepted(self):
        """Routing is Fluent Bit's job, so the Node sends to the path it is given."""
        for url in (URL, "http://fluent-bit.example:9880",
                    "http://fluent-bit.example:9880/",
                    "https://fluent-bit.example/wiresploit.events",
                    "http://fluent-bit.example:9880/any/tag"):
            with self.subTest(url=url):
                self.assertEqual(sr2es.validate_fluent_bit_url(url), url)

    def test_http_post_body_is_one_json_object_with_a_stable_id(self):
        doc = {"timestamp": "2026-01-01T00:00:00.000000000Z",
               "node_id": "test-node", "session_id": "test-session",
               "dut_id": "router-01", "event_type": "onboard", "protocol": "UART",
               "duration": 1004500, "length_bytes": 12,
               "payload_hex": "68656c6c6f20657320310d0a", "psf": {"channel": 0}}
        recorder = Recorder(201)
        self.assertEqual(sr2es.forward_event(doc, URL, urlopen=recorder), 201)
        [request] = recorder.requests
        event = dict(doc, psf={"channel": 0, "event_id": sr2es.stable_event_id(doc)})
        self.assertEqual(request.data, json.dumps(
            event, separators=(",", ":")).encode("utf-8"))
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertIsNone(request.get_header("Idempotency-key"))
        self.assertNotIn("event_id", doc["psf"])

    def test_invalid_timestamp_is_rejected_before_http_request(self):
        recorder = Recorder()
        with self.assertRaises(sr2es.Error) as caught:
            sr2es.forward_event({"timestamp": "2026-11-28T12:45:8Z"},
                                URL, urlopen=recorder)
        self.assertIn("zero-padded", str(caught.exception))
        self.assertEqual(recorder.requests, [])

    def test_a_list_is_not_sent_as_an_event(self):
        recorder = Recorder()
        with self.assertRaises(sr2es.Error):
            sr2es.forward_event([make_event(1)], URL, urlopen=recorder)
        self.assertEqual(recorder.requests, [])

    def test_ndjson_is_validated_before_any_event_is_forwarded(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.ndjson(d, [
                {"event_id": "valid", "timestamp": "2026-01-01T00:00:00Z"},
                {"event_id": "invalid", "timestamp": "2026-11-28T12:45:8Z"},
            ])
            with mock.patch.object(sr2es, "forward_event") as send:
                with self.assertRaises(sr2es.Error):
                    sr2es.forward_ndjson(path, URL)
        send.assert_not_called()

    def test_ndjson_events_go_as_separate_requests_in_order(self):
        events = [
            sr2es.stamp_event_id(dict(make_event(n), protocol=protocol, psf={}))
            for n, protocol in enumerate(("UART", "SPI", "UART", "SPI"))
        ]
        recorder = Recorder()
        with tempfile.TemporaryDirectory() as d:
            count = sr2es.forward_ndjson(self.ndjson(d, events), URL,
                                         urlopen=recorder)
        self.assertEqual(count, len(events))
        self.assertEqual(recorder.documents(), events)

    def test_missing_dut_id_blocks_the_entire_file_before_any_post(self):
        recorder = Recorder()
        unassigned = make_event(2)
        del unassigned["dut_id"]
        with tempfile.TemporaryDirectory() as d:
            path = self.ndjson(d, [make_event(1), unassigned])
            with self.assertRaisesRegex(sr2es.Error, "event 2: .*dut_id"):
                sr2es.forward_ndjson(path, URL, urlopen=recorder)
            self.assertTrue(os.path.isfile(path))
        self.assertEqual(recorder.requests, [])

    def test_connection_failure_is_reported_as_retryable(self):
        recorder = Recorder(urllib.error.URLError("connection refused"))
        with self.assertRaises(sr2es.Error) as caught:
            sr2es.forward_event(make_event(1), URL, urlopen=recorder)
        self.assertTrue(caught.exception.retryable)
        self.assertIn("cannot reach Fluent Bit", str(caught.exception))

    def test_a_failed_event_is_retried_then_succeeds(self):
        events = [make_event(n) for n in range(3)]
        recorder = Recorder(201, urllib.error.URLError("connection refused"),
                            http_error(503, "busy"), 201)
        delays = []
        with tempfile.TemporaryDirectory() as d, \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            count = sr2es.forward_ndjson(self.ndjson(d, events), URL,
                                         sleep=delays.append, urlopen=recorder)
        self.assertEqual(count, 3)
        self.assertEqual(recorder.documents(), [events[0], *[events[1]] * 3, events[2]])
        self.assertEqual(delays, [sr2es.RETRY_BASE_SECONDS,
                                  2 * sr2es.RETRY_BASE_SECONDS])
        self.assertIn("retrying event 2/3", err.getvalue())

    def test_retries_give_up_after_the_last_attempt(self):
        recorder = Recorder(*[http_error(503, "busy")] * sr2es.FLUENT_BIT_RETRIES)
        with tempfile.TemporaryDirectory() as d, \
                mock.patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(sr2es.Error) as caught:
                sr2es.forward_ndjson(self.ndjson(d, [make_event(1)]), URL,
                                     sleep=lambda _: None, urlopen=recorder)
        self.assertTrue(caught.exception.retryable)
        self.assertEqual(len(recorder.requests), sr2es.FLUENT_BIT_RETRIES)

    def test_http_rejection_is_not_retried(self):
        recorder = Recorder(http_error(400, "invalid event", b"bad JSON"))
        delays = []
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(sr2es.Error) as caught:
                sr2es.forward_ndjson(self.ndjson(d, [make_event(1)]), URL,
                                     sleep=delays.append, urlopen=recorder)
        self.assertFalse(caught.exception.retryable)
        self.assertIn("HTTP 400", str(caught.exception))
        self.assertEqual(len(recorder.requests), 1)
        self.assertEqual(delays, [])

    def test_http_server_error_is_retryable(self):
        recorder = Recorder(http_error(503, "busy", b"temporarily unavailable"))
        with self.assertRaises(sr2es.Error) as caught:
            sr2es.forward_event(make_event(1), URL, urlopen=recorder)
        self.assertTrue(caught.exception.retryable)

    def test_redirect_is_not_treated_as_acceptance(self):
        self.assertIsNone(
            sr2es.NoRedirectHandler().redirect_request(
                None, None, 302, "Found", {}, "http://other-host/events"))
        for outcome in (http_error(302, "Found"), 302):
            with self.subTest(outcome=outcome):
                with self.assertRaises(sr2es.Error) as caught:
                    sr2es.forward_event(make_event(1), URL,
                                         urlopen=Recorder(outcome))
                self.assertFalse(caught.exception.retryable)
                self.assertIn("HTTP 302", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
