"""Tests for the LED patterns, the pattern chooser and the driver guards.

Module: test_led
Purpose: Check brightness curves, the choose() table, identify expiry, the
    controller loop with a fake driver, and the pin refusal. No GPIO: gpiod is
    never imported.
Owner: node
"""

import os
import sys
import threading
import time
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import led


class BrightnessTests(unittest.TestCase):
    def test_breathing_range(self):
        values = [led.brightness("breathing", i * 3 / 100) for i in range(100)]
        self.assertGreaterEqual(min(values), 0.12 - 1e-9)
        self.assertLessEqual(max(values), 1.0)

    def test_slow_blink_timing(self):
        self.assertEqual(led.brightness("slow_blink", 0.2), 1)
        self.assertEqual(led.brightness("slow_blink", 1.0), 0)
        self.assertEqual(led.brightness("slow_blink", 2.2), 1)

    def test_pulse_never_off(self):
        values = [led.brightness("pulse", i * 1.2 / 100) for i in range(100)]
        self.assertGreaterEqual(min(values), 0.35 - 1e-9)

    def test_identify_timings(self):
        self.assertEqual(led.brightness("identify", 0.1), 1)
        self.assertEqual(led.brightness("identify", 0.3), 0)
        self.assertEqual(led.brightness("identify_fast", 0.1), 1)
        self.assertEqual(led.brightness("identify_fast", 0.2), 0)

    def test_steady_and_off(self):
        self.assertEqual(led.brightness("steady", 7.0), 1)
        self.assertEqual(led.brightness("off", 7.0), 0)

    def test_palette_has_white(self):
        self.assertEqual(led.PALETTE_RGB["white"], (255, 255, 255))
        self.assertEqual(len(led.PALETTE_RGB), 9)


class ChooseTests(unittest.TestCase):
    def test_choose_identify_unpaired(self):
        got = led.choose("unpaired", "Online", None, ("cyan", 10.0), 5.0)
        self.assertEqual(got, ("cyan", "identify"))

    def test_choose_identify_paired(self):
        got = led.choose("paired", "Online", "green", ("cyan", 10.0), 5.0)
        self.assertEqual(got, ("green", "identify_fast"))

    def test_choose_identify_paired_without_colour_is_white(self):
        got = led.choose("paired", "Online", None, ("cyan", 10.0), 5.0)
        self.assertEqual(got, ("white", "identify_fast"))

    def test_choose_looking(self):
        self.assertEqual(
            led.choose("looking", "Online", None, None, 0.0), ("white", "breathing")
        )

    def test_choose_lost(self):
        self.assertEqual(
            led.choose("lost", "Running", "red", None, 0.0), ("white", "breathing")
        )

    def test_choose_unpaired(self):
        self.assertEqual(
            led.choose("unpaired", "Online", None, None, 0.0), ("white", "slow_blink")
        )

    def test_choose_running(self):
        self.assertEqual(
            led.choose("paired", "Running", "blue", None, 0.0), ("blue", "pulse")
        )

    def test_choose_ready(self):
        self.assertEqual(
            led.choose("paired", "Ready", "blue", None, 0.0), ("blue", "steady")
        )

    def test_choose_paired_without_colour_is_white(self):
        self.assertEqual(
            led.choose("paired", "Running", None, None, 0.0), ("white", "pulse")
        )

    def test_identify_expires(self):
        ident = ("cyan", 10.0)
        self.assertEqual(
            led.choose("unpaired", "Online", None, ident, 10.01),
            ("white", "slow_blink"),
        )
        self.assertEqual(
            led.choose("paired", "Ready", "green", ident, 10.01), ("green", "steady")
        )


class FakeDriver:
    def __init__(self):
        self.calls = []
        self.closed = False

    def set(self, rgb):
        self.calls.append(rgb)

    def close(self):
        self.closed = True


class ControllerTests(unittest.TestCase):
    def make(self, mode="paired", state="Ready"):
        self.now = [100.0]
        self.driver = FakeDriver()
        return led.LedController(
            self.driver, lambda: mode, lambda: state, clock=lambda: self.now[0]
        )

    def test_tick_steady_colour(self):
        ctl = self.make()
        ctl.set_color("red")
        ctl.tick()
        r, g, b = self.driver.calls[-1]
        self.assertAlmostEqual(r, 1.0)
        self.assertAlmostEqual(g, 42 / 255)
        self.assertAlmostEqual(b, 42 / 255)

    def test_identify_then_expiry(self):
        ctl = self.make(mode="unpaired", state="Online")
        ctl.identify("cyan", 5)
        ctl.tick()  # t=0, identify on
        self.assertGreater(max(self.driver.calls[-1]), 0)
        self.now[0] += 5.01
        ctl.tick()  # white slow_blink, phase decides; just check white shape
        r, g, b = self.driver.calls[-1]
        self.assertEqual(r, g)
        self.assertEqual(g, b)

    def test_stop_turns_off_and_closes(self):
        ctl = self.make()
        ctl.start()
        ctl.stop()
        self.assertEqual(self.driver.calls[-1], (0.0, 0.0, 0.0))
        self.assertTrue(self.driver.closed)


class FakeLines:
    def __init__(self, fail_after=None):
        self.writes = []
        self.released = 0
        self.fail_after = fail_after
        self.lock = threading.Lock()

    def set_values(self, values):
        with self.lock:
            if self.fail_after is not None and len(self.writes) >= self.fail_after:
                self.fail_after = None
                raise OSError("gpio failed")
            self.writes.append(dict(values))

    def release(self):
        self.released += 1


def fake_gpiod(lines):
    """Build fake gpiod and gpiod.line modules; record request_lines calls."""
    mod = types.ModuleType("gpiod")
    line = types.ModuleType("gpiod.line")
    line.Direction = types.SimpleNamespace(OUTPUT="out")
    line.Value = types.SimpleNamespace(ACTIVE="1", INACTIVE="0")
    mod.line = line
    mod.requests = []
    mod.LineSettings = lambda **kw: kw

    def request_lines(chip, consumer, config):
        mod.requests.append((chip, config))
        return lines

    mod.request_lines = request_lines
    return {"gpiod": mod, "gpiod.line": line}


def wait_for(cond, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.005)
    return False


class FakeGpiodTests(unittest.TestCase):
    def make(self, lines=None, pins=(13, 19, 26)):
        self.lines = lines or FakeLines()
        patcher = mock.patch.dict(sys.modules, fake_gpiod(self.lines))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.mod = sys.modules["gpiod"]
        drv = led.GpiodPwmDriver(pins)
        self.addCleanup(drv.close)
        return drv

    def test_request_has_only_given_pins(self):
        self.make()
        self.assertEqual(len(self.mod.requests), 1)
        self.assertEqual(set(self.mod.requests[0][1]), {13, 19, 26})

    def test_reserved_pins_never_reach_request_lines(self):
        lines = FakeLines()
        with mock.patch.dict(sys.modules, fake_gpiod(lines)):
            for pin in sorted(led.RESERVED_PINS):
                with self.assertRaises(ValueError):
                    led.GpiodPwmDriver((pin, 19, 26))
            self.assertEqual(sys.modules["gpiod"].requests, [])

    def test_off_and_full_writes(self):
        drv = self.make()
        drv.set((0, 0, 0))
        self.assertTrue(wait_for(lambda: len(self.lines.writes) >= 3))
        self.assertTrue(all(v == "0" for v in self.lines.writes[-1].values()))
        drv.set((1, 1, 1))
        self.assertTrue(
            wait_for(
                lambda: any(
                    w == {13: "1", 19: "1", 26: "1"} for w in self.lines.writes[-3:]
                )
            )
        )

    def test_close_stops_thread_drives_low_releases_once(self):
        drv = self.make()
        drv.set((1, 1, 1))
        self.assertTrue(wait_for(lambda: len(self.lines.writes) >= 2))
        drv.close()
        drv.close()
        self.assertFalse(drv._thread.is_alive())
        self.assertEqual(self.lines.released, 1)
        n = len(self.lines.writes)
        self.assertTrue(all(v == "0" for v in self.lines.writes[-1].values()))
        time.sleep(0.05)
        self.assertEqual(len(self.lines.writes), n)

    def test_oserror_stops_loop_and_drives_low(self):
        drv = self.make(FakeLines(fail_after=2))
        drv.set((1, 1, 1))
        drv._thread.join(timeout=2.0)
        self.assertFalse(drv._thread.is_alive())
        self.assertTrue(all(v == "0" for v in self.lines.writes[-1].values()))
        drv.close()
        self.assertEqual(self.lines.released, 1)

    def test_close_with_stuck_thread_writes_nothing(self):
        drv = self.make()
        real = drv._thread
        drv._thread = mock.Mock()
        drv._thread.is_alive.return_value = True
        n = len(self.lines.writes)
        drv.close()
        self.assertEqual(self.lines.released, 0)
        self.assertEqual(len(self.lines.writes), n)
        drv._thread = real


class DriverTests(unittest.TestCase):
    def test_driver_refuses_capture_pins(self):
        with mock.patch.dict(
            sys.modules, {"gpiod": None, "gpiod.line": None}
        ), self.assertRaises(ValueError) as ctx:
            led.GpiodPwmDriver((2, 19, 26))
        self.assertIn("GPIO 2", str(ctx.exception))

    def test_make_driver_empty_is_null(self):
        self.assertIsInstance(led.make_driver(""), led.NullDriver)

    def test_make_driver_without_gpiod_is_null(self):
        with mock.patch.dict(sys.modules, {"gpiod": None, "gpiod.line": None}):
            self.assertIsInstance(led.make_driver("13,19,26"), led.NullDriver)

    def test_make_driver_bad_pins_is_null(self):
        with mock.patch.dict(sys.modules, {"gpiod": None, "gpiod.line": None}):
            self.assertIsInstance(led.make_driver("13,19,2"), led.NullDriver)


if __name__ == "__main__":
    unittest.main()
