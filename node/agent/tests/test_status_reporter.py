"""Tests for the status reporter against the fake Core.

Module: test_status_reporter
Purpose: Check the status PUT: its URL, token, body and reasons, the
    heartbeat, the retry after Core comes back, and stopping on 401.
Owner: node

Plain unittest, so it runs with ``python3 <file>`` as well as pytest. Uses
short intervals so the whole file runs in a few seconds.
"""

import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT_DIR = os.path.dirname(HERE)
sys.path.insert(0, AGENT_DIR)

from fake_core import FakeCore
from status_reporter import StatusReporter, local_address, status_url

TOKEN = "test-token"


def fake_status():
    return {
        "node_id": "pi5la-02",
        "state": "Online",
        "session_id": None,
        "capture": {"state": "idle", "bursts": 0},
        "actions": {"state": "idle", "action_id": None},
        "last_error": None,
    }


class TestHelpers(unittest.TestCase):
    def test_status_url(self):
        self.assertEqual(
            status_url("http://core:8000/", "pi5la-02"),
            "http://core:8000/api/v1/nodes/pi5la-02/status",
        )

    def test_status_url_quotes_the_node_id(self):
        self.assertTrue(
            status_url("http://core:8000", "a/b").endswith("/nodes/a%2Fb/status")
        )

    def test_local_address_has_the_port(self):
        self.assertRegex(
            local_address("http://127.0.0.1:8000", 8701), r"^http://[\d.]+:8701$"
        )


class TestReporter(unittest.TestCase):
    def setUp(self):
        self.core = FakeCore(TOKEN).start()
        self.reporter = None

    def tearDown(self):
        if self.reporter is not None:
            self.reporter.stop()
        self.core.stop()

    def make(self, token=TOKEN, heartbeat_s=0.3):
        self.reporter = StatusReporter(
            fake_status,
            status_url(self.core.url, "pi5la-02"),
            token,
            "http://192.0.2.10:8701",
            lambda: "2026-12-05T08:00:00.000000000Z",
            heartbeat_s=heartbeat_s,
            backoff_first_s=0.1,
            backoff_max_s=0.4,
        )
        return self.reporter

    def test_first_status_says_start_and_carries_address(self):
        self.make().start()
        first = self.core.wait_for(1)[0]
        self.assertEqual(first["reason"], "start")
        self.assertEqual(first["node_id_in_path"], "pi5la-02")
        self.assertEqual(first["address"], "http://192.0.2.10:8701")
        self.assertEqual(first["state"], "Online")
        self.assertEqual(first["sent_at"], "2026-12-05T08:00:00.000000000Z")

    def test_heartbeat_follows(self):
        self.make(heartbeat_s=0.1).start()
        statuses = self.core.wait_for(3)
        self.assertEqual(
            [s["reason"] for s in statuses[1:3]], ["heartbeat", "heartbeat"]
        )

    def test_notify_sends_a_change_at_once(self):
        self.make(heartbeat_s=10).start()
        self.core.wait_for(1)
        started = time.monotonic()
        self.reporter.notify()
        statuses = self.core.wait_for(2)
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(statuses[1]["reason"], "change")

    def test_retries_until_core_answers_then_says_start(self):
        self.core.answer = 503
        self.make(heartbeat_s=10).start()
        time.sleep(0.5)
        self.assertEqual(self.core.statuses, [])
        self.core.answer = 204
        first = self.core.wait_for(1)[0]
        self.assertEqual(first["reason"], "start")

    def test_wrong_token_stops_reporting(self):
        self.make(token="wrong").start()
        deadline = time.monotonic() + 3
        while not self.reporter.revoked and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(self.reporter.revoked)
        self.assertEqual(self.core.statuses, [])

    def test_core_down_is_not_an_exception(self):
        reporter = StatusReporter(
            fake_status,
            "http://127.0.0.1:9/api/v1/nodes/x/status",
            TOKEN,
            "http://x:8701",
            lambda: "t",
        )
        self.assertFalse(reporter.send_once("start"))


if __name__ == "__main__":
    unittest.main()
