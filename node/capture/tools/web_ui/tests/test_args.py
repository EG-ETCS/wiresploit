"""Unit tests for capture/tools/web_ui/args.py. Run: python3 -m pytest node/capture/tools/web_ui/tests"""

import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import args


class TestParsing(unittest.TestCase):
    def test_si(self):
        self.assertEqual(args.parse_si("10M"), 10e6)
        self.assertEqual(args.parse_si("115.2k"), 115200)
        self.assertEqual(args.parse_si(" 4000 "), 4000)
        self.assertEqual(args.parse_si("4G"), 4e9)
        for bad in ("", "10T", "-5", "5kk", "M", None, "1e6"):
            with self.assertRaises(args.InvalidInput):
                args.parse_si(bad)

    def test_duration(self):
        self.assertEqual(args.parse_duration("10s"), 10)
        self.assertEqual(args.parse_duration("10"), 10)
        self.assertAlmostEqual(args.parse_duration("500ms"), 0.5)
        self.assertEqual(args.parse_duration("1.5m"), 90)
        for bad in ("0s", "", "5h", "-1s", "s", "1 s"):
            with self.assertRaises(args.InvalidInput):
                args.parse_duration(bad)

    def test_capture_names(self):
        stamp = datetime.datetime(2026, 9, 19, 14, 5, 6)
        self.assertEqual(args.new_capture_name(stamp), "cap-20260919-140506.sr")
        self.assertEqual(args.safe_capture_name("cap-1.sr"), "cap-1.sr")
        for bad in ("../etc/passwd.sr", "a/b.sr", "cap.txt", ".sr", "", "cap.sr\n", None):
            with self.assertRaises(args.InvalidInput):
                args.safe_capture_name(bad)


class TestCaptureCommand(unittest.TestCase):
    def base_form(self, **kw):
        form = {"rate": "2M", "channels": "8"}
        form.update(kw)
        return form

    def test_minimal_runs_until_stopped(self):
        """No duration: the capture runs until Stop."""
        argv, warnings = args.capture_command(self.base_form(), pi5la="/bin/pi5la",
                                              out_path="/c/x.sr")
        self.assertEqual(argv, ["/bin/pi5la", "--rate", "2M", "--channels", "8",
                                "--base-gpio", "2", "--out", "/c/x.sr",
                                "--max-size", "4G"])
        self.assertNotIn("--duration", argv)
        self.assertEqual(warnings, [])

    def test_all_options(self):
        argv, _ = args.capture_command(self.base_form(
            duration="60s", silence_timeout="1s", trigger="falling", trigger_channel="3",
            dma_buf="131072", base_gpio="4", channels="4", max_size="500M"))
        self.assertEqual(argv[argv.index("--duration") + 1], "60s")
        self.assertEqual(argv[argv.index("--silence-timeout") + 1], "1s")
        self.assertEqual(argv[argv.index("--trigger") + 1], "falling:3")
        self.assertEqual(argv[argv.index("--dma-buf") + 1], "131072")
        self.assertEqual(argv[argv.index("--base-gpio") + 1], "4")
        self.assertEqual(argv[argv.index("--max-size") + 1], "500M")
        self.assertNotIn("--idle-stop", argv)

    def test_monitor_mode(self):
        argv, _ = args.capture_command(self.base_form(monitor=True),
                                       out_path="/c/mon-20260921-101500")
        self.assertIn("--monitor", argv)
        self.assertNotIn("--out", argv)
        self.assertEqual(argv[argv.index("--monitor") + 1], "/c/mon-20260921-101500")
        # Burst edges get their documented defaults.
        self.assertEqual(argv[argv.index("--gap") + 1], "100ms")
        self.assertEqual(argv[argv.index("--pre") + 1], "10ms")
        self.assertEqual(argv[argv.index("--post") + 1], "50ms")

        argv, _ = args.capture_command(self.base_form(monitor="true", gap="1s", pre="5ms",
                                                      post="200ms"))
        self.assertEqual(argv[argv.index("--gap") + 1], "1s")
        self.assertEqual(argv[argv.index("--post") + 1], "200ms")

    def test_rejects_bad_input(self):
        cases = [
            {"channels": "3"},                       # not 1/2/4/8
            {"channels": "0"},
            {"rate": "400M"},                        # above the PIO clock
            {"rate": "1"},                           # below the slowest divider
            {"rate": "2M; rm -rf /"},                # shell metacharacters
            {"duration": "0s"},
            {"duration": "later"},
            {"silence_timeout": "0s"},
            {"monitor": True, "gap": "soon"},
            {"max_size": "big"},
            {"base_gpio": "27"},                     # 27 + 8 channels is past GPIO 27
            {"base_gpio": "-1"},
            {"trigger": "sideways"},
            {"trigger": "rising", "trigger_channel": "9"},
            {"channels": "4", "trigger": "rising", "trigger_channel": "5"},
            {"dma_buf": "3"},                        # not a multiple of 4
            {"dma_buf": "134217728"},                # past the CMA pool
        ]
        for extra in cases:
            with self.assertRaises(args.InvalidInput, msg=extra):
                args.capture_command(self.base_form(**extra))

    def test_throughput_warning(self):
        self.assertIsNone(args.throughput_warning(50e6, 8))
        self.assertIsNotNone(args.throughput_warning(66.6e6, 8))
        _, warnings = args.capture_command(self.base_form(rate="100M", duration="1s"))
        self.assertTrue(any("50 MB/s" in w for w in warnings))

    def test_disk_warning(self):
        """Continuous recording is bounded by SD card speed, monitor mode is not."""
        _, warnings = args.capture_command(self.base_form(rate="50M"))
        self.assertTrue(any("SD card" in w for w in warnings))
        _, warnings = args.capture_command(self.base_form(rate="50M", monitor=True))
        self.assertFalse(any("SD card" in w for w in warnings))
        _, warnings = args.capture_command(self.base_form(rate="2M"))
        self.assertFalse(any("SD card" in w for w in warnings))


class TestDutId(unittest.TestCase):
    def form(self, **kw):
        form = {"rate": "2M", "channels": "8"}
        form.update(kw)
        return form

    def test_passed_when_given(self):
        for monitor in (True, False):
            argv, _ = args.capture_command(self.form(dut_id=" bench-dut_01:A.b ",
                                                     monitor=monitor))
            i = argv.index("--dut-id")
            self.assertEqual(argv[i + 1], "bench-dut_01:A.b")

    def test_not_passed_when_empty(self):
        for value in ("", "   ", None):
            argv, _ = args.capture_command(self.form(dut_id=value, monitor=True))
            self.assertNotIn("--dut-id", argv)
        argv, _ = args.capture_command(self.form())
        self.assertNotIn("--dut-id", argv)

    def test_invalid_rejected(self):
        for bad in ("has space", "a" * 65, "slash/no", 'quote"', "semi;colon"):
            with self.assertRaises(args.InvalidInput):
                args.capture_command(self.form(dut_id=bad))


class TestMonitorStopConditions(unittest.TestCase):
    """
    Monitor mode is meant to sit and watch. A silence timeout or a duration
    quietly ends the whole session, so the page says so before starting rather
    than leaving someone wondering why the recording stopped.
    """

    def test_silence_timeout_is_called_out(self):
        _, warnings = args.capture_command(
            {"rate": "2M", "monitor": "true", "silence_timeout": "1s"},
            "/bin/pi5la", "/c/mon-1")
        self.assertTrue(any("stop by itself after 1s of silence" in w for w in warnings))

    def test_duration_is_called_out(self):
        _, warnings = args.capture_command(
            {"rate": "2M", "monitor": "true", "duration": "30s"}, "/bin/pi5la", "/c/mon-1")
        self.assertTrue(any("stop by itself after 30s" in w for w in warnings))

    def test_plain_monitor_says_nothing(self):
        _, warnings = args.capture_command({"rate": "2M", "monitor": "true"},
                                           "/bin/pi5la", "/c/mon-1")
        self.assertEqual(warnings, [])

    def test_continuous_mode_is_not_warned_about(self):
        """A one-shot recording is exactly what a silence timeout is for."""
        _, warnings = args.capture_command(
            {"rate": "2M", "silence_timeout": "1s"}, "/bin/pi5la", "/c/x.sr")
        self.assertEqual(warnings, [])


class TestShipping(unittest.TestCase):
    """Live Fluent Bit forwarding options mirror src/main.c."""

    def form(self, **kw):
        f = {"rate": "2M", "channels": "8", "monitor": "true", "ship": "true"}
        f.update(kw)
        return f

    def ship_args(self, **kw):
        argv, warnings = args.capture_command(self.form(**kw), "/bin/pi5la", "/c/mon-1")
        return argv[argv.index("--protocol"):], warnings

    def test_off_by_default(self):
        """No switch in monitor mode: forwarding is turned off explicitly."""
        argv, _ = args.capture_command({"rate": "2M", "monitor": "true"},
                                       "/bin/pi5la", "/c/mon-1")
        self.assertEqual(argv.count("--fluent-bit-url="), 1)
        self.assertNotIn("--fluent-bit-url", argv)
        self.assertNotIn("--protocol", argv)

    def test_switch_off_in_monitor_mode_disables_forwarding(self):
        """pi5la forwards whenever node.conf has a URL, so off must say so."""
        argv, _ = args.capture_command(self.form(ship="false"), "/bin/pi5la",
                                       "/c/mon-1")
        flags = [a for a in argv if a.startswith("--fluent-bit-url")]
        self.assertEqual(flags, ["--fluent-bit-url="])
        self.assertNotIn("--protocol", argv)

    def test_switch_on_passes_no_url(self):
        """pi5la reads the URL from the environment or node.conf itself."""
        argv, _ = args.capture_command(self.form(), "/bin/pi5la", "/c/mon-1")
        self.assertFalse([a for a in argv if a.startswith("--fluent-bit-url")])
        self.assertIn("--protocol", argv)

    def test_continuous_mode_never_gets_the_flag(self):
        """pi5la refuses --fluent-bit-url without --monitor, even empty."""
        for ship in ("false", "", None):
            form = {"rate": "2M", "channels": "8", "monitor": "false"}
            if ship is not None:
                form["ship"] = ship
            argv, _ = args.capture_command(form, "/bin/pi5la", "/c/x.sr")
            self.assertFalse([a for a in argv if a.startswith("--fluent-bit-url")],
                             msg=repr(ship))

    def test_uart_forwards_the_decode_settings(self):
        argv, warnings = self.ship_args(ship_protocol="uart", decode_channel="3",
                                        baud="9600", uart_type="RS-232")
        self.assertEqual(argv, ["--protocol", "uart", "--decode-channel", "3",
                                "--baud", "9600", "--uart-type", "RS-232"])
        self.assertEqual(warnings, [])

    def test_raw_sends_no_decode_settings(self):
        """Nothing is decoded, so a channel and a baud rate would be meaningless."""
        argv, warnings = self.ship_args(ship_protocol="raw")
        self.assertEqual(argv, ["--protocol", "raw"])
        self.assertTrue(any("keeps the .sr files" in w for w in warnings))

    def test_spi_settings_are_recorded_with_forwarding_off(self):
        argv, _ = self.ship_args(ship="false", ship_protocol="spi", spi_clk="0",
                                 spi_miso="2", spi_cs="3", spi_mode="3",
                                 spi_bitorder="lsb-first", spi_cs_polarity="active-high")
        self.assertEqual(argv, ["--protocol", "spi", "--spi-clk", "0", "--spi-miso", "2",
                                "--spi-cs", "3", "--spi-mode", "3", "--spi-bitorder",
                                "lsb-first", "--spi-cs-polarity", "active-high"])
        capture, _ = args.capture_command(self.form(ship="false", ship_protocol="spi",
                                                      spi_clk="0", spi_miso="2"),
                                            "/bin/pi5la", "/c/mon-1")
        self.assertIn("--fluent-bit-url=", capture)

    def test_spi_rejects_duplicates_and_requires_a_data_channel(self):
        for wires in ({"spi_mosi": "0"}, {"spi_cs": "3"}, {"spi_miso": "8"}):
            with self.subTest(wires=wires), self.assertRaises(args.InvalidInput):
                self.ship_args(ship_protocol="spi", spi_clk="0", **wires)

    def test_uart_spi_requires_separate_channels(self):
        common = dict(ship_protocol="uart-spi", spi_clk="1", spi_mosi="2", spi_cs="3")
        argv, _ = self.ship_args(**common)
        self.assertEqual(argv[:6], ["--protocol", "uart-spi", "--decode-channel", "0",
                                    "--baud", "115200"])
        self.assertIn("--spi-clk", argv)
        with self.assertRaisesRegex(args.InvalidInput, "separate"):
            self.ship_args(decode_channel="2", **common)

    def test_raw_says_baud_is_ignored(self):
        _, warnings = self.ship_args(ship_protocol="raw", baud="115200")
        self.assertTrue(any("baud rate is ignored" in w for w in warnings))

    def test_needs_monitor_mode(self):
        """Forwarding sends one burst at a time, so there have to be bursts."""
        with self.assertRaises(args.InvalidInput) as cm:
            args.capture_command(self.form(monitor="false"), "/bin/pi5la", "/c/x.sr")
        self.assertIn("monitor", str(cm.exception))

    def test_rejects_bad_input(self):
        for kw in ({"ship_protocol": "i2c"},          # sigrok knows it, sr2es does not
                   {"ship_protocol": "../../etc"},
                   {"uart_type": "bad;type"},
                   {"baud": "0"},
                   {"decode_channel": "9"}):
            with self.assertRaises(args.InvalidInput, msg=repr(kw)):
                args.capture_command(self.form(**kw), "/bin/pi5la", "/c/mon-1")

    def test_decode_channel_must_be_captured(self):
        with self.assertRaises(args.InvalidInput) as cm:
            args.capture_command(self.form(channels="2", decode_channel="4"),
                                 "/bin/pi5la", "/c/mon-1")
        self.assertIn("decode channel", str(cm.exception))

    def test_url_is_read_from_configuration_not_form_values(self):
        argv, _ = args.capture_command(
            self.form(fluent_bit_url="http://untrusted-form-host:8888"),
            "/bin/pi5la", "/c/mon-1")
        joined = " ".join(argv)
        self.assertNotIn("untrusted-form-host", joined)
        self.assertFalse([a for a in argv if a.startswith("--fluent-bit-url")])

    def test_form_url_is_ignored_with_the_switch_off(self):
        argv, _ = args.capture_command(
            self.form(ship="false", fluent_bit_url="http://untrusted-form-host:8888"),
            "/bin/pi5la", "/c/mon-1")
        self.assertNotIn("untrusted-form-host", " ".join(argv))
        flags = [a for a in argv if a.startswith("--fluent-bit-url")]
        self.assertEqual(flags, ["--fluent-bit-url="])


class TestForwardingEnv(unittest.TestCase):
    """What the page is told about FLUENT_BIT_URL, without the URL itself."""

    def test_any_path_is_usable(self):
        """Routing is Fluent Bit's job, so the path is not checked."""
        for path in ("", "/", "/wiresploit.events", "/wiresploit.events/", "/a/b"):
            self.assertTrue(args.url_is_usable("http://127.0.0.1:9" + path), path)

    def test_flags(self):
        cases = [
            ("", False, False),
            (None, False, False),
            ("  ", False, False),
            ("http://127.0.0.1:9", True, True),
            ("http://127.0.0.1:9/", True, True),
            ("https://core.test:9880/wiresploit.events/", True, True),
            ("http://127.0.0.1:9/wiresploit.events", True, True),
            ("http://127.0.0.1:9/wiresploit.events?a=1", True, False),
            ("http://127.0.0.1:9/wiresploit.events#a", True, False),
            ("ftp://127.0.0.1:9/wiresploit.events", True, False),
            ("http:///wiresploit.events", True, False),
            ("http://127.0.0.1:9/wiresploit .events", True, False),
            ("http://user:pw@127.0.0.1:9/", True, False),
            ("http://127.0.0.1:bad/", True, False),
        ]
        for url, configured, usable in cases:
            self.assertEqual(args.forwarding_env(url),
                             {"forwarding_configured": configured,
                              "forwarding_url_usable": usable}, msg=repr(url))


try:
    import flask
except ImportError:
    flask = None


class _Config:
    """Stands in for node_config.NodeConfig: only get() is used."""

    def __init__(self, url):
        self.url = url

    def get(self, key):
        return self.url if key == "FLUENT_BIT_URL" else ""


@unittest.skipIf(flask is None, "Flask is not installed")
class TestStatusEnv(unittest.TestCase):
    """/api/status reports the forwarding flags and never the URL."""

    def status(self, config):
        import app

        runner = app.Runner("/bin/false", "sigrok-cli", "/nonexistent")
        client = app.create_app(runner, config).test_client()
        response = client.get("/api/status")
        self.assertEqual(response.status_code, 200)
        return response

    def test_flags_and_no_url(self):
        url = "http://127.0.0.1:9/wiresploit.events"
        response = self.status(_Config(url))
        self.assertEqual(response.get_json()["env"],
                         {"forwarding_configured": True,
                          "forwarding_url_usable": True})
        self.assertNotIn(b"127.0.0.1", response.data)

    def test_without_config(self):
        self.assertEqual(self.status(None).get_json()["env"],
                         {"forwarding_configured": False,
                          "forwarding_url_usable": False})


class TestCaptureRefs(unittest.TestCase):
    def test_monitor_dir_name(self):
        stamp = datetime.datetime(2026, 9, 21, 10, 15, 0)
        self.assertEqual(args.new_monitor_dir(stamp), "mon-20260921-101500")

    def test_refs(self):
        self.assertEqual(args.safe_capture_ref("cap-1.sr"), "cap-1.sr")
        self.assertEqual(args.safe_capture_ref("mon-20260921-101500/burst-0001.sr"),
                         "mon-20260921-101500/burst-0001.sr")
        for bad in ("../x.sr", "mon-20260921-101500/../../etc/x.sr", "other/burst-1.sr",
                    "mon-bad/burst-1.sr", "a/b/c.sr", "mon-20260921-101500/x.txt", None):
            with self.assertRaises(args.InvalidInput, msg=bad):
                args.safe_capture_ref(bad)


class TestDecoders(unittest.TestCase):
    def test_uart_saved_file(self):
        argv = args.decode_command("/c/cap.sr", {"protocol": "uart", "rx": "0",
                                                 "baudrate": "115200"})
        self.assertEqual(argv, ["sigrok-cli", "-i", "/c/cap.sr", "-P",
                                "uart:rx=GPIO2:baudrate=115200", "-B", "uart=rx"])

    def test_i2c_and_spi(self):
        i2c = args.decode_command("/c/a.sr", {"protocol": "i2c", "scl": "0", "sda": "1"})
        self.assertIn("i2c:scl=GPIO2:sda=GPIO3", i2c)
        spi = args.decode_command("/c/a.sr", {"protocol": "spi", "clk": "0", "mosi": "1",
                                              "cs": "3"})
        self.assertIn("spi:clk=GPIO2:mosi=GPIO3:cs=GPIO5", spi)

    def test_rejects_bad_decoders(self):
        cases = [
            {"protocol": "morse", "rx": "0"},
            {"protocol": "uart"},                                  # no rx
            {"protocol": "uart", "rx": "8"},                       # out of range
            {"protocol": "uart", "rx": "0", "baudrate": "0"},
            {"protocol": "i2c", "scl": "0", "sda": "0"},           # same channel
            {"protocol": "i2c", "scl": "0"},                       # no sda
            {"protocol": "spi", "clk": "0"},                       # no data channel
            {"protocol": "spi", "clk": "0", "mosi": "0"},          # duplicate channel
        ]
        for form in cases:
            with self.assertRaises(args.InvalidInput, msg=form):
                args.decode_command("/c/a.sr", form)


if __name__ == "__main__":
    unittest.main()
