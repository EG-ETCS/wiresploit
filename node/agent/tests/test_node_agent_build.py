"""Tests for node_agent.build().

Module: test_node_agent_build
Purpose: Check that build() connects the status reporter, the LED, the
    identify route and the core-lost handler, with no real network or GPIO.
Owner: node

Skipped when FastAPI or httpx is missing (node/agent/requirements.txt).
"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT_DIR = os.path.dirname(HERE)
NODE_ROOT = os.path.dirname(AGENT_DIR)
sys.path.insert(0, AGENT_DIR)
sys.path.insert(0, os.path.join(NODE_ROOT, "lib"))

try:
    import httpx  # noqa: F401  (TestClient needs it)
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None


@unittest.skipIf(TestClient is None, "FastAPI or httpx is not installed")
class TestBuild(unittest.TestCase):
    def setUp(self):
        import node_config

        self.tmp = tempfile.mkdtemp(prefix="agent-build-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.environ = {
            "CAPTURES_DIR": os.path.join(self.tmp, "captures"),
            "PAIRING_FILE": os.path.join(self.tmp, "pairing.json"),
            "PI5LA_BIN": os.path.join(HERE, "fake_pi5la.py"),
            "LED_PINS": "",
        }
        self.load = lambda extra=None: node_config.load_config(
            NODE_ROOT, environ={**self.environ, **(extra or {})}
        )

    def build(self, extra=None):
        import node_agent

        return node_agent.build(self.load(extra), 8701)

    def test_build_wires_reporter_led_and_identify(self):
        app, agent, reporter, _watcher, led = self.build()
        self.assertEqual(reporter.on_core_lost, agent.on_core_lost)
        self.assertEqual(reporter.on_led_color, led.set_color)
        self.assertEqual(agent.on_pairing_change, reporter.notify)
        with mock.patch.object(led, "identify") as identify:
            reply = TestClient(app).post(
                "/api/v1/identify", json={"color": "blue", "seconds": 5}
            )
        self.assertEqual(reply.status_code, 200)
        identify.assert_called_once_with("blue", 5)

    def test_no_led_pins_gives_a_driver_that_does_nothing(self):
        from led import NullDriver

        led = self.build()[4]
        self.assertIsInstance(led._driver, NullDriver)

    def test_revoked_removes_the_pairing_file(self):
        from pairing import Pairing

        _app, agent, reporter, _watcher, _led = self.build()
        pairing = Pairing("core-1", "t" * 43, "blue", "2026-01-01T00:00:00Z")
        with open(self.environ["PAIRING_FILE"], "w", encoding="utf-8") as handle:
            handle.write("{}")
        agent.pairing = pairing
        with mock.patch.object(agent, "on_core_lost") as lost:
            reporter.on_revoked(pairing.token)
        self.assertIsNone(agent.pairing)
        self.assertFalse(os.path.exists(self.environ["PAIRING_FILE"]))
        lost.assert_called_once_with()

    def test_events_follow_the_paired_core_when_fluent_bit_url_is_unset(self):
        from pairing import Pairing

        _app, agent, reporter, _watcher, _led = self.build(
            {"CORE_URL": "http://core.example:8000", "FLUENT_BIT_URL": ""}
        )
        self.assertEqual(agent.runner.events_url, reporter.events_url)
        agent.pairing = Pairing("core-1", "t" * 43, "blue", "2026-01-01T00:00:00Z")
        env = agent.runner.process_env()
        self.assertEqual(env["FLUENT_BIT_URL"], "http://core.example:9880/")

    def test_hand_set_fluent_bit_url_wins(self):
        _app, agent, _reporter, _watcher, _led = self.build(
            {"FLUENT_BIT_URL": "http://198.51.100.20:9880/"}
        )
        self.assertIsNone(agent.runner.events_url)
        self.assertIsNone(agent.runner.process_env())

    def test_unpaired_node_leaves_pi5la_environment_alone(self):
        _app, agent, _reporter, _watcher, _led = self.build({"FLUENT_BIT_URL": ""})
        self.assertIsNone(agent.runner.process_env())

    def test_revoked_ignores_a_token_that_was_replaced(self):
        from pairing import Pairing

        _app, agent, reporter, _watcher, _led = self.build()
        newer = Pairing("core-1", "n" * 43, "blue", "2026-01-01T00:00:00Z")
        agent.pairing = newer
        with mock.patch.object(agent, "on_core_lost") as lost:
            reporter.on_revoked("o" * 43)
        self.assertIs(agent.pairing, newer)
        lost.assert_not_called()


if __name__ == "__main__":
    unittest.main()
