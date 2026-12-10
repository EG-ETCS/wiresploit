"""Plug and unplug simulated devices on the dev Nodes.

Module: fake_devices
Purpose: Add or remove devices in the fake sysfs and /dev trees that
    dev_with_agents.py gives each dev Node, so hotplug can be tried in the
    Capabilities tab without hardware. List shows what each Node's scan sees.
Owner: Full Stack team

The dev Node agents rescan every 2 s, so a change shows in the Capabilities
tab a few seconds later. By default the newest dev run folder is used
(<tmp>/wiresploit-dev-*); give --root to pick another. Changes last until
dev_with_agents.py stops.

Run (from core/backend/, while dev_with_agents.py is running):
    python tools/fake_devices.py list
    python tools/fake_devices.py add pi-a bluetooth hci2
    python tools/fake_devices.py add pi-a usb 1-1.5 --id 1366:0105 --name "J-Link"
    python tools/fake_devices.py remove pi-a usb 1-1.3
    python tools/fake_devices.py remove pi-b logic_analyzer
"""
import argparse
import glob
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
AGENT_DIR = os.path.join(REPO, "node", "agent")
sys.path.insert(0, AGENT_DIR)

from capabilities import CLASS_TABLE, scan  # noqa: E402

FAKE_PI5LA = os.path.join(AGENT_DIR, "tests", "fake_pi5la.py")
# kind -> sysfs class folder, from the scan's own table, so both always agree.
CLASS_FOLDERS = {kind: folder for folder, kind, _ in CLASS_TABLE}
CLASS_FILTERS = {kind: name_filter for _, kind, name_filter in CLASS_TABLE}
KINDS = sorted(CLASS_FOLDERS) + ["usb", "logic_analyzer"]


class DeviceError(Exception):
    """A device cannot be added or removed as asked."""


def newest_root():
    """Return the newest dev run folder, or None when there is none."""
    runs = glob.glob(os.path.join(tempfile.gettempdir(), "wiresploit-dev-*"))
    runs = [path for path in runs if os.path.isdir(path)]
    return max(runs, key=os.path.getmtime) if runs else None


def node_folder(root, node):
    """Return the fake tree folder of one dev Node."""
    folder = os.path.join(root, node)
    if not os.path.isdir(os.path.join(folder, "sys")):
        nodes = ", ".join(list_nodes(root)) or "none"
        raise DeviceError(f"No dev Node {node} in {root}. Nodes: {nodes}")
    return folder


def list_nodes(root):
    """Return the names of the dev Nodes that have a fake tree."""
    return sorted(
        name for name in os.listdir(root) if os.path.isdir(os.path.join(root, name, "sys"))
    )


def entry_path(folder, kind, name):
    """Return the file or folder that stands for one device."""
    if kind == "logic_analyzer":
        return os.path.join(folder, "dev", "pio0")
    if not name or "/" in name or name in (".", ".."):
        raise DeviceError(f"Give a device name without '/', for example: {example(kind)}")
    if kind == "usb":
        return os.path.join(folder, "sys", "bus", "usb", "devices", name)
    return os.path.join(folder, "sys", "class", CLASS_FOLDERS[kind], name)


def example(kind):
    """Return an example device name for a kind."""
    return {
        "network": "eth1",
        "bluetooth": "hci2",
        "serial": "ttyACM0",
        "spi": "spi1",
        "i2c": "i2c-3",
        "usb": "1-1.5",
    }.get(kind, "")


def add(folder, kind, name, usb_id=None, product=None):
    """Plug in a device. Returns the path that was created."""
    path = entry_path(folder, kind, name)
    if os.path.lexists(path):
        raise DeviceError(f"{kind} {name or 'pio0'} is already plugged in")
    if kind == "logic_analyzer":
        open(path, "w").close()
        return path
    if kind == "usb":
        if name.startswith("usb"):
            raise DeviceError("A USB name starting with 'usb' is a hub and is skipped; use e.g. 1-1.5")
        if not usb_id or usb_id.count(":") != 1:
            raise DeviceError("A USB device needs --id VID:PID, for example --id 1366:0105")
        vendor, product_id = usb_id.split(":")
        os.makedirs(path)
        files = {"idVendor": vendor, "idProduct": product_id, "bDeviceClass": "00"}
        if product:
            files["product"] = product
        for file_name, text in files.items():
            with open(os.path.join(path, file_name), "w", encoding="utf-8") as handle:
                handle.write(text + "\n")
        return path
    if not CLASS_FILTERS[kind](name):
        raise DeviceError(
            f"The scan ignores {kind} entries named {name}; try a name like {example(kind)}"
        )
    os.makedirs(path)
    return path


def remove(folder, kind, name):
    """Unplug a device. Returns the path that was removed."""
    path = entry_path(folder, kind, name)
    if not os.path.lexists(path):
        raise DeviceError(f"{kind} {name or 'pio0'} is not plugged in")
    # A link (as dev_with_agents.py makes) is removed without following it.
    if os.path.islink(path) or not os.path.isdir(path):
        os.unlink(path)
    else:
        shutil.rmtree(path)
    return path


def show(root, nodes):
    """Print what each Node's scan sees, in the Capabilities tab's terms."""
    for node in nodes:
        folder = node_folder(root, node)
        records, rev = scan(
            sys_root=os.path.join(folder, "sys"), dev_root=os.path.join(folder, "dev"),
            pi5la_bin=FAKE_PI5LA, channels=[1, 2, 4, 8], max_rate="200M",
        )
        print(f"{node}  (rev {rev})")
        print(f"  {'KIND':<15} {'NAME':<24} {'ID/DRIVER':<14} {'STATE':<20} REMOVE WITH")
        for record in records:
            detail = record["detail"]
            extra = detail.get("usb_id") or detail.get("driver") or ""
            state = "available" if record["available"] else detail.get("reason", "unavailable")
            print(f"  {record['kind']:<15} {record['name']:<24} {extra:<14} {state:<20} "
                  f"{_remove_hint(record)}")


def _remove_hint(record):
    """Return the 'kind name' to pass to remove for this record."""
    if record["kind"] == "logic_analyzer":
        return "logic_analyzer"
    if record["kind"] == "usb":
        return f"usb {record['detail'].get('usb_path', '')}"
    return f"{record['kind']} {record['name']}"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Plug and unplug simulated devices on the dev Nodes.")
    parser.add_argument("--root", help="dev run folder (default: the newest <tmp>/wiresploit-dev-*)")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="show what each dev Node detects")
    listing.add_argument("node", nargs="?", help="only this Node, for example pi-a")
    for command, text in (("add", "plug in a device"), ("remove", "unplug a device")):
        sub = commands.add_parser(command, help=text)
        sub.add_argument("node", help="dev Node, for example pi-a")
        sub.add_argument("kind", choices=KINDS)
        sub.add_argument("name", nargs="?", default="",
                         help="device name, for example hci2, ttyACM0 or 1-1.5 (none for logic_analyzer)")
        if command == "add":
            sub.add_argument("--id", dest="usb_id", help="USB VID:PID, for example 1366:0105")
            sub.add_argument("--name", dest="product", help="USB product name, for example J-Link")
    args = parser.parse_args(argv)

    root = args.root or newest_root()
    if not root or not os.path.isdir(root):
        print("No dev run folder found. Start core/backend/tools/dev_with_agents.py first.",
              file=sys.stderr)
        return 1
    try:
        if args.command == "list":
            show(root, [args.node] if args.node else list_nodes(root))
            return 0
        folder = node_folder(root, args.node)
        if args.kind != "logic_analyzer" and not args.name:
            raise DeviceError(f"Give a device name, for example: {example(args.kind)}")
        if args.command == "add":
            path = add(folder, args.kind, args.name, args.usb_id, args.product)
            print(f"Plugged in {args.kind} {args.name or 'pio0'} on {args.node}: {path}")
        else:
            path = remove(folder, args.kind, args.name)
            print(f"Unplugged {args.kind} {args.name or 'pio0'} on {args.node}: {path}")
        print("The Capabilities tab updates within a few seconds.")
        return 0
    except DeviceError as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
