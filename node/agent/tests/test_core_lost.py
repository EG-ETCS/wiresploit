"""Tests for NodeAgent.on_core_lost.

Module: test_core_lost
Purpose: When Core is lost the agent stops Capture and closes the open
    session, using the fake pi5la.
Owner: node
"""

import os
import unittest

from agent_errors import AgentError
from test_agent_state import CAPTURE_CONFIG, AgentTestCase, read_json


class TestCoreLost(AgentTestCase):
    def test_on_core_lost_stops_capture_and_closes_session(self):
        self.open_session("S-9")
        self.agent.capture_start("S-9", CAPTURE_CONFIG)
        self.assertEqual(self.agent.state, "Running")
        folder = self.agent.session.folder
        self.agent.on_core_lost()
        self.assertFalse(self.runner.is_running())
        self.assertIsNone(self.agent.session)
        self.assertEqual(self.agent.state, "Online")
        record = read_json(os.path.join(folder, "session.json"))
        self.assertIn("closed", record)

    def test_on_core_lost_with_no_session_does_nothing(self):
        self.agent.on_core_lost()
        self.assertEqual(self.agent.state, "Online")

    def test_on_core_lost_close_fails_still_stops_capture(self):
        self.open_session("S-9")
        self.agent.capture_start("S-9", CAPTURE_CONFIG)

        def broken(session_id):
            raise AgentError(500, "boom", "close failed")

        self.agent.close_session = broken
        self.assertFalse(self.agent.on_core_lost())
        self.assertFalse(self.runner.is_running())
        self.assertIsNotNone(self.agent.session)
        del self.agent.close_session
        self.assertTrue(self.agent.on_core_lost())
        self.assertIsNone(self.agent.session)


if __name__ == "__main__":
    unittest.main()
