"""Detect the hardware attached to the Node.

Module: capabilities
Purpose: Scan the Linux ``/sys`` device classes (and the I2C bus) and report what the Node can
    use: the onboard logic analyzer, network interfaces, Bluetooth adapters,
    serial ports, SPI and I2C devices, and USB devices no class claims.
Owner: node

``scan`` is a pure function of the folders it reads, so tests build a fake
``/sys`` tree. A device that vanishes while it is read is skipped; it never
fails the scan. Only the standard library is used.

Each record is ``{"id", "kind", "name", "available", "capture_supported",
"detail"}``. ``kind`` is one of ``logic_analyzer``, ``network``,
``bluetooth``, ``serial``, ``spi``, ``i2c`` or ``usb``. ``compute_rev`` gives
a short hash of the record list, so a watcher can tell when it changed.
``CapabilityWatcher`` polls ``scan`` in a thread and reports each change.
"""

import fcntl
import hashlib
import json
import logging
import os
import socket
import struct
import threading

LOG = logging.getLogger("node_agent.capabilities")

CAPS_POLL_S = 2.0
SIOCGIFADDR = 0x8915

ONBOARD_BASE_GPIO = 2
SERIAL_PREFIXES = ("ttyUSB", "ttyACM", "ttyAMA")
USB_HUB_CLASS = "09"


def _read(path):
    """Return the stripped text of a file, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read().strip()
    except OSError:
        return None


def _driver(path):
    """Return the bound driver name of a device folder, or None."""
    link = os.path.join(path, "driver")
    if not os.path.islink(link):
        return None
    return os.path.basename(os.path.realpath(link))


def _usb_detail(folder):
    """Return the USB fields of a USB device folder.

    Returns None when ``idVendor`` or ``idProduct`` cannot be read, for
    example because the device was unplugged during the scan.
    """
    vendor = _read(os.path.join(folder, "idVendor"))
    product_id = _read(os.path.join(folder, "idProduct"))
    if not vendor or not product_id:
        return None
    detail = {
        "usb_id": f"{vendor}:{product_id}",
        "usb_path": os.path.basename(folder),
    }
    for key, name in (
        ("product", "product"),
        ("manufacturer", "manufacturer"),
        ("serial", "serial"),
    ):
        value = _read(os.path.join(folder, name))
        if value:
            detail[key] = value
    return detail


def _usb_parent(path):
    """Find the USB device a class entry hangs under.

    Returns ``(folder, detail)``, or ``(None, {})`` when the entry is not on
    USB. The walk goes up from the entry's real path to the first folder
    that holds ``idVendor``.
    """
    folder = os.path.realpath(path)
    while folder and folder != os.path.dirname(folder):
        if os.path.exists(os.path.join(folder, "idVendor")):
            detail = _usb_detail(folder)
            if detail is None:
                return None, {}
            return folder, detail
        folder = os.path.dirname(folder)
    return None, {}


def _detect_onboard(dev_root, pi5la_bin, channels, max_rate):
    """Return the record of the onboard pi5la logic analyzer."""
    detail = {
        "channels": list(channels),
        "base_gpio": ONBOARD_BASE_GPIO,
        "max_rate": max_rate,
    }
    available = True
    if not pi5la_bin or not os.path.isfile(pi5la_bin):
        detail["reason"] = "pi5la binary missing"
        available = False
    elif not os.path.exists(os.path.join(dev_root, "pio0")):
        detail["reason"] = "/dev/pio0 missing"
        available = False
    return {
        "id": "onboard",
        "kind": "logic_analyzer",
        "name": "Onboard logic analyzer",
        "available": available,
        "capture_supported": available,
        "detail": detail,
    }


def _is_network(name):
    """Keep every network interface except loopback."""
    return name != "lo"


def _is_bluetooth(name):
    """Keep adapters such as ``hci0``; drop ``hci0:256`` connection entries."""
    return ":" not in name


def _is_serial(name):
    """Keep USB, ACM and AMA serial ports; drop virtual consoles and ttyS."""
    return name.startswith(SERIAL_PREFIXES)


def _any(_name):
    """Keep every entry."""
    return True


def _is_i2c_adapter(name):
    """Keep adapters such as ``i2c-1``; drop chips on a bus such as ``1-0050``."""
    return name.startswith("i2c-") and name[4:].isdigit()


# (folder under /sys, kind, name filter). I2C adapters are read from
# bus/i2c/devices because class/i2c-adapter only exists on kernels built with
# CONFIG_I2C_COMPAT, which Raspberry Pi OS Trixie is not.
CLASS_TABLE = (
    ("class/net", "network", _is_network),
    ("class/bluetooth", "bluetooth", _is_bluetooth),
    ("class/tty", "serial", _is_serial),
    ("class/spi_master", "spi", _any),
    ("bus/i2c/devices", "i2c", _is_i2c_adapter),
)


def _class_record(sys_root, folder, kind, name, uplink_ifname):
    """Build one class record and return it with its USB parent folder."""
    path = os.path.join(sys_root, folder, name)
    detail = {}
    usb_folder, usb = _usb_parent(path)
    detail.update(usb)
    driver = _driver(os.path.join(path, "device"))
    if driver:
        detail["driver"] = driver
    if kind == "network":
        detail["operstate"] = _read(os.path.join(path, "operstate"))
        detail["wireless"] = os.path.isdir(os.path.join(path, "wireless"))
        detail["uplink"] = name == uplink_ifname
    record = {
        "id": f"{kind}-{name}",
        "kind": kind,
        "name": name,
        "available": True,
        "capture_supported": False,
        "detail": detail,
    }
    return record, usb_folder


def _detect_classes(sys_root, uplink_ifname):
    """Walk the class table. Returns ``(records, claimed_usb_folders)``."""
    records = []
    claimed = set()
    for folder, kind, name_filter in CLASS_TABLE:
        class_dir = os.path.join(sys_root, folder)
        try:
            names = sorted(os.listdir(class_dir))
        except OSError:
            continue
        for name in names:
            if not name_filter(name):
                continue
            record, usb_folder = _class_record(
                sys_root, folder, kind, name, uplink_ifname
            )
            records.append(record)
            if usb_folder:
                claimed.add(usb_folder)
    return records, claimed


def _detect_unclaimed_usb(sys_root, claimed):
    """Return records for USB devices that no class entry claims."""
    records = []
    usb_dir = os.path.join(sys_root, "bus", "usb", "devices")
    try:
        names = sorted(os.listdir(usb_dir))
    except OSError:
        return records
    for name in names:
        folder = os.path.realpath(os.path.join(usb_dir, name))
        if name.startswith("usb") or folder in claimed:
            continue
        if not os.path.exists(os.path.join(folder, "idVendor")):
            continue
        device_class = _read(os.path.join(folder, "bDeviceClass"))
        if device_class is None or device_class == USB_HUB_CLASS:
            continue
        detail = _usb_detail(folder)
        if detail is None:
            continue
        driver = _driver(folder)
        if driver:
            detail["driver"] = driver
        records.append(
            {
                "id": f"usb-{name}",
                "kind": "usb",
                "name": detail.get("product", "unknown USB device"),
                "available": True,
                "capture_supported": False,
                "detail": detail,
            }
        )
    return records


def scan(
    sys_root="/sys",
    dev_root="/dev",
    pi5la_bin="",
    channels=(),
    max_rate="",
    uplink_ifname=None,
    extra=(),
):
    """Scan the attached hardware.

    Args:
        sys_root: The ``/sys`` folder (a fake tree in tests).
        dev_root: The ``/dev`` folder.
        pi5la_bin: Path of the pi5la binary; empty when unknown.
        channels: Channel counts the onboard analyzer supports.
        max_rate: The onboard analyzer's top sample rate, for example ``200M``.
        uplink_ifname: The interface that carries the Core link, if known.
        extra: Records that do not come from ``/sys``, such as the ``sigrok``
            decoder catalog record (D-40).

    Returns:
        ``(records, rev)``: records sorted by id, and their short hash.
    """
    records = [_detect_onboard(dev_root, pi5la_bin, channels, max_rate)]
    class_records, claimed = _detect_classes(sys_root, uplink_ifname)
    records += class_records
    records += _detect_unclaimed_usb(sys_root, claimed)
    records += list(extra)
    records.sort(key=lambda record: record["id"])
    return records, compute_rev(records)


def compute_rev(records):
    """Return the first 12 hex digits of the SHA-256 of the records."""
    text = json.dumps(records, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def interface_for_ip(ip):
    """Return the name of the interface that holds an IPv4 address.

    Args:
        ip: A dotted IPv4 address.

    Returns:
        The interface name, or None when no interface has it or the lookup
        fails.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            for _, name in socket.if_nameindex():
                request = struct.pack("256s", name.encode()[:15])
                try:
                    answer = fcntl.ioctl(sock.fileno(), SIOCGIFADDR, request)
                except OSError:
                    continue
                if socket.inet_ntoa(answer[20:24]) == ip:
                    return name
    except OSError:
        return None
    return None


class CapabilityWatcher:
    """Polls a scan function and calls back when the revision changes.

    Args:
        scan_fn: Returns ``(records, rev)``; usually ``scan`` with its
            folders bound.
        on_change: Called with ``(records, rev)`` for the first scan and for
            every later change.
        poll_s: Seconds between scans.
    """

    def __init__(self, scan_fn, on_change, poll_s=CAPS_POLL_S):
        self.scan_fn = scan_fn
        self.on_change = on_change
        self.poll_s = poll_s
        self._rev = None
        self._stop = threading.Event()
        self._thread = None

    def scan_now(self):
        """Scan once.

        Returns:
            True when the revision changed and ``on_change`` was called. A
            failed scan keeps the last result and returns False.
        """
        try:
            records, rev = self.scan_fn()
        except Exception:  # a bad sysfs value must never stop the Node
            LOG.exception("capability scan failed")
            return False
        if rev == self._rev:
            return False
        self._rev = rev
        try:
            self.on_change(records, rev)
        except Exception:  # a failing callback must not stop the watcher
            LOG.exception("capability change callback failed")
        return True

    def start(self):
        """Start the polling thread."""
        self._thread = threading.Thread(
            target=self._run, name="capability-watcher", daemon=True
        )
        self._thread.start()

    def stop(self, timeout=5.0):
        """Stop the thread and wait for it."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self):
        while not self._stop.wait(self.poll_s):
            self.scan_now()
