"""Tests for where CaptureRunner tells pi5la to send events.

Module: test_capture_runner_env
Purpose: Check that pi5la starts with FLUENT_BIT_URL set to the paired Core's
    events address when one is given, and with this process's environment
    otherwise (D-39).
Owner: node
"""

import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from capture_runner import CaptureRunner

# A stand-in for pi5la: write the FLUENT_BIT_URL it sees, then stay up so the
# runner's start check passes.
PROBE = (
    "import os, sys, time\n"
    "open(sys.argv[1], 'w').write(os.environ.get('FLUENT_BIT_URL', '<unset>'))\n"
    "time.sleep(30)\n"
)


class TestEventsEnvironment(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="runner-env-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.seen = os.path.join(self.tmp, "seen.txt")
        self.runner = CaptureRunner("unused", build_command=None, start_check_s=0.3)
        self.addCleanup(self.runner.stop)

    def start_probe(self):
        self.runner.start([sys.executable, "-c", PROBE, self.seen], self.tmp)
        deadline = time.monotonic() + 5
        while not os.path.exists(self.seen) and time.monotonic() < deadline:
            time.sleep(0.05)
        with open(self.seen, encoding="utf-8") as handle:
            return handle.read()

    def test_pi5la_gets_the_paired_cores_events_url(self):
        self.runner.events_url = lambda: "http://core.example:9880/"
        self.assertEqual(self.start_probe(), "http://core.example:9880/")
        with open(os.path.join(self.tmp, "pi5la.log"), encoding="utf-8") as log:
            self.assertIn("events go to http://core.example:9880/", log.read())

    def test_no_events_url_keeps_this_environment(self):
        self.runner.events_url = lambda: None
        expected = os.environ.get("FLUENT_BIT_URL", "<unset>")
        self.assertEqual(self.start_probe(), expected)

    def test_no_source_keeps_this_environment(self):
        expected = os.environ.get("FLUENT_BIT_URL", "<unset>")
        self.assertEqual(self.start_probe(), expected)


if __name__ == "__main__":
    unittest.main()
