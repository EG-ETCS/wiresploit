"""RGB status LED: patterns, pattern chooser, software-PWM driver.

Module: led
Purpose: Show the Node's pairing and capture state on an RGB LED (three
    single-colour LEDs on GPIO 13, 19 and 26 for now).
Owner: node

``brightness`` and ``choose`` are pure, so they are tested without hardware.
``GpiodPwmDriver`` imports ``gpiod`` only when it is built, and ``make_driver``
falls back to ``NullDriver`` when ``LED_PINS`` is empty, the pins are refused,
or ``gpiod`` is missing. The controller is not wired into the agent here.
"""

import logging
import math
import threading
import time
from collections.abc import Callable

LOG = logging.getLogger("node_agent.led")

PALETTE_RGB = {
    "red": (255, 42, 42),
    "green": (34, 224, 90),
    "blue": (47, 107, 255),
    "yellow": (255, 210, 31),
    "cyan": (31, 224, 224),
    "magenta": (255, 47, 208),
    "orange": (255, 122, 26),
    "purple": (155, 77, 255),
    "white": (255, 255, 255),
}

# GPIO the Node needs for Capture and the buses; the LED must never use them.
RESERVED_PINS = frozenset({2, 3, 4, 5, 6, 7, 8, 9, 14, 15, 20})


def _wave(t, period):
    """Return a raised cosine from 0 to 1 over ``period`` seconds."""
    return 0.5 - 0.5 * math.cos(2 * math.pi * t / period)


def _blink(t, on_s, off_s):
    """Return 1 during the first ``on_s`` of each cycle, else 0."""
    return 1.0 if (t % (on_s + off_s)) < on_s else 0.0


def brightness(pattern: str, t: float) -> float:
    """Return the brightness, 0.0 to 1.0, of ``pattern`` at ``t`` seconds."""
    if pattern == "breathing":
        return 0.12 + 0.88 * _wave(t, 3.0)
    if pattern == "slow_blink":
        return _blink(t, 0.5, 1.5)
    if pattern == "identify":
        return _blink(t, 0.25, 0.25)
    if pattern == "identify_fast":
        return _blink(t, 0.15, 0.15)
    if pattern == "steady":
        return 1.0
    if pattern == "pulse":
        return 0.35 + 0.65 * _wave(t, 1.2)
    return 0.0


def choose(
    mode: str,
    agent_state: str,
    led_color: str | None,
    identify: tuple[str, float] | None,
    now: float,
) -> tuple[str, str]:
    """Return ``(color_name, pattern)`` for the Node's current situation.

    A paired Node without a ``led_color`` (legacy NODE_TOKEN mode) shows white.
    """
    paired = mode == "paired"
    own = led_color or "white"
    if identify is not None and now < identify[1]:
        if paired:
            return own, "identify_fast"
        return identify[0], "identify"
    if mode in ("looking", "lost"):
        return "white", "breathing"
    if mode == "unpaired":
        return "white", "slow_blink"
    if agent_state == "Running":
        return own, "pulse"
    return own, "steady"


class NullDriver:
    """A driver that does nothing: no LED fitted, or no GPIO library."""

    def set(self, rgb):
        """Ignore the colour."""

    def close(self):
        """Nothing to release."""


class GpiodPwmDriver:
    """Drive three GPIO lines with software PWM from a thread of its own."""

    def __init__(self, pins, chip="/dev/gpiochip0", hz=200):
        pins = tuple(pins)
        if len(pins) != 3:
            raise ValueError(f"LED needs 3 pins (red, green, blue), got {len(pins)}")
        for pin in pins:
            if pin in RESERVED_PINS:
                raise ValueError(f"GPIO {pin} is reserved for Capture, not for the LED")
        import gpiod
        from gpiod.line import Direction, Value

        self._active = Value.ACTIVE
        self._inactive = Value.INACTIVE
        self._pins = pins
        self._period = 1.0 / hz
        self._duty = (0.0, 0.0, 0.0)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._closed = False
        self._lines = gpiod.request_lines(
            chip,
            consumer="wiresploit-led",
            config={
                p: gpiod.LineSettings(
                    direction=Direction.OUTPUT, output_value=Value.INACTIVE
                )
                for p in pins
            },
        )
        self._thread = threading.Thread(target=self._run, name="led-pwm", daemon=True)
        self._thread.start()

    def set(self, rgb):
        """Set the duty of each channel, 0.0 to 1.0."""
        duty = tuple(min(1.0, max(0.0, float(v))) for v in rgb)
        with self._lock:
            self._duty = duty

    def _run(self):
        try:
            while not self._stop.is_set():
                self._cycle()
        except Exception:
            LOG.exception("LED PWM stopped after a GPIO error")
        finally:
            self._all_low()

    def _cycle(self):
        with self._lock:
            duty = self._duty
        start = time.monotonic()
        on = {p: d > 0 for p, d in zip(self._pins, duty)}
        self._lines.set_values({p: self._val(v) for p, v in on.items()})
        for d, p in sorted(zip(duty, self._pins)):
            if 0 < d < 1:
                wait = start + d * self._period - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                self._lines.set_values({p: self._inactive})
        rest = start + self._period - time.monotonic()
        if rest > 0:
            self._stop.wait(rest)

    def _all_low(self):
        """Drive every pin inactive, best effort."""
        try:
            self._lines.set_values({p: self._inactive for p in self._pins})
        except Exception:
            LOG.exception("LED pins could not be driven low")

    def _val(self, on):
        return self._active if on else self._inactive

    def close(self):
        """Stop the thread, switch the LED off and release the lines, once.

        If the thread does not stop in time, nothing is written or released,
        so no PWM write can follow the final all-low write.
        """
        if self._closed:
            return
        self._stop.set()
        self._thread.join(timeout=1.0)
        if self._thread.is_alive():
            LOG.error("LED PWM thread did not stop: lines left as they are")
            return
        self._closed = True
        self._all_low()
        self._lines.release()


class LedController:
    """Pick a colour and pattern 50 times a second and send it to the driver."""

    def __init__(
        self,
        driver,
        get_mode: Callable[[], str],
        get_state: Callable[[], str],
        clock: Callable[[], float] = time.monotonic,
        fps: int = 50,
    ):
        self._driver = driver
        self._get_mode = get_mode
        self._get_state = get_state
        self._clock = clock
        self._interval = 1.0 / fps
        self._color: str | None = None
        self._identify: tuple[str, float] | None = None
        self._t0 = clock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def set_color(self, name):
        """Set the Node's own colour name, or None when it has none."""
        self._color = name

    def identify(self, color: str, seconds: int):
        """Blink ``color`` for ``seconds`` so the person can find this Node."""
        self._identify = (color, self._clock() + seconds)

    def tick(self):
        """Compute one frame and send it to the driver."""
        now = self._clock()
        name, pattern = choose(
            self._get_mode(), self._get_state(), self._color, self._identify, now
        )
        level = brightness(pattern, now - self._t0)
        rgb = PALETTE_RGB.get(name, PALETTE_RGB["white"])
        self._driver.set(tuple(c / 255 * level for c in rgb))

    def start(self):
        """Start the frame thread."""
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="led", daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                LOG.exception("LED frame failed")
            self._stop.wait(self._interval)

    def stop(self):
        """Stop the thread, switch the LED off and close the driver."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        self._driver.set((0.0, 0.0, 0.0))
        self._driver.close()


def make_driver(led_pins: str):
    """Build the driver for ``LED_PINS`` ("13,19,26"), or a NullDriver."""
    if not led_pins.strip():
        LOG.info("No LED_PINS set: LED off")
        return NullDriver()
    try:
        pins = tuple(int(p) for p in led_pins.split(","))
        return GpiodPwmDriver(pins)
    except ImportError:
        LOG.warning("gpiod is not installed: LED off")
    except (ValueError, OSError) as exc:
        LOG.warning("LED_PINS %r not usable (%s): LED off", led_pins, exc)
    return NullDriver()
