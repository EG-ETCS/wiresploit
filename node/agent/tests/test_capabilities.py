"""Tests for the capability scan against a fake /sys tree.

Module: test_capabilities
Purpose: Check what ``capabilities.scan`` reports for the onboard analyzer,
    network, Bluetooth, serial and USB devices, and how the revision changes.
Owner: node

Plain unittest, so it runs with ``python3 <file>`` as well as pytest. The
fake tree uses real symlinks, laid out like the kernel's.
"""

import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT_DIR = os.path.dirname(HERE)
sys.path.insert(0, AGENT_DIR)

import capabilities

CHANNELS = [1, 2, 4, 8]


def write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def make_usb(tree, path, vid, pid, product=None, serial=None, cls="00"):
    """Make a USB device folder and its /sys/bus/usb/devices link."""
    folder = os.path.join(tree, "sys", "devices", "pci0", path)
    write(os.path.join(folder, "idVendor"), vid + "\n")
    write(os.path.join(folder, "idProduct"), pid + "\n")
    write(os.path.join(folder, "bDeviceClass"), cls + "\n")
    if product:
        write(os.path.join(folder, "product"), product + "\n")
    if serial:
        write(os.path.join(folder, "serial"), serial + "\n")
    os.makedirs(os.path.join(tree, "sys", "bus", "usb", "devices"), exist_ok=True)
    link = os.path.join(tree, "sys", "bus", "usb", "devices", os.path.basename(path))
    os.symlink(folder, link)
    return folder


def make_class(tree, cls, name, parent=None, files=None, link_dir=None):
    """Make /sys/class/<cls>/<name>, a link into the parent device folder.

    link_dir puts the link somewhere else under /sys, for example
    "bus/i2c/devices", where the kernel lists I2C adapters.
    """
    parent = parent or os.path.join(tree, "sys", "devices", "platform", "dev0")
    target = os.path.join(parent, cls, name)
    os.makedirs(target, exist_ok=True)
    for fname, text in (files or {}).items():
        if fname.endswith("/"):
            os.makedirs(os.path.join(target, fname), exist_ok=True)
        else:
            write(os.path.join(target, fname), text)
    links = os.path.join(tree, "sys", link_dir or os.path.join("class", cls))
    os.makedirs(links, exist_ok=True)
    os.symlink(target, os.path.join(links, name))
    os.symlink(parent, os.path.join(target, "device"))
    return target


class CapabilitiesTest(unittest.TestCase):
    def setUp(self):
        self.tree = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tree, True)
        self.sys = os.path.join(self.tree, "sys")
        self.dev = os.path.join(self.tree, "dev")
        os.makedirs(self.sys)
        os.makedirs(self.dev)
        self.binary = os.path.join(self.tree, "pi5la")

    def scan(self, **kwargs):
        kwargs.setdefault("pi5la_bin", self.binary)
        kwargs.setdefault("channels", CHANNELS)
        kwargs.setdefault("max_rate", "200M")
        records, rev = capabilities.scan(self.sys, self.dev, **kwargs)
        return {record["id"]: record for record in records}, rev

    def test_onboard_available(self):
        write(self.binary)
        write(os.path.join(self.dev, "pio0"))
        records, _ = self.scan()
        self.assertEqual(
            records["onboard"],
            {
                "id": "onboard",
                "kind": "logic_analyzer",
                "name": "Onboard logic analyzer",
                "available": True,
                "capture_supported": True,
                "detail": {
                    "channels": [1, 2, 4, 8],
                    "base_gpio": 2,
                    "max_rate": "200M",
                },
            },
        )

    def test_onboard_missing_pio(self):
        write(self.binary)
        records, _ = self.scan()
        self.assertIs(records["onboard"]["available"], False)
        self.assertEqual(records["onboard"]["detail"]["reason"], "/dev/pio0 missing")

    def test_onboard_missing_binary(self):
        write(os.path.join(self.dev, "pio0"))
        records, _ = self.scan()
        self.assertIs(records["onboard"]["available"], False)
        self.assertEqual(records["onboard"]["detail"]["reason"], "pi5la binary missing")

    def test_network_classes(self):
        make_class(self.tree, "net", "lo")
        make_class(
            self.tree, "net", "wlan0", files={"operstate": "up\n", "wireless/": ""}
        )
        make_class(self.tree, "net", "eth0", files={"operstate": "down\n"})
        records, _ = self.scan(uplink_ifname="eth0")
        self.assertNotIn("network-lo", records)
        self.assertIs(records["network-wlan0"]["detail"]["wireless"], True)
        self.assertEqual(records["network-wlan0"]["detail"]["operstate"], "up")
        self.assertIs(records["network-eth0"]["detail"]["wireless"], False)
        self.assertIs(records["network-eth0"]["detail"]["uplink"], True)
        self.assertIs(records["network-wlan0"]["detail"]["uplink"], False)
        self.assertIs(records["network-eth0"]["capture_supported"], False)

    def test_usb_nic_gets_usb_fields(self):
        dev = make_usb(self.tree, "usb1/1-1.2", "0bda", "8153", product="USB NIC")
        iface = os.path.join(dev, "1-1.2:1.0")
        make_class(self.tree, "net", "eth1", parent=iface, files={"operstate": "up\n"})
        records, _ = self.scan()
        detail = records["network-eth1"]["detail"]
        self.assertEqual(detail["usb_id"], "0bda:8153")
        self.assertEqual(detail["usb_path"], "1-1.2")
        self.assertNotIn("usb-1-1.2", records)

    def test_bluetooth_skips_connections(self):
        make_class(self.tree, "bluetooth", "hci0")
        make_class(self.tree, "bluetooth", "hci0:256")
        records, _ = self.scan()
        found = [key for key in records if key.startswith("bluetooth")]
        self.assertEqual(found, ["bluetooth-hci0"])

    def test_serial_filter(self):
        for name in ("ttyUSB0", "ttyACM0", "ttyAMA0", "tty1", "ttyS0"):
            make_class(self.tree, "tty", name)
        records, _ = self.scan()
        found = sorted(key for key in records if key.startswith("serial"))
        self.assertEqual(found, ["serial-ttyACM0", "serial-ttyAMA0", "serial-ttyUSB0"])

    def test_unclaimed_usb_by_name(self):
        make_usb(self.tree, "usb1/1-1.3", "1d50", "6002", product="Ubertooth One")
        records, _ = self.scan()
        record = records["usb-1-1.3"]
        self.assertEqual(record["kind"], "usb")
        self.assertEqual(record["name"], "Ubertooth One")
        self.assertIs(record["capture_supported"], False)
        self.assertEqual(record["detail"]["usb_id"], "1d50:6002")

    def test_hubs_skipped(self):
        make_usb(self.tree, "usb1", "1d6b", "0002", cls="09")
        make_usb(self.tree, "usb1/1-1", "05e3", "0610", cls="09")
        records, _ = self.scan()
        self.assertEqual([key for key in records if key.startswith("usb")], [])

    def test_usb_without_product(self):
        make_usb(self.tree, "usb1/1-1.4", "dead", "beef")
        records, _ = self.scan()
        self.assertEqual(records["usb-1-1.4"]["name"], "unknown USB device")

    def test_vanishing_file_is_skipped(self):
        make_usb(self.tree, "usb1/1-1.3", "1d50", "6002", product="Ubertooth One")
        make_usb(self.tree, "usb1/1-1.4", "dead", "beef", product="Other")
        real_open = open

        def flaky(path, *args, **kwargs):
            if str(path).endswith(os.path.join("1-1.3", "idVendor")):
                raise FileNotFoundError(path)
            return real_open(path, *args, **kwargs)

        with mock.patch("builtins.open", flaky):
            records, _ = self.scan()
        self.assertNotIn("usb-1-1.3", records)
        self.assertIn("usb-1-1.4", records)
        self.assertIn("onboard", records)
        for record in records.values():
            self.assertNotIn("None", record["detail"].get("usb_id", ""))

    def test_spi_and_i2c_classes(self):
        make_class(self.tree, "spi_master", "spi0")
        # Kernels without CONFIG_I2C_COMPAT (Pi OS Trixie) have no
        # /sys/class/i2c-adapter; adapters are listed in /sys/bus/i2c/devices.
        make_class(self.tree, "i2c", "i2c-1", link_dir="bus/i2c/devices")
        records, _ = self.scan()
        self.assertEqual(records["spi-spi0"]["kind"], "spi")
        self.assertEqual(records["i2c-i2c-1"]["kind"], "i2c")

    def test_i2c_client_devices_skipped(self):
        # 1-0050 is a chip on bus 1, not an adapter.
        make_class(self.tree, "i2c", "i2c-1", link_dir="bus/i2c/devices")
        make_class(self.tree, "i2c", "1-0050", link_dir="bus/i2c/devices")
        records, _ = self.scan()
        self.assertEqual([r for r in records if r.startswith("i2c-")], ["i2c-i2c-1"])

    def test_serial_usb_is_claimed(self):
        dev = make_usb(self.tree, "usb1/1-1.5", "0403", "6001", product="FT232R")
        iface = os.path.join(dev, "1-1.5:1.0")
        make_class(self.tree, "tty", "ttyUSB0", parent=iface)
        records, _ = self.scan()
        self.assertEqual(records["serial-ttyUSB0"]["detail"]["usb_id"], "0403:6001")
        self.assertNotIn("usb-1-1.5", records)

    def test_rev_stable_and_changes(self):
        make_usb(self.tree, "usb1/1-1.3", "1d50", "6002", product="Ubertooth One")
        _, first = self.scan()
        _, second = self.scan()
        self.assertEqual(first, second)
        self.assertEqual(len(first), 12)
        make_usb(self.tree, "usb1/1-1.4", "dead", "beef", product="Other")
        _, third = self.scan()
        self.assertNotEqual(first, third)


class WatcherTests(unittest.TestCase):
    """The polling watcher calls back only when the revision changes."""

    def test_watcher_fires_on_change_only(self):
        results = iter([([1], "a"), ([1], "a"), ([2], "b")])
        calls = []
        watcher = capabilities.CapabilityWatcher(
            lambda: next(results), lambda recs, rev: calls.append(rev)
        )
        self.assertTrue(watcher.scan_now())
        self.assertFalse(watcher.scan_now())
        self.assertTrue(watcher.scan_now())
        self.assertEqual(calls, ["a", "b"])

    def test_watcher_keeps_last_on_error(self):
        changes = []
        polled = threading.Event()
        count = []

        def broken():
            count.append(1)
            if len(count) >= 2:
                polled.set()
            raise OSError("sys gone")

        watcher = capabilities.CapabilityWatcher(
            broken, lambda recs, rev: changes.append(rev), poll_s=0.01
        )
        watcher.start()
        self.assertTrue(polled.wait(5))
        self.assertTrue(watcher._thread.is_alive())
        watcher.stop()
        self.assertGreaterEqual(len(count), 2)
        self.assertEqual(changes, [])
        self.assertFalse(watcher._thread.is_alive())

    def test_watcher_survives_raising_callback(self):
        calls = []
        twice = threading.Event()

        def scan_fn():
            return [], str(len(calls))

        def on_change(recs, rev):
            calls.append(rev)
            if len(calls) >= 2:
                twice.set()
            raise RuntimeError("callback broke")

        watcher = capabilities.CapabilityWatcher(scan_fn, on_change, poll_s=0.01)
        watcher.start()
        self.assertTrue(twice.wait(5))
        self.assertTrue(watcher._thread.is_alive())
        watcher.stop()
        self.assertGreaterEqual(len(calls), 2)

    def test_scan_now_survives_value_error(self):
        changes = []

        def malformed():
            raise ValueError("bad sysfs value")

        watcher = capabilities.CapabilityWatcher(
            malformed, lambda recs, rev: changes.append(rev)
        )
        self.assertFalse(watcher.scan_now())
        self.assertEqual(changes, [])

    def test_interface_for_ip_unknown_is_none(self):
        self.assertIsNone(capabilities.interface_for_ip("203.0.113.77"))


if __name__ == "__main__":
    unittest.main()
