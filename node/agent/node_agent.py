#!/usr/bin/env python3
"""Run the Wiresploit Node agent.

Module: node_agent
Purpose: Load node.conf, build the state machine, the capture runner, the
    status reporter and the HTTP API, and serve the API with uvicorn.
Owner: node

    python3 <install_dir>/agent/node_agent.py
    python3 <install_dir>/agent/node_agent.py --print-openapi > openapi.json

Settings come from node.conf, then the environment, then these flags
(AGENTS.md, "Paths and settings"):

- ``CORE_URL``: Core's base URL, for example ``http://<core-host>:8000``.
  Set: the only Core the Node uses (announce, then status once paired).
  Empty: the Node finds Cores by mDNS and is paired to one of them.
- ``NODE_TOKEN``: an override bearer token. A paired Node accepts the token
  Core gave it at pairing; ``NODE_TOKEN`` is accepted too when set. With
  ``NODE_TOKEN`` and no pairing, the Node sends status to ``CORE_URL`` (or
  the host of ``FLUENT_BIT_URL`` on ``CORE_PORT``) as before (D-37).
- ``PAIRING_CODE``, ``PAIRING_FILE``: the sticker code and the pairing record.
- ``AGENT_HOST``, ``AGENT_PORT``: where the API listens (0.0.0.0:8701).
- ``NODE_NAME``, ``CAPTURES_DIR``, ``PI5LA_BIN``: as for the rest of the Node.

The agent is the only program that starts pi5la. Don't run the capture test
page's captures at the same time: both need /dev/pio0.
"""

import argparse
import functools
import ipaddress
import json
import logging
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.realpath(__file__))
LOG = logging.getLogger("node_agent")


def _import_node_config():
    """Import lib/node_config.py from the Node root above this file."""
    current = HERE
    while True:
        if os.path.isfile(os.path.join(current, "node.conf.example")):
            sys.path.insert(0, os.path.join(current, "lib"))
            import node_config

            return node_config
        parent = os.path.dirname(current)
        if parent == current:
            raise SystemExit(f"node_agent: no node.conf.example above {HERE}")
        current = parent


def parse_args(argv, config):
    """Parse the command line, with node.conf values as defaults."""
    parser = argparse.ArgumentParser(description="Wiresploit Node agent (D-33)")
    parser.add_argument(
        "--host",
        default=config.get("AGENT_HOST"),
        help="address to listen on (AGENT_HOST, default %(default)s)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(config.get("AGENT_PORT")),
        help="port to listen on (AGENT_PORT, default %(default)s)",
    )
    parser.add_argument(
        "--print-openapi",
        action="store_true",
        help="print the API description as JSON and exit",
    )
    return parser.parse_args(argv)


def build(config, port):
    """Build the agent, its API, its status reporter and capability watcher.

    Args:
        config: The loaded ``NodeConfig``.
        port: The port the API listens on, sent to Core as ``address``.

    Returns:
        ``(app, agent, reporter, watcher, led)``. The caller starts
        ``reporter.finder`` (mDNS opens a socket), runs ``watcher.scan_now()``
        and ``watcher.start()``, ``led.start()``, then ``reporter.start()``.
    """
    sys.path.insert(0, HERE)
    import agent_api
    from agent_state import NodeAgent, utc_now
    from capabilities import CapabilityWatcher, interface_for_ip, scan
    from capture_runner import CaptureRunner, load_args_module
    from core_finder import CoreFinder, fixed_core
    from decoders import CatalogCache, capability_record
    from led import LedController, make_driver
    from pairing import PairingFile, read_node_id
    from status_reporter import (
        FixedFinder,
        StatusReporter,
        core_url_from,
        local_address,
    )

    args_module = load_args_module(config.root)
    runner = CaptureRunner(config.get_pi5la_bin(), args_module.capture_command)
    # The decoders this Node's sigrok has (D-40): read once, in the capability
    # watcher's thread, and again only when sigrok-cli changes.
    catalog = CatalogCache(config.get("SIGROK_CLI") or "sigrok-cli")
    runner.get_catalog = catalog.get
    captures_dir = config.get_path("CAPTURES_DIR")
    os.makedirs(captures_dir, exist_ok=True)
    node_name = config.get("NODE_NAME")
    pairing_file = PairingFile(config.get_path("PAIRING_FILE"))
    agent = NodeAgent(
        read_node_id(fallback=node_name),
        captures_dir,
        runner,
        name=node_name,
        pairing=pairing_file.load(),
    )

    token = config.get("NODE_TOKEN")
    configured_url = config.get("CORE_URL")
    core_url = core_url_from(
        configured_url, config.get("FLUENT_BIT_URL"), config.get("CORE_PORT")
    )
    if configured_url:
        finder = FixedFinder(fixed_core(configured_url))
    else:
        finder = CoreFinder()  # started in main(), so tests open no socket
    # NODE_TOKEN with no pairing: today's behaviour (D-37).
    legacy_core = fixed_core(core_url) if token and core_url else None

    def address_for(core):
        return local_address(core.url, port)

    def revoked(refused_token):
        """Core answered 401 to ``refused_token``: forget that pairing, unless
        a newer one replaced it while the status was on its way."""
        with agent.pairing_lock:
            current = agent.pairing
            if current is None or current.token != refused_token:
                LOG.info("ignoring a 401 for a pairing that is already replaced")
                return
            pairing_file.clear()
            agent.pairing = None
        LOG.error("Core revoked the pairing: pairing record removed")
        agent.on_core_lost()  # no Core to record for: close the session

    led = LedController(
        make_driver(config.get("LED_PINS")),
        lambda: reporter.mode,
        lambda: agent.state,
    )

    reporter = StatusReporter(
        agent.status,
        finder,
        lambda: agent.pairing,
        address_for,
        utc_now,
        on_core_lost=agent.on_core_lost,
        on_led_color=led.set_color,
        on_revoked=revoked,
        get_capabilities=lambda: agent.capabilities,
        legacy_token=token if legacy_core is not None else "",
        legacy_core=legacy_core,
    )
    agent.on_change = reporter.notify
    agent.on_pairing_change = reporter.notify
    # Events go to the Fluent Bit of the Core this Node reports to, unless
    # FLUENT_BIT_URL is set by hand (environment or node.conf), which wins.
    if config.get("FLUENT_BIT_URL"):
        LOG.info("events go to FLUENT_BIT_URL from node.conf or the environment")
    else:
        runner.events_url = reporter.events_url
        LOG.info("events go to the Fluent Bit of the Core this Node is paired with")
    if configured_url:
        LOG.info("Core is fixed by CORE_URL: %s", configured_url)
    elif legacy_core is not None:
        LOG.info("NODE_TOKEN is set: legacy status to %s until paired", core_url)
    else:
        LOG.info("looking for Core by mDNS")
    uplink = None
    if core_url:
        address = urllib.parse.urlsplit(local_address(core_url, port)).hostname
        if address and not ipaddress.ip_address(address).is_loopback:
            uplink = interface_for_ip(address)
    hardware_scan = functools.partial(
        scan,
        sys_root=config.get("SYS_ROOT") or "/sys",
        dev_root=config.get("DEV_ROOT") or "/dev",
        pi5la_bin=config.get_pi5la_bin(),
        channels=list(args_module.VALID_CHANNELS),
        max_rate=f"{int(args_module.PIO_CLOCK_HZ / 1e6)}M",
        uplink_ifname=uplink,
    )

    def scan_fn():
        return hardware_scan(extra=[capability_record(catalog.get())])

    def on_capabilities(records, rev):
        agent.set_capabilities(records, rev)
        reporter.notify()

    watcher = CapabilityWatcher(scan_fn, on_capabilities)
    app = agent_api.create_app(
        agent,
        token,
        pairing_file,
        config.get("PAIRING_CODE"),
        identify=lambda color, seconds: led.identify(color, seconds),
    )
    return app, agent, reporter, watcher, led


def main(argv=None):
    """Entry point."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    node_config = _import_node_config()
    config = node_config.load_config(HERE)
    args = parse_args(argv, config)
    app, agent, reporter, watcher, led = build(config, args.port)
    if args.print_openapi:
        json.dump(app.openapi(), sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    import uvicorn

    watcher.scan_now()  # before the reporter, so its first send has the list
    watcher.start()
    led.start()
    reporter.finder.start()
    reporter.start()
    try:
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    finally:
        agent.shutdown()
        watcher.stop()
        reporter.stop()
        reporter.finder.stop()
        led.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
