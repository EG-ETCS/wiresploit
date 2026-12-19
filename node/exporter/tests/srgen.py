"""Generate pi5la-style bursts with known UART, SPI and I2C traffic.

Module: srgen
Purpose: Build ``burst-NNNN.sr`` files and their sidecars, the same way pi5la
    writes them, so sr2es can be checked against the real sigrok-cli without
    a Pi. Test helper only; not installed.
Owner: node

A burst is a srzip file: ``version`` ("2"), ``metadata`` (probe names
``GPIO<base+k>``, as pi5la names them) and ``logic-1-1``, one byte per sample
with channel k in bit k.

Example::

    burst = Burst(rate_hz=4_000_000, channels=4)
    burst.uart(0, b"hi\\r\\n", baud=115200)
    burst.spi(clk=2, mosi=3, cs=None, data=b"\\x9f\\x00")
    burst.write("captures/S-1", 1)
"""

import json
import os
import zipfile

BASE_GPIO = 2


class Burst:
    """One burst being drawn, channel by channel, then written as pi5la would.

    Every channel starts idle high (UART, I2C and an inactive CS are high) or
    low (SPI clock and data). Signals are drawn into their own time slot one
    after the other, separated by ``idle_s`` of silence, so tests know exactly
    which bytes come first.

    Args:
        rate_hz: Sample rate.
        channels: Recorded channel count (1, 2, 4 or 8).
        idle_s: Silence before the first signal and between signals.
    """

    def __init__(self, rate_hz, channels, idle_s=0.0002):
        self.rate_hz = rate_hz
        self.channels = channels
        self.idle = int(idle_s * rate_hz)
        self.levels = [[] for _ in range(channels)]
        self.initial = [1] * channels
        self.cursor = self.idle

    # -- drawing helpers ---------------------------------------------------
    def _pad_all(self, until):
        for k in range(self.channels):
            line = self.levels[k]
            last = line[-1] if line else self.initial[k]
            line.extend([last] * (until - len(line)))

    def _set(self, k, level, samples):
        self.levels[k].extend([level] * samples)

    def idle_low(self, *channels):
        """Make these channels idle low (SPI clock, data and active-high CS)."""
        for k in channels:
            self.initial[k] = 0

    def _start_slot(self):
        self._pad_all(self.cursor)

    def _end_slot(self):
        self.cursor = max(len(line) for line in self.levels) + self.idle
        self._pad_all(self.cursor)

    # -- protocols ---------------------------------------------------------
    def uart(self, ch, data, baud=115200, parity="none", stop_bits=1, gap_s=0.0):
        """Draw UART frames on one channel: start, 8 data bits LSB first,
        optional parity, stop. ``gap_s`` of idle between bytes."""
        self._start_slot()
        bit = round(self.rate_hz / baud)
        gap = int(gap_s * self.rate_hz)
        others = [k for k in range(self.channels) if k != ch]
        for byte in data:
            bits = [0] + [(byte >> i) & 1 for i in range(8)]
            if parity != "none":
                ones = sum(bits[1:])
                bits.append(ones % 2 if parity == "even" else 1 - ones % 2)
            bits += [1] * stop_bits
            for value in bits:
                self._set(ch, value, bit)
            self._set(ch, 1, gap)
        self._hold(others)
        self._end_slot()

    def spi(
        self, clk, data, mosi=None, miso=None, cs=None, reply=b"", clock_hz=500_000
    ):
        """Draw one SPI mode 0 transfer, MSB first: CS low, 8 clocks per
        byte (data set while the clock is low, read on the rising edge), CS
        high. ``reply`` goes on MISO, ``data`` on MOSI."""
        self._start_slot()
        half = max(1, round(self.rate_hz / clock_hz / 2))
        wires = [k for k in (clk, mosi, miso, cs) if k is not None]
        others = [k for k in range(self.channels) if k not in wires]
        if cs is not None:
            self._set(cs, 0, half * 2)
            self._set(clk, 0, half * 2)
            for k in (mosi, miso):
                if k is not None:
                    self._set(k, 0, half * 2)
        reply = reply.ljust(len(data), b"\x00")
        for out_byte, in_byte in zip(data, reply):
            for i in range(7, -1, -1):
                for k, byte in ((mosi, out_byte), (miso, in_byte)):
                    if k is not None:
                        self._set(k, (byte >> i) & 1, half * 2)
                self._set(clk, 0, half)
                self._set(clk, 1, half)
                if cs is not None:
                    self._set(cs, 0, half * 2)
        self._set(clk, 0, half * 2)
        for k in (mosi, miso):
            if k is not None:
                self._set(k, 0, half * 2)
        if cs is not None:
            self._set(cs, 0, half * 2)
            self._set(cs, 1, half * 2)
            self._set(clk, 0, half * 2)
        self._hold(others)
        self._end_slot()

    def i2c(self, scl, sda, address, data, read=False, clock_hz=100_000):
        """Draw one I2C transaction: start, 7-bit address and R/W, then the
        bytes, each followed by ACK (the last byte of a read gets NACK), then
        stop."""
        self._start_slot()
        quarter = max(1, round(self.rate_hz / clock_hz / 4))
        others = [k for k in range(self.channels) if k not in (scl, sda)]

        def step(scl_level, sda_level, quarters=1):
            self._set(scl, scl_level, quarter * quarters)
            self._set(sda, sda_level, quarter * quarters)

        def bit(value):
            step(0, value)  # change data while the clock is low
            step(1, value, 2)  # clock high: data is read
            step(0, value)

        step(1, 1, 2)
        step(1, 0, 2)  # start: SDA falls while SCL is high
        step(0, 0)
        for value in [(address >> i) & 1 for i in range(6, -1, -1)] + [
            1 if read else 0
        ]:
            bit(value)
        bit(0)  # ACK from the target
        for n, byte in enumerate(data):
            for i in range(7, -1, -1):
                bit((byte >> i) & 1)
            last_read = read and n == len(data) - 1
            bit(1 if last_read else 0)
        step(0, 0)
        step(1, 0, 2)
        step(1, 1, 2)  # stop: SDA rises while SCL is high
        self._hold(others)
        self._end_slot()

    def toggle(self, ch, times=3, period_s=0.00005):
        """Draw a few level changes on a raw channel."""
        self._start_slot()
        half = int(period_s * self.rate_hz / 2)
        level = self.initial[ch]
        for _ in range(times * 2):
            level ^= 1
            self._set(ch, level, half)
        self._hold([k for k in range(self.channels) if k != ch])
        self._end_slot()

    def _hold(self, channels):
        end = max(len(line) for line in self.levels)
        for k in channels:
            line = self.levels[k]
            last = line[-1] if line else self.initial[k]
            line.extend([last] * (end - len(line)))

    # -- output ------------------------------------------------------------
    def samples(self):
        """The burst as bytes, one per sample, channel k in bit k."""
        self._pad_all(self.cursor)
        out = bytearray(self.cursor)
        for k, line in enumerate(self.levels):
            mask = 1 << k
            for i, value in enumerate(line[: self.cursor]):
                if value:
                    out[i] |= mask
        return bytes(out)

    def write(self, folder, index, start_ns=1_765_000_000_000_000_000, **sidecar):
        """Write ``burst-NNNN.sr`` and its sidecar into ``folder``.

        Returns:
            The .sr path.
        """
        os.makedirs(folder, exist_ok=True)
        data = self.samples()
        rate = self.rate_hz
        if rate % 1_000_000 == 0:
            rate_text = f"{rate // 1_000_000} MHz"
        elif rate % 1000 == 0:
            rate_text = f"{rate // 1000} kHz"
        else:
            rate_text = f"{rate} Hz"
        metadata = [
            "[global]",
            "sigrok version=0.5.2",
            "",
            "[device 1]",
            "capturefile=logic-1",
            f"total probes={self.channels}",
            f"samplerate={rate_text}",
            "total analog=0",
        ]
        metadata += [f"probe{k + 1}=GPIO{BASE_GPIO + k}" for k in range(self.channels)]
        metadata.append("unitsize=1")
        path = os.path.join(folder, f"burst-{index:04d}.sr")
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as sr:
            sr.writestr("version", "2")
            sr.writestr("metadata", "\n".join(metadata) + "\n")
            sr.writestr("logic-1-1", data)
        meta = {
            "samplerate_hz": rate,
            "channels": self.channels,
            "base_gpio": BASE_GPIO,
            "burst": os.path.basename(path),
            "start_sample": 0,
            "samples": len(data),
            "start_time_ns": start_ns,
            "first_edge_sample": self.idle,
            "first_edge_time_ns": start_ns + self.idle * 1_000_000_000 // rate,
            "gap_before_s": 0.0,
            "protocol": "raw",
            "dut_id": "",
            "edges": 0,
            "active_channels": list(range(self.channels)),
            "written_by": "srgen",
        }
        meta.update(sidecar)
        with open(path + ".meta.json", "w") as f:
            json.dump(meta, f, indent=2)
        return path
