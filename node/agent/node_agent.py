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
  Empty: the host of ``FLUENT_BIT_URL`` on ``CORE_PORT`` (8000), because
  Fluent Bit runs on the Core PC. Both empty: no status is sent.
- ``NODE_TOKEN``: an override bearer token. A paired Node accepts the token
  Core gave it at pairing; ``NODE_TOKEN`` is accepted too when set.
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
        ``(app, agent, reporter, watcher)``. ``reporter`` is None when
        ``CORE_URL`` or ``NODE_TOKEN`` is empty. The caller runs
        ``watcher.scan_now()`` and ``watcher.start()``.
    """
    sys.path.insert(0, HERE)
    import agent_api
    from agent_state import NodeAgent, utc_now
    from capabilities import CapabilityWatcher, interface_for_ip, scan
    from capture_runner import CaptureRunner, load_args_module
    from pairing import PairingFile, read_node_id
    from status_reporter import StatusReporter, core_url_from, local_address, status_url

    args_module = load_args_module(config.root)
    runner = CaptureRunner(config.get_pi5la_bin(), args_module.capture_command)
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
    core_url = core_url_from(
        config.get("CORE_URL"), config.get("FLUENT_BIT_URL"), config.get("CORE_PORT")
    )
    reporter = None
    if not token:
        LOG.warning("NODE_TOKEN is not set: every order will be refused with 401")
    if core_url and token:
        reporter = StatusReporter(
            agent.status,
            status_url(core_url, agent.node_id),
            token,
            local_address(core_url, port),
            utc_now,
            get_capabilities=lambda: agent.capabilities,
        )
        agent.on_change = reporter.notify
        source = "CORE_URL" if config.get("CORE_URL") else "FLUENT_BIT_URL's host"
        LOG.info("sending status to %s (from %s)", reporter.url, source)
    else:
        LOG.warning(
            "no Core address (CORE_URL, or FLUENT_BIT_URL's host) or no NODE_TOKEN: "
            "no status is sent to Core"
        )
    uplink = None
    if core_url:
        address = urllib.parse.urlsplit(local_address(core_url, port)).hostname
        if address and not ipaddress.ip_address(address).is_loopback:
            uplink = interface_for_ip(address)
    scan_fn = functools.partial(
        scan,
        sys_root=config.get("SYS_ROOT") or "/sys",
        dev_root=config.get("DEV_ROOT") or "/dev",
        pi5la_bin=config.get_pi5la_bin(),
        channels=list(args_module.VALID_CHANNELS),
        max_rate=f"{int(args_module.PIO_CLOCK_HZ / 1e6)}M",
        uplink_ifname=uplink,
    )

    def on_capabilities(records, rev):
        agent.set_capabilities(records, rev)
        if reporter is not None:
            reporter.notify()

    watcher = CapabilityWatcher(scan_fn, on_capabilities)
    app = agent_api.create_app(agent, token, pairing_file, config.get("PAIRING_CODE"))
    return app, agent, reporter, watcher


def main(argv=None):
    """Entry point."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    node_config = _import_node_config()
    config = node_config.load_config(HERE)
    args = parse_args(argv, config)
    app, agent, reporter, watcher = build(config, args.port)
    if args.print_openapi:
        json.dump(app.openapi(), sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    import uvicorn

    watcher.scan_now()  # before the reporter, so its first send has the list
    watcher.start()
    if reporter is not None:
        reporter.start()
    try:
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    finally:
        agent.shutdown()
        watcher.stop()
        if reporter is not None:
            reporter.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
