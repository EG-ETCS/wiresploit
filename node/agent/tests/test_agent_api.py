"""Tests for the Node agent's HTTP API.

Module: test_agent_api
Purpose: Check the routes, the token check and the error format with
    FastAPI's TestClient, a fake pi5la and the real ``args.py``.
Owner: node

Skipped when FastAPI or httpx is missing (node/agent/requirements.txt).
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT_DIR = os.path.dirname(HERE)
NODE_ROOT = os.path.dirname(AGENT_DIR)
sys.path.insert(0, AGENT_DIR)

try:
    import httpx  # noqa: F401  (TestClient needs it)
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None

TOKEN = "test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CAPTURE = {
    "rate": "2M",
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
            "options": {"baud": 115200},
        }
    ],
}


@unittest.skipIf(TestClient is None, "FastAPI or httpx is not installed")
class TestApi(unittest.TestCase):
    def setUp(self):
        import agent_api
        from agent_state import NodeAgent
        from capture_runner import CaptureRunner, load_args_module

        self.tmp = tempfile.mkdtemp(prefix="agent-api-")
        args = load_args_module(NODE_ROOT)
        self.runner = CaptureRunner(
            os.path.join(HERE, "fake_pi5la.py"),
            args.capture_command,
            start_check_s=0.2,
            stop_grace_s=1,
        )
        agent = NodeAgent(
            "pi5la-02",
            self.tmp,
            self.runner,
            [
                {
                    "id": "onboard",
                    "kind": "logic_analyzer",
                    "name": "Onboard logic analyzer",
                    "available": True,
                    "capture_supported": True,
                    "detail": {
                        "channels": [1, 2, 4, 8],
                        "base_gpio": 2,
                        "max_rate": "200M",
                    },
                }
            ],
        )
        self.client = TestClient(agent_api.create_app(agent, TOKEN))

    def tearDown(self):
        self.runner.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def post(self, path, body=None):
        return self.client.post("/api/v1" + path, json=body, headers=AUTH)

    def test_node_without_token_is_identity_only(self):
        body = self.client.get("/api/v1/node").json()
        self.assertEqual(body["node_id"], "pi5la-02")
        self.assertEqual(body["state"], "Online")
        self.assertNotIn("capture", body)

    def test_node_with_token_is_full(self):
        body = self.client.get("/api/v1/node", headers=AUTH).json()
        self.assertEqual(body["capture"]["max_rate"], "200M")
        self.assertIsNone(body["session_id"])

    def test_orders_need_the_token(self):
        response = self.client.post("/api/v1/sessions", json={"session_id": "S-42"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.json(),
            {
                "error": "unauthorized",
                "detail": "missing or wrong token",
                "state": "Online",
            },
        )
        wrong = self.client.post(
            "/api/v1/sessions",
            json={"session_id": "S-42"},
            headers={"Authorization": "Bearer nope"},
        )
        self.assertEqual(wrong.status_code, 401)

    def test_full_session(self):
        created = self.post(
            "/sessions", {"session_id": "S-42", "config": {"dut_id": "router-a"}}
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["state"], "Ready")
        self.assertEqual(
            self.post(
                "/sessions", {"session_id": "S-42", "config": {"dut_id": "router-a"}}
            ).status_code,
            200,
        )

        started = self.post("/sessions/S-42/capture/start", CAPTURE)
        self.assertEqual(started.status_code, 200, started.text)
        self.assertEqual(started.json()["state"], "Running")
        self.assertIn("--monitor", started.json()["capture"]["pi5la_args"])

        session = self.client.get("/api/v1/sessions/S-42", headers=AUTH).json()
        self.assertEqual(session["capture"]["state"], "running")

        stopped = self.post("/sessions/S-42/capture/stop")
        self.assertEqual(stopped.json()["state"], "Ready")
        self.assertEqual(stopped.json()["capture"]["bursts"], 1)

        closed = self.post("/sessions/S-42/close")
        self.assertEqual(
            closed.json(), {"session_id": "S-42", "state": "Online", "bursts": 1}
        )

    def test_unknown_field_is_invalid_config_with_field(self):
        response = self.post(
            "/sessions", {"session_id": "S-42", "config": {"dutid": "x"}}
        )
        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertEqual(body["error"], "invalid_config")
        self.assertEqual(body["field"], "config.dutid")
        self.assertEqual(body["state"], "Online")

    def test_common_config_keeps_session_name_and_dut(self):
        config = {
            "name": "Lock run 1",
            "analyst": "Analyst A",
            "dut": {"dut_id": "DUT-1", "name": "Smart lock", "voltage_v": 3.3},
        }
        response = self.post("/sessions", {"session_id": "S-42", "config": config})
        self.assertEqual(response.status_code, 201)
        with open(os.path.join(self.tmp, "S-42", "session.json")) as stored_file:
            stored = json.load(stored_file)
        self.assertEqual(stored["config"]["dut_id"], "DUT-1")
        self.assertEqual(stored["config"]["dut"]["voltage_v"], 3.3)

    def test_dut_ids_that_disagree_are_refused(self):
        config = {"dut_id": "DUT-2", "dut": {"dut_id": "DUT-1", "name": "lock"}}
        response = self.post("/sessions", {"session_id": "S-42", "config": config})
        self.assertEqual(response.status_code, 400)

    def test_another_open_session_is_named_in_the_conflict(self):
        self.post("/sessions", {"session_id": "S-42"})
        response = self.post("/sessions", {"session_id": "S-43"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["session_id"], "S-42")

    def test_bad_session_id_is_refused(self):
        response = self.post("/sessions", {"session_id": "../etc"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["field"], "session_id")

    def test_options_of_another_protocol_are_refused(self):
        self.post("/sessions", {"session_id": "S-42"})
        bus = dict(CAPTURE["buses"][0], options={"mode": 0})
        response = self.post("/sessions/S-42/capture/start", dict(CAPTURE, buses=[bus]))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_config")
        self.assertIn("buses.0", response.json()["field"])

    def test_plan_error_names_the_field(self):
        self.post("/sessions", {"session_id": "S-42"})
        bus = dict(CAPTURE["buses"][0], wires={"rx": 1})
        response = self.post("/sessions/S-42/capture/start", dict(CAPTURE, buses=[bus]))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["field"], "buses.0.wires")

    def test_wrong_state_reports_the_state(self):
        self.post("/sessions", {"session_id": "S-42"})
        response = self.post("/sessions", {"session_id": "S-43"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "wrong_state")
        self.assertEqual(response.json()["state"], "Ready")

    def test_unknown_session_is_404(self):
        response = self.post("/sessions/S-9/capture/stop")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"], "no_such_session")

    def test_unknown_route_uses_the_error_format(self):
        response = self.client.get("/api/v1/nothing", headers=AUTH)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"], "not_found")

    def test_openapi_lists_the_routes(self):
        paths = self.client.get("/openapi.json").json()["paths"]
        for path in (
            "/api/v1/node",
            "/api/v1/sessions",
            "/api/v1/sessions/{session_id}/capture/start",
            "/api/v1/sessions/{session_id}/close",
        ):
            self.assertIn(path, paths)


if __name__ == "__main__":
    unittest.main()
