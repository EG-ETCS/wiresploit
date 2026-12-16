"""Tests for the Node's identity, pairing code and pairing record.

Module: test_pairing
Purpose: Check the node_id read from the device tree, the pairing code format
    and comparison, and the pairing file's save, load and clear.
Owner: node

Plain unittest, so it runs with ``python3 <file>`` as well as pytest.
"""

import json
import os
import re
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT_DIR = os.path.dirname(HERE)
sys.path.insert(0, AGENT_DIR)

import pairing


class NodeIdTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_read_node_id_strips_nul_and_lowercases(self):
        path = os.path.join(self.tmp.name, "serial-number")
        with open(path, "wb") as handle:
            handle.write(b"10000000ABCDEF12\x00")
        self.assertEqual(pairing.read_node_id(path), "10000000abcdef12")

    def test_read_node_id_missing_uses_fallback(self):
        path = os.path.join(self.tmp.name, "absent")
        self.assertEqual(pairing.read_node_id(path, fallback="dev-node"), "dev-node")
        self.assertEqual(pairing.read_node_id(path), "")


class CodeTest(unittest.TestCase):
    def test_new_code_format(self):
        pattern = re.compile(r"^[A-Z2-7]{5}-[A-Z2-7]{5}$")
        codes = [pairing.new_pairing_code() for _ in range(100)]
        for code in codes:
            self.assertRegex(code, pattern)
        self.assertEqual(len(set(codes)), 100)

    def test_code_matches_ignores_case_dash_and_spaces(self):
        self.assertTrue(pairing.code_matches("ABCDE-FGH23", " abcdefgh23 "))
        self.assertTrue(pairing.code_matches("ABCDE-FGH23", "abcde-fgh23"))
        self.assertFalse(pairing.code_matches("ABCDE-FGH23", "ABCDE-FGH24"))

    def test_code_matches_empty_expected_is_false(self):
        self.assertFalse(pairing.code_matches("", ""))
        self.assertFalse(pairing.code_matches("", "ABCDE-FGH23"))
        self.assertFalse(pairing.code_matches("-", "-"))


class PairingFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "pairing.json")

    def test_pairing_file_roundtrip_and_mode(self):
        record = pairing.Pairing(
            core_id="core-1",
            token="tok",
            led_color="green",
            paired_at="2026-12-16T10:00:00Z",
        )
        store = pairing.PairingFile(self.path)
        store.save(record)
        self.assertEqual(store.load(), record)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(os.listdir(self.tmp.name), ["pairing.json"])

    def test_pairing_file_missing_returns_none(self):
        self.assertIsNone(pairing.PairingFile(self.path).load())

    def test_pairing_file_corrupt_returns_none(self):
        store = pairing.PairingFile(self.path)
        for text in ("{not json", json.dumps({"core_id": "x"}), "[]"):
            with open(self.path, "w", encoding="utf-8") as handle:
                handle.write(text)
            with self.assertLogs("node_agent.pairing", level="WARNING"):
                self.assertIsNone(store.load())

    def test_clear_missing_file_is_fine(self):
        store = pairing.PairingFile(self.path)
        store.clear()
        store.save(pairing.Pairing("c", "t", "red", "now"))
        store.clear()
        self.assertFalse(os.path.exists(self.path))


if __name__ == "__main__":
    unittest.main()
