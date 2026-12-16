"""Run Core with two real Node agents on this computer, for trying the UI.

No Elasticsearch, no Pi and no Fluent Bit: Core keeps DUTs, sessions and node
metadata in memory, and each Node agent (node/agent/) runs the fake pi5la
from node/agent/tests/. Orders go Core -> agent over D-33 with a shared token,
and each agent pushes its status back to Core, as on the bench.

Run (from core/backend/):
    python tools/dev_with_agents.py
Then start the frontend (core/frontend: npm run dev) and open the Nodes panel.

    Core          http://127.0.0.1:8000   (the frontend proxies /api here)
    Node agents   pi-a http://127.0.0.1:8701, pi-b http://127.0.0.1:8702
    Captures      a temporary folder, printed at start

Each agent also gets a fake sysfs and /dev tree under its captures folder
(<captures>/<name>/sys and /dev), printed at start. Capabilities are scanned
from it, so adding or removing files there shows up in the Nodes panel as
hotplug. pi-a simulates the onboard logic analyzer, eth0, wlan0, Bluetooth
(hci0 on a UART, hci1 on a USB dongle), a USB-UART cable (ttyUSB0), an
Ubertooth One, spi0 and i2c-1. pi-b has only eth0 and no /dev/pio0.
To plug or unplug devices while it runs, use tools/fake_devices.py.

Not for production: everything is lost when it stops.
"""
import asyncio
import functools
import os
import sys
import tempfile
import threading

import uvicorn
from fastapi import FastAPI

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(BACKEND))
NODE_ROOT = os.path.join(REPO, "node")
AGENT_DIR = os.path.join(NODE_ROOT, "agent")
sys.path.insert(0, BACKEND)
sys.path.insert(0, AGENT_DIR)

# Core keeps its core_id here; /data is not writable outside a container.
os.environ.setdefault("WIRESPLOIT_DATA_DIR", os.path.join(BACKEND, ".dev-data"))

import agent_api  # noqa: E402
from agent_state import NodeAgent, utc_now  # noqa: E402
from capabilities import CapabilityWatcher, scan  # noqa: E402
from capture_runner import CaptureRunner, load_args_module  # noqa: E402
from status_reporter import StatusReporter, status_url  # noqa: E402

from app.errors import register_error_handlers  # noqa: E402
from app.live_timeline.reorder_buffer import ReorderBuffer  # noqa: E402
from app.live_timeline.router import router as live_timeline_router  # noqa: E402
from app.live_timeline.service import LiveTimelineService  # noqa: E402
from app.node.client import NodeClient  # noqa: E402
from app.node.configuration_repository import InMemoryNodeConfigurationRepository  # noqa: E402
from app.node.configuration_router import router as configuration_router  # noqa: E402
from app.node.configuration_service import NodeConfigurationService  # noqa: E402
from app.node.directory import AnnouncedNodeDirectory  # noqa: E402
from app.node.service import NodeService  # noqa: E402
from app.node.pairing_store import PairingStore  # noqa: E402
from app.node.status_router import router as status_router  # noqa: E402
from app.node.unpaired import UnpairedNodes  # noqa: E402
from app.session.repository import (  # noqa: E402
    InMemoryDutRepository,
    InMemoryEventRepository,
    InMemorySessionRepository,
)
from app.session.router import router as session_router  # noqa: E402
from app.session.service import DutService, SessionService  # noqa: E402

HOST = "127.0.0.1"
CORE_PORT = 8000
AGENTS = {"pi-a": 8701, "pi-b": 8702}
TOKEN = "dev-node-token"
FAKE_PI5LA = os.path.join(AGENT_DIR, "tests", "fake_pi5la.py")


def _write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def _usb(tree, path, vid, pid, product):
    """Make a USB device folder and its /sys/bus/usb/devices link."""
    folder = os.path.join(tree, "sys", "devices", "pci0", path)
    for name, text in (("idVendor", vid), ("idProduct", pid),
                       ("bDeviceClass", "00"), ("product", product)):
        _write(os.path.join(folder, name), text + "\n")
    links = os.path.join(tree, "sys", "bus", "usb", "devices")
    os.makedirs(links, exist_ok=True)
    os.symlink(folder, os.path.join(links, os.path.basename(path)))
    return folder


def _net_class(tree, cls, name, parent=None, wireless=False, link_dir=None):
    """Make /sys/class/<cls>/<name>, a link into its parent device folder.

    link_dir puts the link elsewhere under /sys, such as bus/i2c/devices.
    """
    parent = parent or os.path.join(tree, "sys", "devices", "platform", "dev0")
    target = os.path.join(parent, cls, name)
    os.makedirs(target, exist_ok=True)
    if cls == "net":
        _write(os.path.join(target, "operstate"), "up\n")
        if wireless:
            os.makedirs(os.path.join(target, "wireless"), exist_ok=True)
    links = os.path.join(tree, "sys", link_dir or os.path.join("class", cls))
    os.makedirs(links, exist_ok=True)
    os.symlink(target, os.path.join(links, name))
    os.symlink(parent, os.path.join(target, "device"))


def _driver(tree, device, bus, name):
    """Bind a fake driver: device/driver links to /sys/bus/<bus>/drivers/<name>."""
    target = os.path.join(tree, "sys", "bus", bus, "drivers", name)
    os.makedirs(target, exist_ok=True)
    os.makedirs(device, exist_ok=True)
    os.symlink(target, os.path.join(device, "driver"))


def make_fake_tree(folder, onboard):
    """Build a fake sysfs and /dev tree in folder, laid out like the kernel's."""
    os.makedirs(os.path.join(folder, "dev"), exist_ok=True)
    if onboard:
        _write(os.path.join(folder, "dev", "pio0"))
    _net_class(folder, "net", "eth0")
    if onboard:
        _net_class(folder, "net", "wlan0", wireless=True)
        _usb(folder, "usb1/1-1.3", "1d50", "6002", "Ubertooth One")
        serial = _usb(folder, "usb1/1-1.4", "0403", "6001", "FT232R USB UART")
        _net_class(folder, "tty", "ttyUSB0", parent=os.path.join(serial, "1-1.4:1.0"))
        # The Pi's own Bluetooth, on a UART, and a USB Bluetooth dongle.
        platform = os.path.join(folder, "sys", "devices", "platform")
        uart_bt = os.path.join(platform, "serial0", "serial0-0")
        _driver(folder, uart_bt, "serial", "hci_uart_bcm")
        _net_class(folder, "bluetooth", "hci0", parent=uart_bt)
        dongle = _usb(folder, "usb1/1-1.2", "0a12", "0001", "CSR8510 A10")
        dongle_if = os.path.join(dongle, "1-1.2:1.0")
        _driver(folder, dongle_if, "usb", "btusb")
        _net_class(folder, "bluetooth", "hci1", parent=dongle_if)
        # An open connection on hci0; the scan skips it.
        _net_class(folder, "bluetooth", "hci0:256", parent=uart_bt)
        # SPI and I2C controllers on the Pi's header.
        _net_class(folder, "spi_master", "spi0", parent=os.path.join(platform, "spi0"))
        _net_class(folder, "i2c", "i2c-1", parent=os.path.join(platform, "i2c1"),
                   link_dir="bus/i2c/devices")


def start_agents(captures):
    """Start each Node agent's API and status reporter in its own thread."""
    args = load_args_module(NODE_ROOT)
    agents = []
    for name, port in AGENTS.items():
        runner = CaptureRunner(FAKE_PI5LA, args.capture_command)
        folder = os.path.join(captures, name)
        os.makedirs(folder, exist_ok=True)
        agent = NodeAgent(name, folder, runner)
        reporter = StatusReporter(
            agent.status, status_url(f"http://{HOST}:{CORE_PORT}", name), TOKEN,
            f"http://{HOST}:{port}", utc_now,
            get_capabilities=lambda agent=agent: agent.capabilities,
        )
        agent.on_change = reporter.notify
        make_fake_tree(folder, onboard=(name == "pi-a"))
        print(f"{name} fake hardware: {folder}/sys and {folder}/dev")

        def on_capabilities(records, rev, agent=agent, reporter=reporter):
            agent.set_capabilities(records, rev)
            reporter.notify()

        watcher = CapabilityWatcher(functools.partial(
            scan, sys_root=os.path.join(folder, "sys"), dev_root=os.path.join(folder, "dev"),
            pi5la_bin=FAKE_PI5LA, channels=list(args.VALID_CHANNELS),
            max_rate=f"{int(args.PIO_CLOCK_HZ / 1e6)}M", uplink_ifname="eth0",
        ), on_capabilities)
        server = uvicorn.Server(uvicorn.Config(
            agent_api.create_app(agent, TOKEN), host=HOST, port=port, log_level="warning"))
        threading.Thread(target=server.run, name=f"agent-{name}", daemon=True).start()
        watcher.scan_now()
        reporter.start()
        watcher.start()
        agents.append((agent, reporter, watcher))
    print("add or remove devices in those folders to try hotplug (rescanned every few seconds)")
    return agents


def build_core():
    # No list of Nodes: each agent announces itself with its status (D-37).
    directory = AnnouncedNodeDirectory()
    client = NodeClient(token=TOKEN)
    nodes = NodeService(directory, client)
    configs = NodeConfigurationService(
        InMemoryNodeConfigurationRepository(), directory, client, nodes)
    nodes.capture_configs = configs.capture_body

    app = FastAPI(title="Wiresploit Core (dev, in memory)")
    register_error_handlers(app)
    for router in (live_timeline_router, session_router, configuration_router, status_router):
        app.include_router(router)
    app.state.live_timeline = LiveTimelineService(ReorderBuffer(delay_ns=0))
    app.state.announced_nodes = directory
    app.state.pairing_store = PairingStore(os.path.join(tempfile.mkdtemp(prefix='core-paired-'), 'paired_nodes.json'))
    app.state.unpaired_nodes = UnpairedNodes()
    app.state.core_id = 'dev-core'
    app.state.node_service = nodes
    app.state.node_token = TOKEN
    app.state.node_configuration_service = configs
    app.state.dut_service = DutService(InMemoryDutRepository())
    app.state.session_service = SessionService(
        InMemorySessionRepository(), app.state.dut_service, nodes, InMemoryEventRepository(),
        recording=app.state.live_timeline,
    )
    app.state.live_timeline.on_events_outside_recording = (
        app.state.session_service.schedule_recount
    )

    @app.on_event("startup")
    async def started():
        await app.state.live_timeline.start()
        asyncio.get_running_loop().create_task(app.state.session_service.run_sync(5))

    return app


def main():
    captures = tempfile.mkdtemp(prefix="wiresploit-dev-")
    print(f"captures: {captures}")
    agents = start_agents(captures)
    try:
        uvicorn.run(build_core(), host=HOST, port=CORE_PORT, log_level="info",
                    timeout_graceful_shutdown=3)
    finally:
        for agent, reporter, watcher in agents:
            watcher.stop()
            reporter.stop()
            agent.shutdown()


if __name__ == "__main__":
    main()
