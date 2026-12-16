"""Tests for the LED patterns, the pattern chooser and the driver guards.

Module: test_led
Purpose: Check brightness curves, the choose() table, identify expiry, the
    controller loop with a fake driver, and the pin refusal. No GPIO: gpiod is
    never imported.
Owner: node
"""

import os
import sys
import unittest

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


class DriverTests(unittest.TestCase):
    def test_driver_refuses_capture_pins(self):
        with self.assertRaises(ValueError) as ctx:
            led.GpiodPwmDriver((2, 19, 26))
        self.assertIn("GPIO 2", str(ctx.exception))

    def test_make_driver_empty_is_null(self):
        self.assertIsInstance(led.make_driver(""), led.NullDriver)

    def test_make_driver_without_gpiod_is_null(self):
        self.assertIsInstance(led.make_driver("13,19,26"), led.NullDriver)

    def test_make_driver_bad_pins_is_null(self):
        self.assertIsInstance(led.make_driver("13,19,2"), led.NullDriver)


if __name__ == "__main__":
    unittest.main()
