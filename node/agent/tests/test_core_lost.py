"""Tests for NodeAgent.on_core_lost.

Module: test_core_lost
Purpose: When Core is lost the agent stops Capture and closes the open
    session, using the fake pi5la.
Owner: node
"""

import os
import unittest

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


if __name__ == "__main__":
    unittest.main()
