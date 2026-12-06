"""Tests for the monitor test page's HTTP routes in app.py.

Each test builds a captures folder in a temporary directory with fake
monitor sessions (burst sidecars, previews and .sr files) and drives the
Flask app through its test client. Nothing here starts pi5la.
"""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

try:
    import flask
except ImportError:  # the routes need Flask; args.py does not
    flask = None

SESSION = "mon-20261128-101500"
PREVIEW = {
    "protocol": "uart",
    "events": 1,
    "bytes_hex": "48 69 0A",
    "ascii": "Hi.",
    "truncated": False,
}


def _write_json(path, data):
    with open(path, "w") as f:
        json.dump(data, f)


@unittest.skipIf(flask is None, "Flask is not installed")
class TestSessionRoutes(unittest.TestCase):
    """The session list, one session and the burst preview."""

    def setUp(self):
        import app

        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        session = os.path.join(root, SESSION)
        os.mkdir(session)
        _write_json(
            os.path.join(session, "index.json"),
            {"samplerate_hz": 2000000, "channels": 8, "base_gpio": 2},
        )
        # Burst 1 was sent: its .sr is gone, the sidecar and preview stay.
        _write_json(
            os.path.join(session, "burst-0001.sr.meta.json"),
            {
                "start_time": 1795860900.5,
                "duration_s": 0.0042,
                "gap_before_s": 0.0,
                "protocol": "uart",
                "shipped": True,
                "shipped_docs": 1,
                "clock_synchronised": True,
                "clock_max_error_us": 40,
            },
        )
        _write_json(os.path.join(session, "burst-0001.sr.preview.json"), PREVIEW)
        # Burst 2 is still on disk, waiting, with no preview yet.
        _write_json(
            os.path.join(session, "burst-0002.sr.meta.json"),
            {
                "start_time": 1795860902.0,
                "duration_s": 0.0011,
                "gap_before_s": 1.4958,
                "protocol": "uart",
            },
        )
        with open(os.path.join(session, "burst-0002.sr"), "wb") as f:
            f.write(b"x" * 10)
        # Neither a single-file capture nor a stray folder is a session.
        open(os.path.join(root, "cap-20261128-090000.sr"), "wb").close()
        os.mkdir(os.path.join(root, "notes"))

        self.runner = app.Runner("/bin/false", "sigrok-cli", root)
        self.client = app.create_app(self.runner, None).test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_list_has_monitor_sessions_only(self):
        captures = self.client.get("/api/captures").get_json()["captures"]
        self.assertEqual([c["name"] for c in captures], [SESSION])
        self.assertEqual(captures[0]["burst_count"], 2)
        self.assertNotIn("bursts", captures[0])

    def test_one_session(self):
        response = self.client.get("/api/sessions/" + SESSION)
        self.assertEqual(response.status_code, 200)
        session = response.get_json()["session"]
        self.assertEqual(session["samplerate_hz"], 2000000)
        self.assertFalse(session["running"])
        first, second = session["bursts"]
        self.assertEqual(first["name"], SESSION + "/burst-0001.sr")
        self.assertTrue(first["shipped"])
        self.assertFalse(first["on_disk"])
        self.assertTrue(first["has_preview"])
        self.assertEqual(first["clock_max_error_us"], 40)
        self.assertTrue(second["on_disk"])
        self.assertFalse(second["has_preview"])
        self.assertEqual(session["size"], 10)

    def test_unknown_and_bad_sessions(self):
        self.assertEqual(
            self.client.get("/api/sessions/mon-20000101-000000").status_code, 404
        )
        for bad in ("notes", "..", "mon-1"):
            self.assertEqual(
                self.client.get("/api/sessions/" + bad).status_code, 400, bad
            )

    def test_preview(self):
        url = f"/api/sessions/{SESSION}/bursts/burst-0001.sr/preview"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["preview"], PREVIEW)

    def test_missing_preview(self):
        url = f"/api/sessions/{SESSION}/bursts/burst-0002.sr/preview"
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_preview_rejects_bad_names(self):
        for session, burst in (
            (SESSION, "index.json"),
            (SESSION, "burst-1.sr.meta"),
            ("notes", "burst-0001.sr"),
            (SESSION, ".."),
        ):
            url = f"/api/sessions/{session}/bursts/{burst}/preview"
            self.assertIn(self.client.get(url).status_code, (400, 404), url)

    def test_live_decode_is_gone(self):
        self.assertEqual(self.client.post("/api/live", json={}).status_code, 404)

    def test_decodes_both_buses_from_one_file(self):
        form = {"name": SESSION + "/burst-0002.sr", "protocol": "uart-spi",
                "rx": "0", "clk": "1", "mosi": "2", "cs": "3", "miso": "4"}
        with mock.patch("app.subprocess.run") as run:
            run.side_effect = [
                mock.Mock(returncode=0, stdout=b"Hello\n"),
                mock.Mock(returncode=0, stdout=b"wiresploit161\n", stderr=b""),
                mock.Mock(returncode=0, stdout=b"\x00\xff", stderr=b""),
            ]
            response = self.client.post("/api/decode", json=form)
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["exit_code"], 0)
        self.assertIn("UART\nHello", data["text"])
        self.assertIn("SPI MOSI\nwiresploit161\n", data["text"])
        self.assertIn("SPI MISO\n..\n", data["text"])
        self.assertNotIn("\nHex\n", data["text"])
        self.assertEqual(data["argv"][0][2], data["argv"][1][2])
        self.assertIn("uart:rx=GPIO2:baudrate=115200", data["argv"][0])
        self.assertIn("spi:clk=GPIO3:mosi=GPIO4:miso=GPIO6:cs=GPIO5", data["argv"][1])
        self.assertEqual(data["argv"][1][-2:], ["-B", "spi=mosi"])
        self.assertEqual(data["argv"][2][-2:], ["-B", "spi=miso"])
        form["mosi"] = "0"
        self.assertEqual(self.client.post("/api/decode", json=form).status_code, 400)

    def test_capture_rejects_bad_input_as_monitor(self):
        # A bad rate fails validation before anything runs; the session folder
        # is never created, because the name is only used once argv is built.
        response = self.client.post("/api/capture", json={"rate": "fast"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            sorted(os.listdir(self.tmp.name)),
            sorted([SESSION, "cap-20261128-090000.sr", "notes"]),
        )

    def test_capture_always_enables_dual_bus_forwarding(self):
        form = {"rate": "4M", "ship": False, "ship_protocol": "uart"}
        with mock.patch("app.Runner.start") as start:
            response = self.client.post("/api/capture", json=form)
        self.assertEqual(response.status_code, 200)
        start.assert_called_once()
        argv = response.get_json()["job"]["argv"]
        for flag, value in (
            ("--protocol", "uart-spi"),
            ("--decode-channel", "0"),
            ("--spi-clk", "1"),
            ("--spi-mosi", "2"),
            ("--spi-cs", "3"),
        ):
            self.assertEqual(argv[argv.index(flag) + 1], value)
        self.assertIn("--monitor", argv)
        self.assertNotIn("--fluent-bit-url=", argv)

    def test_capture_checks_conflicts_and_accepts_custom_bus_channels(self):
        form = {"rate": "4M", "decode_channel": 4, "spi_clk": 4}
        response = self.client.post("/api/capture", json=form)
        self.assertEqual(response.status_code, 400)
        self.assertIn("separate from the UART receive channel", response.get_json()["error"])

        form.update(spi_clk=5, spi_mosi=6, spi_cs="")
        with mock.patch("app.Runner.start"):
            response = self.client.post("/api/capture", json=form)
        self.assertEqual(response.status_code, 200)
        argv = response.get_json()["job"]["argv"]
        self.assertEqual(argv[argv.index("--spi-clk") + 1], "5")
        self.assertEqual(argv[argv.index("--spi-mosi") + 1], "6")
        self.assertNotIn("--spi-cs", argv)

    def test_forwarding_capture_requires_dut_id_and_uses_the_configured_default(self):
        import app

        config = {"FLUENT_BIT_URL": "http://core.example:9880/wiresploit.events"}
        with mock.patch("app.Runner.start") as start:
            client = app.create_app(self.runner, config).test_client()
            response = client.post("/api/capture", json={"rate": "4M"})
            self.assertEqual(response.status_code, 400)
            self.assertIn("DUT ID is required", response.get_json()["error"])
            start.assert_not_called()

            client = app.create_app(self.runner, dict(config, DUT_ID="usb-test")).test_client()
            for form, expected in (({}, "usb-test"), ({"dut_id": "usb-other"}, "usb-other")):
                response = client.post("/api/capture", json={"rate": "4M", **form})
                self.assertEqual(response.status_code, 200)
                argv = response.get_json()["job"]["argv"]
                self.assertEqual(argv[argv.index("--dut-id") + 1], expected)

    def test_status_names_the_node(self):
        node = self.client.get("/api/status").get_json()["node"]
        self.assertEqual(node, {"node_name": "wiresploit-node", "dut_id": ""})


if __name__ == "__main__":
    unittest.main()
