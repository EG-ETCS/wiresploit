"""Tests for the status reporter against the fake Core.

Module: test_status_reporter
Purpose: Check the status PUT (URL, token, body, reasons, heartbeat, retry,
    legacy NODE_TOKEN mode against the fake Core) and, with a fake finder and
    fake senders, the announce, the pairing rules and Core lost.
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

from core_finder import CoreRecord, fixed_core
from fake_core import FakeCore
from pairing import Pairing
from status_reporter import (
    FixedFinder,
    StatusReporter,
    local_address,
    status_url,
)

TOKEN = "test-token"


CAPS = [{"kind": "uart", "name": "ttyS0"}]


def fake_status():
    return {
        "node_id": "pi5la-02",
        "state": "Online",
        "session_id": None,
        "capture": {"state": "idle", "bursts": 0},
        "actions": {"state": "idle", "action_id": None},
        "last_error": None,
        "capabilities_rev": "rev1",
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

    def make(self, token=TOKEN, heartbeat_s=0.3, get_status=fake_status, pairing=None):
        self.reporter = StatusReporter(
            get_status,
            FixedFinder(fixed_core(self.core.url)),
            lambda: pairing,
            lambda core: "http://192.0.2.10:8701",
            lambda: "2026-12-05T08:00:00.000000000Z",
            heartbeat_s=heartbeat_s,
            get_capabilities=lambda: CAPS,
            legacy_token=token if pairing is None else "",
            legacy_core=fixed_core(self.core.url),
        )
        return self.reporter

    def wait_until(self, condition, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if condition():
                return True
            time.sleep(0.02)
        return condition()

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
        self.make(heartbeat_s=0.1).start()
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

    def test_start_send_carries_list(self):
        self.make().start()
        first = self.core.wait_for(1)[0]
        self.assertEqual(first["capabilities"], CAPS)

    def test_start_without_rev_sends_no_list(self):
        def no_rev():
            return {**fake_status(), "capabilities_rev": None}

        self.make(get_status=no_rev).start()
        first = self.core.wait_for(1)[0]
        self.assertEqual(first["reason"], "start")
        self.assertNotIn("capabilities", first)

    def test_heartbeat_omits_list_after_ack(self):
        self.make(heartbeat_s=0.1).start()
        statuses = self.core.wait_for(4)
        self.assertIn("capabilities", statuses[0])
        for later in statuses[1:4]:
            self.assertNotIn("capabilities", later)

    def test_resends_list_when_core_forgot(self):
        self.make(heartbeat_s=0.1).start()
        self.core.wait_for(3)
        self.core.forget("pi5la-02")
        count = len(self.core.statuses)
        self.assertTrue(
            self.wait_until(
                lambda: any("capabilities" in s for s in self.core.statuses[count:])
            )
        )

    def test_change_sends_list(self):
        state = {"rev": "rev1", "caps": CAPS}
        new_caps = CAPS + [{"kind": "spi", "name": "spidev0.0"}]

        def status():
            return dict(fake_status(), capabilities_rev=state["rev"])

        self.make(heartbeat_s=10, get_status=status)
        self.reporter.get_capabilities = lambda: state["caps"]
        self.reporter.start()
        self.core.wait_for(1)
        state["rev"], state["caps"] = "rev2", new_caps
        self.reporter.notify()
        statuses = self.core.wait_for(2)
        self.assertEqual(statuses[1]["reason"], "change")
        self.assertEqual(statuses[1]["capabilities"], new_caps)

    def test_failed_send_keeps_acked_rev(self):
        self.make()
        reporter = self.reporter
        reporter.send_put = lambda url, body, token: (200, {"capabilities_rev": "rev1"})
        reporter.tick()
        self.assertEqual(reporter.acked_rev, "rev1")
        reporter.send_put = lambda url, body, token: (503, {})
        reporter.tick()
        self.assertEqual(reporter.acked_rev, "rev1")

    def test_core_down_is_not_an_exception(self):
        reporter = StatusReporter(
            fake_status,
            FixedFinder(fixed_core("http://127.0.0.1:9")),
            lambda: None,
            lambda core: "http://x:8701",
            lambda: "t",
            legacy_token=TOKEN,
            legacy_core=fixed_core("http://127.0.0.1:9"),
        )
        reporter.tick()
        self.assertEqual(reporter._failures, 1)

    def test_paired_status_uses_the_pairing_token(self):
        self.make(pairing=PAIRING_X)
        self.core.token = "p" * 43
        self.reporter.start()
        self.assertEqual(self.core.wait_for(1)[0]["reason"], "start")


PAIRING_X = Pairing("core-a", "p" * 43, "green", "2026-12-05T08:00:00Z")
CORE_A = CoreRecord("core-a", "http://core-a:8000")
CORE_B = CoreRecord("core-b", "http://core-b:8000")


class FakeFinder:
    def __init__(self, *cores):
        self.records = list(cores)

    def cores(self):
        return list(self.records)

    def find(self, core_id):
        return next((c for c in self.records if c.core_id == core_id), None)


class TestTick(unittest.TestCase):
    """tick() with a fake finder and fake senders: no threads, no sockets."""

    def setUp(self):
        self.puts = []
        self.posts = []
        self.put_code = 200
        self.put_reply = {"led_color": "green"}
        self.pairing = None
        self.finder = FakeFinder()
        self.lost = 0
        self.revoked = 0
        self.revoked_tokens = []
        self.colors = []

    def put(self, url, body, token):
        self.puts.append((url, body, token))
        if self.put_code == "down":
            raise OSError("no route")
        return self.put_code, self.put_reply

    def post(self, url, body):
        self.posts.append((url, body))
        return 200, {"core_id": "core-a", "paired": False}

    def on_revoked(self, token):
        self.revoked += 1
        self.revoked_tokens.append(token)
        self.pairing = None

    def make(self, **kwargs):
        options = {
            "lost_after": 3,
            "on_core_lost": lambda: setattr(self, "lost", self.lost + 1),
            "on_led_color": self.colors.append,
            "on_revoked": self.on_revoked,
            "send_put": self.put,
            "send_post": self.post,
        }
        options.update(kwargs)
        return StatusReporter(
            lambda: dict(fake_status(), name="Bench Node"),
            self.finder,
            lambda: self.pairing,
            lambda core: "http://192.0.2.10:8701",
            lambda: "t",
            **options,
        )

    def test_unpaired_announces_to_every_core(self):
        self.finder = FakeFinder(CORE_A, CORE_B)
        reporter = self.make()
        reporter.tick()
        self.assertEqual(
            sorted(url for url, _ in self.posts),
            [
                "http://core-a:8000/api/v1/nodes/announce",
                "http://core-b:8000/api/v1/nodes/announce",
            ],
        )
        for _, body in self.posts:
            self.assertEqual(
                body,
                {
                    "node_id": "pi5la-02",
                    "name": "Bench Node",
                    "address": "http://192.0.2.10:8701",
                },
            )
        self.assertEqual(reporter.mode, "unpaired")
        self.assertEqual(self.puts, [])

    def test_unpaired_no_core_mode_looking(self):
        reporter = self.make()
        reporter.tick()
        self.assertEqual(reporter.mode, "looking")
        self.assertEqual(self.posts, [])

    def test_paired_reporter_never_sends_to_other_core(self):
        self.finder = FakeFinder(CORE_A, CORE_B)
        self.pairing = PAIRING_X
        reporter = self.make()
        reporter.tick()
        reporter.tick()
        self.assertEqual(self.posts, [])
        self.assertEqual(
            {url for url, _, _ in self.puts},
            {"http://core-a:8000/api/v1/nodes/pi5la-02/status"},
        )
        self.assertEqual({token for _, _, token in self.puts}, {"p" * 43})
        self.assertEqual(reporter.mode, "paired")

    def test_core_moves_keeps_pairing(self):
        self.finder = FakeFinder(CORE_A)
        self.pairing = PAIRING_X
        reporter = self.make()
        reporter.tick()
        self.finder.records = [CoreRecord("core-a", "http://core-a-new:8000")]
        reporter.tick()
        self.assertEqual(
            self.puts[-1][0], "http://core-a-new:8000/api/v1/nodes/pi5la-02/status"
        )

    def test_led_color_from_reply_passed_on(self):
        self.finder = FakeFinder(CORE_A)
        self.pairing = PAIRING_X
        self.put_reply = {"led_color": "orange"}
        self.make().tick()
        self.assertEqual(self.colors, ["orange"])

    def test_null_led_color_resets_the_colour(self):
        self.finder = FakeFinder(CORE_A)
        self.pairing = PAIRING_X
        self.put_reply = {"led_color": None}
        self.make().tick()
        self.assertEqual(self.colors, [None])

    def test_announce_stops_once_paired_mid_round(self):
        self.finder = FakeFinder(CORE_A, CORE_B)

        def post(url, body):
            self.posts.append((url, body))
            self.pairing = PAIRING_X  # Core A paired the Node during this POST
            return 200, {"core_id": "core-a", "paired": False}

        self.make(send_post=post).tick()
        self.assertEqual(len(self.posts), 1)

    def test_401_unpairs_and_announces_next_tick(self):
        self.finder = FakeFinder(CORE_A)
        self.pairing = PAIRING_X
        self.put_code = 401
        reporter = self.make()
        reporter.tick()
        self.assertEqual(self.revoked, 1)
        self.assertEqual(self.revoked_tokens, [PAIRING_X.token])
        self.assertEqual(self.posts, [])
        reporter.tick()
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(reporter.mode, "unpaired")
        self.assertEqual(self.lost, 0)

    def test_core_lost_stops_capture_once(self):
        self.finder = FakeFinder(CORE_A)
        self.pairing = PAIRING_X
        self.put_code = "down"
        reporter = self.make()
        for _ in range(5):
            reporter.tick()
        self.assertEqual(self.lost, 1)
        self.assertEqual(reporter.mode, "lost")

    def test_core_not_found_counts_as_failed(self):
        self.pairing = PAIRING_X
        reporter = self.make()
        for _ in range(3):
            reporter.tick()
        self.assertEqual(self.lost, 1)
        self.assertEqual(self.puts, [])

    def test_two_failures_are_not_lost(self):
        self.finder = FakeFinder(CORE_A)
        self.pairing = PAIRING_X
        self.put_code = "down"
        reporter = self.make()
        reporter.tick()
        reporter.tick()
        self.assertEqual(self.lost, 0)

    def test_core_back_after_lost_mode_paired(self):
        self.finder = FakeFinder(CORE_A)
        self.pairing = PAIRING_X
        self.put_code = "down"
        reporter = self.make()
        for _ in range(4):
            reporter.tick()
        self.put_code = 200
        reporter.tick()
        self.assertEqual(reporter.mode, "paired")
        self.assertEqual(self.puts[-1][1]["reason"], "start")
        self.put_code = "down"
        for _ in range(3):
            reporter.tick()
        self.assertEqual(self.lost, 2)  # a new loss fires again

    def test_legacy_token_without_pairing_sends_status_not_announce(self):
        reporter = self.make(
            legacy_token="n" * 43, legacy_core=CoreRecord("", "http://legacy:8000")
        )
        reporter.tick()
        self.assertEqual(self.posts, [])
        self.assertEqual(
            self.puts[0][0], "http://legacy:8000/api/v1/nodes/pi5la-02/status"
        )
        self.assertEqual(self.puts[0][2], "n" * 43)

    def test_pairing_takes_precedence_over_legacy_token(self):
        self.finder = FakeFinder(CORE_A)
        self.pairing = PAIRING_X
        reporter = self.make(
            legacy_token="n" * 43, legacy_core=CoreRecord("", "http://legacy:8000")
        )
        reporter.tick()
        self.assertEqual(
            self.puts[0][0], "http://core-a:8000/api/v1/nodes/pi5la-02/status"
        )
        self.assertEqual(self.puts[0][2], "p" * 43)

    def test_legacy_401_stops_without_unpairing(self):
        self.put_code = 401
        reporter = self.make(
            legacy_token="n" * 43, legacy_core=CoreRecord("", "http://legacy:8000")
        )
        reporter.tick()
        self.assertTrue(reporter.revoked)
        self.assertEqual(self.revoked, 0)

    def test_legacy_401_then_pairing_resumes_status(self):
        self.finder = FakeFinder(CORE_A)
        self.put_code = 401
        reporter = self.make(
            legacy_token="n" * 43, legacy_core=CoreRecord("", "http://legacy:8000")
        )
        reporter.tick()
        reporter.tick()
        self.assertEqual(len(self.puts), 1)  # no further legacy sends
        self.assertEqual(len(self.posts), 1)  # announces so it can be paired
        self.put_code = 200
        self.pairing = PAIRING_X
        reporter.tick()
        self.assertEqual(self.puts[-1][2], "p" * 43)
        self.assertEqual(reporter.mode, "paired")

    def test_core_lost_retries_until_closed(self):
        self.finder = FakeFinder(CORE_A)
        self.pairing = PAIRING_X
        self.put_code = "down"
        results = [False, False, True]
        calls = []

        def lost():
            calls.append(1)
            return results[len(calls) - 1] if len(calls) <= 3 else True

        reporter = self.make(on_core_lost=lost)
        for _ in range(8):
            reporter.tick()
        self.assertEqual(len(calls), 3)

    def test_legacy_core_lost_fires(self):
        self.put_code = "down"
        reporter = self.make(
            legacy_token="n" * 43, legacy_core=CoreRecord("", "http://legacy:8000")
        )
        for _ in range(3):
            reporter.tick()
        self.assertEqual(self.lost, 1)

    def test_fixed_url_accepts_any_core_id_once_paired(self):
        self.finder = FixedFinder(fixed_core("http://fixed:8000"))
        self.pairing = PAIRING_X
        self.make().tick()
        self.assertEqual(
            self.puts[0][0], "http://fixed:8000/api/v1/nodes/pi5la-02/status"
        )

    def test_events_url_is_the_paired_cores_from_mdns(self):
        self.finder = FakeFinder(
            CoreRecord("core-a", "http://core-a:8000", "http://core-a:9880"),
            CoreRecord("core-b", "http://core-b:8000", "http://core-b:9880"),
        )
        self.pairing = PAIRING_X
        self.assertEqual(self.make().events_url(), "http://core-a:9880/")

    def test_events_url_follows_the_core_to_a_new_address(self):
        self.finder = FakeFinder(
            CoreRecord("core-a", "http://core-a:8000", "http://core-a:9880")
        )
        self.pairing = PAIRING_X
        reporter = self.make()
        self.finder.records = [
            CoreRecord("core-a", "http://moved:8000", "http://moved:9880")
        ]
        self.assertEqual(reporter.events_url(), "http://moved:9880/")

    def test_events_url_none_when_not_paired(self):
        self.finder = FakeFinder(CORE_A)
        self.assertIsNone(self.make().events_url())

    def test_events_url_none_when_paired_core_not_found(self):
        self.finder = FakeFinder(CORE_B)
        self.pairing = PAIRING_X
        self.assertIsNone(self.make().events_url())

    def test_events_url_none_when_record_has_no_events_port(self):
        self.finder = FakeFinder(CORE_A)  # no events port in its TXT record
        self.pairing = PAIRING_X
        self.assertIsNone(self.make().events_url())

    def test_events_url_for_core_url_is_its_host_on_9880(self):
        self.finder = FixedFinder(fixed_core("http://fixed:8000"))
        self.pairing = PAIRING_X
        self.assertEqual(self.make().events_url(), "http://fixed:9880/")

    def test_events_url_in_legacy_mode_is_the_legacy_cores(self):
        reporter = self.make(
            legacy_token="L" * 43, legacy_core=fixed_core("http://legacy:8000")
        )
        self.assertEqual(reporter.events_url(), "http://legacy:9880/")


if __name__ == "__main__":
    unittest.main()
