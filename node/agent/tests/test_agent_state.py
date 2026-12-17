"""Tests for the Node agent's state machine and capture runner.

Module: test_agent_state
Purpose: Run every order against the real ``args.capture_command()`` and a
    fake pi5la (tests/fake_pi5la.py), with no FastAPI and no Pi.
Owner: node

Plain unittest, so it runs with ``python3 <file>`` as well as pytest.
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT_DIR = os.path.dirname(HERE)
NODE_ROOT = os.path.dirname(AGENT_DIR)
sys.path.insert(0, AGENT_DIR)

from agent_errors import AgentError
from agent_state import (
    CLOSED,
    ONLINE,
    READY,
    RUNNING,
    NodeAgent,
    read_json,
)
from capture_plan import build_plan
from capture_runner import CaptureRunner, capture_form, load_args_module

ARGS = load_args_module(NODE_ROOT)
FAKE_PI5LA = os.path.join(HERE, "fake_pi5la.py")

SESSION_CONFIG = {"dut_id": "router-a", "analyst": "analyst-1"}
CAPTURE_CONFIG = {
    "rate": "2M",
    "mode": "monitor",
    "gap": "100ms",
    "pre": "10ms",
    "post": "50ms",
    "channels": [
        {
            "channel": 0,
            "name": "console_rx",
            "protocol": "uart",
            "type": "rx",
            "bus_name": "console",
        }
    ],
    "buses": [
        {
            "bus_name": "console",
            "protocol": "uart",
            "wires": {"rx": 0},
            "options": {
                "baud": 115200,
                "data_bits": 8,
                "parity": "none",
                "stop_bits": 1,
            },
        }
    ],
}

FAKE_ENV_KEYS = ("FAKE_PI5LA_FAIL", "FAKE_PI5LA_EXIT_AFTER", "FAKE_PI5LA_IGNORE_SIGINT")


class AgentTestCase(unittest.TestCase):
    """A NodeAgent in a temporary captures folder, with a fake pi5la."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="agent-test-")
        self.captures = os.path.join(self.tmp, "captures")
        os.makedirs(self.captures)
        self.changes = 0
        self.runner = CaptureRunner(
            FAKE_PI5LA, ARGS.capture_command, start_check_s=0.2, stop_grace_s=1
        )
        self.agent = NodeAgent(
            "pi5la-02", self.captures, self.runner, on_change=self._on_change
        )
        for key in FAKE_ENV_KEYS:
            os.environ.pop(key, None)

    def tearDown(self):
        self.runner.stop()
        for key in FAKE_ENV_KEYS:
            os.environ.pop(key, None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _on_change(self):
        self.changes += 1

    def open_session(self, session_id="S-42"):
        return self.agent.create_session(session_id, dict(SESSION_CONFIG))

    def assertAgentError(self, status, code, call, *args):
        with self.assertRaises(AgentError) as caught:
            call(*args)
        self.assertEqual(caught.exception.status, status)
        self.assertEqual(caught.exception.code, code)
        return caught.exception


class TestCaptureForm(unittest.TestCase):
    def test_one_uart_bus_maps_to_forwarding_fields(self):
        plan, _ = build_plan(CAPTURE_CONFIG)
        form = capture_form(plan, "router-a")
        self.assertTrue(form["monitor"])
        self.assertTrue(form["ship"])
        self.assertEqual(form["channels"], 1)
        self.assertEqual(form["ship_protocol"], "uart")
        self.assertEqual(form["decode_channel"], 0)
        self.assertEqual(form["baud"], 115200)
        self.assertEqual(form["dut_id"], "router-a")

    def test_raw_plan_has_no_decode_fields(self):
        config = dict(
            CAPTURE_CONFIG,
            channels=[
                {
                    "channel": 1,
                    "name": "reset",
                    "protocol": "raw",
                    "type": "level",
                    "bus_name": "reset",
                }
            ],
            buses=[{"bus_name": "reset", "protocol": "raw", "wires": {"level": 1}}],
        )
        plan, _ = build_plan(config)
        form = capture_form(plan, None)
        self.assertEqual(form["ship_protocol"], "raw")
        self.assertEqual(form["channels"], 2)
        self.assertNotIn("baud", form)
        self.assertEqual(form["dut_id"], "")


class TestSessions(AgentTestCase):
    def test_starts_online(self):
        self.assertEqual(self.agent.state, ONLINE)
        self.assertIsNone(self.agent.status()["session_id"])

    def test_create_session_logs_its_steps(self):
        with self.assertLogs("node_agent.timing", level="INFO") as logs:
            self.open_session()
        line = logs.output[-1]
        self.assertIn("session_open session_id=S-42 HTTP 201 in", line)
        self.assertIn("order_wait", line)
        self.assertIn("write_session", line)

    def test_create_session_writes_session_json(self):
        status, body = self.open_session()
        self.assertEqual(status, 201)
        self.assertEqual(body["state"], READY)
        record = read_json(os.path.join(self.captures, "S-42", "session.json"))
        self.assertEqual(record["config"], SESSION_CONFIG)
        self.assertIsNone(record["closed"])
        self.assertEqual(self.changes, 1)

    def test_create_same_session_again_is_200(self):
        _, first = self.open_session()
        status, again = self.open_session()
        self.assertEqual(status, 200)
        self.assertEqual(again, first)
        self.assertEqual(self.changes, 1)

    def test_second_session_is_refused(self):
        self.open_session()
        error = self.assertAgentError(409, "wrong_state", self.open_session, "S-43")
        self.assertIn("S-42", error.detail)

    def test_closed_session_id_cannot_be_reused(self):
        self.open_session()
        self.agent.close_session("S-42")
        self.assertAgentError(409, "wrong_state", self.open_session, "S-42")

    def test_session_open_when_the_agent_restarted_is_picked_up(self):
        self.open_session()
        restarted = NodeAgent("pi5la-02", self.captures, self.runner)
        status, body = restarted.create_session("S-42", {"dut_id": "other"})
        self.assertEqual(status, 200)
        self.assertEqual(body["state"], READY)
        # The config it was opened with is kept, not the one sent again.
        self.assertEqual(restarted.session.config, SESSION_CONFIG)
        restarted.close_session("S-42")
        self.assertEqual(restarted.state, ONLINE)

    def test_closed_session_is_refused_after_a_restart(self):
        self.open_session()
        self.agent.close_session("S-42")
        restarted = NodeAgent("pi5la-02", self.captures, self.runner)
        error = self.assertAgentError(
            409, "wrong_state", restarted.create_session, "S-42", {}
        )
        self.assertIn("was closed", error.detail)

    def test_unknown_session_is_404(self):
        self.assertAgentError(404, "no_such_session", self.agent.session_body, "S-1")
        self.assertAgentError(
            404, "no_such_session", self.agent.capture_start, "S-1", CAPTURE_CONFIG
        )
        self.assertAgentError(404, "no_such_session", self.agent.close_session, "S-1")

    def test_close_returns_online_and_marks_closed(self):
        self.open_session()
        body = self.agent.close_session("S-42")
        self.assertEqual(body["state"], ONLINE)
        record = read_json(os.path.join(self.captures, "S-42", "session.json"))
        self.assertTrue(record["closed"])
        self.assertEqual(self.agent.close_session("S-42")["session_id"], "S-42")
        self.assertEqual(self.agent.session_body("S-42")["state"], CLOSED)


class TestCapture(AgentTestCase):
    def test_start_runs_pi5la_in_the_session_folder(self):
        self.open_session()
        body = self.agent.capture_start("S-42", CAPTURE_CONFIG)
        self.assertEqual(body["state"], RUNNING)
        args = body["capture"]["pi5la_args"]
        folder = os.path.join(self.captures, "S-42")
        self.assertEqual(args[args.index("--monitor") + 1], folder)
        self.assertEqual(args[args.index("--dut-id") + 1], "router-a")
        self.assertEqual(args[args.index("--protocol") + 1], "uart")
        self.assertTrue(self.runner.is_running())
        runs = read_json(os.path.join(folder, "capture.json"))["runs"]
        self.assertEqual(runs[0]["config"], CAPTURE_CONFIG)

    def test_start_logs_each_step(self):
        self.open_session()
        with self.assertLogs("node_agent.timing", level="INFO") as logs:
            self.agent.capture_start("S-42", CAPTURE_CONFIG)
        line = logs.output[-1]
        self.assertIn("capture_start session_id=S-42 ok in", line)
        for step in ("order_wait", "build_argv", "write_plan", "write_run",
                     "pi5la_spawn", "pi5la_start"):
            self.assertIn(step, line)

    def test_failed_start_is_logged_as_failed(self):
        with self.assertLogs("node_agent.timing", level="INFO") as logs:
            with self.assertRaises(AgentError):
                self.agent.capture_start("S-404", CAPTURE_CONFIG)
        self.assertIn("capture_start session_id=S-404 failed", logs.output[-1])

    def test_start_writes_the_capture_plan(self):
        self.open_session()
        self.agent.capture_start("S-42", CAPTURE_CONFIG)
        plan = read_json(os.path.join(self.captures, "S-42", "capture_plan.json"))
        self.assertEqual(plan["width"], 1)
        self.assertEqual(
            [b["bus_name"] for b in plan["buses"]],
            [b["bus_name"] for b in CAPTURE_CONFIG["buses"]],
        )
        self.assertEqual(plan["decode"]["protocol"], "uart")

    def test_same_start_again_is_the_same_answer(self):
        self.open_session()
        first = self.agent.capture_start("S-42", CAPTURE_CONFIG)
        again = self.agent.capture_start("S-42", CAPTURE_CONFIG)
        self.assertEqual(again["capture"], first["capture"])

    def test_other_config_while_running_is_refused(self):
        self.open_session()
        self.agent.capture_start("S-42", CAPTURE_CONFIG)
        other = dict(CAPTURE_CONFIG, rate="4M")
        self.assertAgentError(
            409, "wrong_state", self.agent.capture_start, "S-42", other
        )

    def test_refused_value_is_invalid_config(self):
        self.open_session()
        bad = dict(CAPTURE_CONFIG, rate="300M")
        error = self.assertAgentError(
            400, "invalid_config", self.agent.capture_start, "S-42", bad
        )
        self.assertIn("rate", error.detail)
        self.assertEqual(error.extra["field"], "rate")
        self.assertEqual(self.agent.state, READY)
        self.assertFalse(
            os.path.exists(os.path.join(self.captures, "S-42", "capture_plan.json"))
        )

    def test_stop_returns_ready_with_bursts(self):
        self.open_session()
        self.agent.capture_start("S-42", CAPTURE_CONFIG)
        body = self.agent.capture_stop("S-42")
        self.assertEqual(body["state"], READY)
        self.assertEqual(body["capture"]["state"], "stopped")
        self.assertEqual(body["capture"]["bursts"], 1)
        self.assertFalse(self.runner.is_running())
        self.assertEqual(self.agent.capture_stop("S-42"), body)
        run = read_json(os.path.join(self.captures, "S-42", "capture.json"))["runs"][0]
        self.assertEqual(run["exit_code"], 0)

    def test_stop_kills_pi5la_that_ignores_sigint(self):
        os.environ["FAKE_PI5LA_IGNORE_SIGINT"] = "1"
        self.open_session()
        self.agent.capture_start("S-42", CAPTURE_CONFIG)
        started = time.monotonic()
        body = self.agent.capture_stop("S-42")
        self.assertGreaterEqual(time.monotonic() - started, 0.9)
        self.assertEqual(body["capture"]["state"], "stopped")
        self.assertFalse(self.runner.is_running())

    def test_close_stops_a_running_capture(self):
        self.open_session()
        self.agent.capture_start("S-42", CAPTURE_CONFIG)
        body = self.agent.close_session("S-42")
        self.assertEqual(body["state"], ONLINE)
        self.assertEqual(body["bursts"], 1)
        self.assertFalse(self.runner.is_running())

    def test_restart_after_stop_adds_a_run(self):
        self.open_session()
        self.agent.capture_start("S-42", CAPTURE_CONFIG)
        self.agent.capture_stop("S-42")
        self.agent.capture_start("S-42", dict(CAPTURE_CONFIG, rate="4M"))
        runs = read_json(os.path.join(self.captures, "S-42", "capture.json"))["runs"]
        self.assertEqual([run["config"]["rate"] for run in runs], ["2M", "4M"])

    def test_pi5la_failing_at_start_is_start_failed(self):
        os.environ["FAKE_PI5LA_FAIL"] = "1"
        self.open_session()
        error = self.assertAgentError(
            500, "start_failed", self.agent.capture_start, "S-42", CAPTURE_CONFIG
        )
        self.assertIn("/dev/pio0", error.detail)
        self.assertEqual(self.agent.state, READY)
        self.assertIn("/dev/pio0", self.agent.status()["last_error"])

    def test_pi5la_exiting_by_itself_is_reported(self):
        os.environ["FAKE_PI5LA_EXIT_AFTER"] = "0.4"
        changed = threading.Event()
        self.agent.on_change = changed.set
        self.open_session()
        self.agent.capture_start("S-42", CAPTURE_CONFIG)
        changed.clear()
        self.assertTrue(changed.wait(3))
        status = self.agent.status()
        self.assertEqual(status["state"], READY)
        self.assertEqual(status["capture"]["state"], "failed")
        self.assertIn("FIFO stalled", status["last_error"])

    def test_closed_session_reads_back_from_disk(self):
        self.open_session()
        self.agent.capture_start("S-42", CAPTURE_CONFIG)
        self.agent.close_session("S-42")
        body = self.agent.session_body("S-42")
        self.assertEqual(body["state"], CLOSED)
        self.assertEqual(body["capture"]["bursts"], 1)
        self.assertTrue(body["capture"]["stopped"])

    def test_node_info_carries_capabilities(self):
        onboard = {
            "id": "onboard",
            "kind": "logic_analyzer",
            "name": "Onboard logic analyzer",
            "available": True,
            "capture_supported": True,
            "detail": {"channels": [1, 2], "base_gpio": 2, "max_rate": "200M"},
        }
        self.agent.set_capabilities([onboard], "abc")
        info = self.agent.node_info()
        self.assertEqual(info["capabilities_rev"], "abc")
        self.assertEqual(info["capabilities"], [onboard])
        self.assertEqual(info["capture"], onboard["detail"])
        self.assertIn("capture", info["functions"])

    def test_node_info_without_onboard(self):
        info = self.agent.node_info()
        self.assertEqual(info["capture"], {})
        self.assertNotIn("capture", info["functions"])

    def test_status_has_rev_not_list(self):
        self.agent.set_capabilities([], "abc")
        status = self.agent.status()
        self.assertNotIn("capabilities", status)
        self.assertEqual(status["capabilities_rev"], "abc")

    def test_capture_json_is_valid_json(self):
        self.open_session()
        self.agent.capture_start("S-42", CAPTURE_CONFIG)
        with open(os.path.join(self.captures, "S-42", "capture.json")) as src:
            self.assertIn("runs", json.load(src))


if __name__ == "__main__":
    unittest.main()
