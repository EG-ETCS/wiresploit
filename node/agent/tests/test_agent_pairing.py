"""Tests for the Node agent's pairing routes.

Module: test_agent_pairing
Purpose: Check pair, unpair and identify, and that the paired token opens the
    routes that need a token, with FastAPI's TestClient and a fake pi5la.
Owner: node

Skipped when FastAPI or httpx is missing (node/agent/requirements.txt).
"""

import json
import os
import shutil
import stat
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

CODE = "ABCDE-23456"
CORE_TOKEN = "c" * 43
OVERRIDE = "o" * 43
PAIR_BODY = {
    "code": CODE,
    "token": CORE_TOKEN,
    "core_id": "core-1",
    "led_color": "blue",
}
BEARER = {"Authorization": f"Bearer {CORE_TOKEN}"}


@unittest.skipIf(TestClient is None, "FastAPI or httpx is not installed")
class TestPairingRoutes(unittest.TestCase):
    override = ""

    def setUp(self):
        import agent_api
        from agent_state import NodeAgent
        from capture_runner import CaptureRunner, load_args_module
        from pairing import PairingFile

        self.tmp = tempfile.mkdtemp(prefix="agent-pairing-")
        args = load_args_module(NODE_ROOT)
        self.runner = CaptureRunner(
            os.path.join(HERE, "fake_pi5la.py"),
            args.capture_command,
            start_check_s=0.2,
            stop_grace_s=1,
        )
        self.agent = NodeAgent(
            "10000000abcdef12", self.tmp, self.runner, name="pi5la-02"
        )
        self.changes = 0
        self.agent.on_pairing_change = self._changed
        self.identified = []
        self.pairing_path = os.path.join(self.tmp, "pairing.json")
        self.file = PairingFile(self.pairing_path)
        app = agent_api.create_app(
            self.agent,
            self.override,
            self.file,
            CODE,
            identify=lambda color, seconds: self.identified.append((color, seconds)),
        )
        self.client = TestClient(app)

    def tearDown(self):
        self.runner.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _changed(self):
        self.changes += 1

    def pair(self, **changes):
        return self.client.post("/api/v1/pair", json={**PAIR_BODY, **changes})

    def test_pair_right_code_saves_pairing(self):
        response = self.pair()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"paired": True})
        with open(self.pairing_path, encoding="utf-8") as saved:
            record = json.load(saved)
        self.assertEqual(record["core_id"], "core-1")
        self.assertEqual(record["token"], CORE_TOKEN)
        self.assertEqual(stat.S_IMODE(os.stat(self.pairing_path).st_mode), 0o600)
        info = self.client.get("/api/v1/node").json()
        self.assertTrue(info["paired"])
        self.assertEqual(info["name"], "pi5la-02")
        self.assertEqual(info["node_id"], "10000000abcdef12")
        self.assertEqual(self.changes, 1)
        self.assertEqual(self.agent.status()["name"], "pi5la-02")

    def test_pair_accepts_lower_case_code_without_dash(self):
        self.assertEqual(self.pair(code="abcde23456").status_code, 200)

    def test_pair_wrong_code_403_nothing_saved(self):
        response = self.pair(code="AAAAA-AAAAA")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"], "wrong pairing code")
        self.assertFalse(os.path.exists(self.pairing_path))
        self.assertFalse(self.client.get("/api/v1/node").json()["paired"])
        self.assertEqual(self.changes, 0)

    def test_pair_again_same_core_same_token_200(self):
        self.pair()
        response = self.pair()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.agent.pairing.token, CORE_TOKEN)

    def test_pair_again_same_core_other_token_409(self):
        self.pair()
        response = self.pair(token="d" * 43)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.agent.pairing.token, CORE_TOKEN)

    def test_pair_other_core_409(self):
        self.pair()
        response = self.pair(core_id="core-2")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "already paired with another Core")
        self.assertEqual(self.agent.pairing.core_id, "core-1")

    def test_pair_bad_color_422(self):
        response = self.pair(led_color="white")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["field"], "led_color")
        self.assertFalse(os.path.exists(self.pairing_path))

    def test_paired_token_opens_session_routes(self):
        body = {"session_id": "S-1"}
        self.assertEqual(
            self.client.post("/api/v1/sessions", json=body).status_code, 401
        )
        self.pair()
        self.assertEqual(
            self.client.post("/api/v1/sessions", json=body, headers=BEARER).status_code,
            201,
        )
        full = self.client.get("/api/v1/node", headers=BEARER).json()
        self.assertIn("capture", full)

    def test_wrong_token_after_pairing_401(self):
        self.pair()
        bad = {"Authorization": "Bearer " + "x" * 43}
        response = self.client.post(
            "/api/v1/sessions", json={"session_id": "S-1"}, headers=bad
        )
        self.assertEqual(response.status_code, 401)

    def test_unpair_needs_token(self):
        self.pair()
        self.assertEqual(self.client.delete("/api/v1/pairing").status_code, 401)
        self.assertTrue(os.path.exists(self.pairing_path))

    def test_unpair_clears_file_and_calls_hook(self):
        self.pair()
        response = self.client.delete("/api/v1/pairing", headers=BEARER)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"paired": False})
        self.assertFalse(os.path.exists(self.pairing_path))
        self.assertIsNone(self.agent.pairing)
        self.assertEqual(self.changes, 2)

    def test_identify_unpaired_no_token_ok(self):
        response = self.client.post(
            "/api/v1/identify", json={"color": "green", "seconds": 5}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.identified, [("green", 5)])

    def test_identify_paired_without_token_401(self):
        self.pair()
        response = self.client.post(
            "/api/v1/identify", json={"color": "green", "seconds": 5}
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.identified, [])
        ok = self.client.post(
            "/api/v1/identify", json={"color": "green", "seconds": 5}, headers=BEARER
        )
        self.assertEqual(ok.status_code, 200)

    def test_identify_paired_malformed_body_without_token_401(self):
        self.pair()
        response = self.client.post("/api/v1/identify", json={"color": 5})
        self.assertEqual(response.status_code, 401)
        bad = self.client.post("/api/v1/identify", json={"color": 5}, headers=BEARER)
        self.assertEqual(bad.status_code, 400)

    def test_unpair_closes_the_open_session(self):
        self.pair()
        lost = []
        self.agent.on_core_lost = lambda: lost.append(1)
        self.client.delete("/api/v1/pairing", headers=BEARER)
        self.assertEqual(lost, [1])

    def test_identify_seconds_out_of_range_422(self):
        for seconds in (0, 31):
            response = self.client.post(
                "/api/v1/identify", json={"color": "red", "seconds": seconds}
            )
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json()["field"], "seconds")
        self.assertEqual(self.identified, [])

    def test_identify_bad_color_422(self):
        response = self.client.post(
            "/api/v1/identify", json={"color": "white", "seconds": 5}
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["field"], "color")


@unittest.skipIf(TestClient is None, "FastAPI or httpx is not installed")
class TestOverrideToken(TestPairingRoutes):
    """With NODE_TOKEN set, it works before and after pairing."""

    override = OVERRIDE

    def test_override_token_works_before_and_after_pairing(self):
        headers = {"Authorization": f"Bearer {OVERRIDE}"}
        body = {"session_id": "S-1"}
        self.assertEqual(
            self.client.post(
                "/api/v1/sessions", json=body, headers=headers
            ).status_code,
            201,
        )
        self.pair()
        self.assertEqual(
            self.client.get("/api/v1/sessions/S-1", headers=headers).status_code, 200
        )
        self.assertEqual(
            self.client.get("/api/v1/sessions/S-1", headers=BEARER).status_code, 200
        )


if __name__ == "__main__":
    unittest.main()
