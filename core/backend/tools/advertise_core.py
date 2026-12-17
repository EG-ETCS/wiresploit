#!/usr/bin/env python3
"""Advertise the Dockerised Core on the lab network by mDNS (C-24).

The Backend container sits on Docker's own network, so its mDNS packets never
reach the lab. The host can announce Core instead: Core's API port (8000) and
event port (9880) are published on the host, so the host's own address is the
right one. How the host announces depends on its operating system:

- Linux: writes ``/etc/avahi/services/wiresploit-core.service``; the host's
  avahi-daemon announces Core. Needs avahi-daemon and sudo.
- macOS: writes a launchd agent that runs ``dns-sd -R`` at every login, and
  starts it now. Uses the Mac's built-in mDNSResponder; no sudo.
- Windows: adds a script to the Startup folder that runs this file with
  ``--run`` at every login, and starts it now. Needs Python with
  ``pip install zeroconf ifaddr``; no administrator rights.

Run it from anywhere, while the stack is up (``docker compose up -d``)::

    python core/backend/tools/advertise_core.py            # set up advertising
    python core/backend/tools/advertise_core.py --remove   # stop advertising
    python core/backend/tools/advertise_core.py --status   # is Core advertised?
    python core/backend/tools/advertise_core.py --run      # advertise until Ctrl+C

It reads Core's ``core_id`` from the running Backend (the ``core-data``
volume, so it stays the same across rebuilds). Run it again only after that
volume is deleted. ``--run`` works on any system with zeroconf installed, for
a host where the set-up above does not apply.
"""

from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from xml.sax.saxutils import escape

SERVICE_TYPE = "_wiresploit-core._tcp"
API_VERSION = "v1"
BACKEND_SERVICE = "live-timeline-backend"
REPO_ROOT = Path(__file__).resolve().parents[3]
CORE_ID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)

AVAHI_FILE = Path("/etc/avahi/services/wiresploit-core.service")
LAUNCHD_LABEL = "org.wiresploit.core-advertiser"
WINDOWS_STARTUP_NAME = "wiresploit-core-advertiser.cmd"

# Interfaces a Node on the LAN cannot reach: loopback, container and VM
# bridges, VPNs. Matched against the start of the name, case-insensitive;
# Windows names (vEthernet, VirtualBox, Loopback) are ifaddr's nice_name.
LOOPBACK_NAME = re.compile(r"^lo\d*$", re.IGNORECASE)
VIRTUAL_PREFIXES = (
    "docker",
    "br-",
    "veth",
    "virbr",
    "vboxnet",
    "vmnet",
    "utun",
    "bridge",
    "awdl",
    "llw",
    "vethernet",
    "virtualbox",
    "vmware",
    "hyper-v",
    "loopback",
    "wsl",
    "tailscale",
    "zt",
)


class AdvertiseError(Exception):
    """A step failed in a way the user can fix; the message says how."""


# --- Values every platform needs ------------------------------------------------


def ports() -> tuple[int, int]:
    """Core's API and event-ingest ports, as published on the host."""
    api = int(os.environ.get("WIRESPLOIT_API_PORT", "8000"))
    events = int(os.environ.get("WIRESPLOIT_INGEST_PORT", "9880"))
    return api, events


def instance_name(core_id: str) -> str:
    """The service instance name; the same on every platform."""
    return f"Wiresploit Core {core_id[:8]}"


def txt_records(core_id: str, events_port: int) -> dict[str, str]:
    """The TXT record a Node reads (D-39)."""
    return {"core_id": core_id, "api": API_VERSION, "events": str(events_port)}


def read_core_id(runner=subprocess.run) -> str:
    """Read ``core_id`` from the running Backend container."""
    if shutil.which("docker") is None:
        raise AdvertiseError(
            "docker is not on the PATH. Install Docker and start Core first."
        )
    result = runner(
        ["docker", "compose", "exec", "-T", BACKEND_SERVICE, "cat", "/data/core_id"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    core_id = (result.stdout or "").strip()
    if result.returncode != 0 or not CORE_ID_PATTERN.match(core_id):
        raise AdvertiseError(
            f"Could not read core_id from the {BACKEND_SERVICE} container.\n"
            "Start the stack first: docker compose up -d (in the repo root)."
        )
    return core_id


def confirm(question: str) -> bool:
    """Ask a yes or no question on the terminal; the default is no."""
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


# --- Linux: avahi ----------------------------------------------------------------


def avahi_service_xml(core_id: str, api_port: int, events_port: int) -> str:
    """The avahi service file. avahi fills in %h with the host name."""
    records = "\n".join(
        f"    <txt-record>{escape(k)}={escape(v)}</txt-record>"
        for k, v in txt_records(core_id, events_port).items()
    )
    return (
        "<?xml version=\"1.0\" standalone='no'?>\n"
        '<!DOCTYPE service-group SYSTEM "avahi-service.dtd">\n'
        "<!-- Written by core/backend/tools/advertise_core.py (run it with remove to delete). -->\n"
        "<service-group>\n"
        f'  <name replace-wildcards="yes">{escape(instance_name(core_id))} on %h</name>\n'
        "  <service>\n"
        f"    <type>{SERVICE_TYPE}</type>\n"
        f"    <port>{api_port}</port>\n"
        f"{records}\n"
        "  </service>\n"
        "</service-group>\n"
    )


def sudo_prefix() -> list[str]:
    """``sudo`` unless this already runs as root."""
    return [] if os.geteuid() == 0 else ["sudo"]


def linux_install(core_id: str, api_port: int, events_port: int) -> None:
    if shutil.which("avahi-daemon") is None:
        raise AdvertiseError(
            "avahi-daemon is not installed: sudo apt install avahi-daemon avahi-utils\n"
            "Or advertise without avahi: python core/backend/tools/advertise_core.py --run"
        )
    if (
        subprocess.run(
            ["systemctl", "is-active", "--quiet", "avahi-daemon"], check=False
        ).returncode
        != 0
    ):
        raise AdvertiseError(
            "avahi-daemon is not running: sudo systemctl enable --now avahi-daemon"
        )
    xml = avahi_service_xml(core_id, api_port, events_port)
    if AVAHI_FILE.exists() and AVAHI_FILE.read_text() == xml:
        print(f"Core is already advertised with core_id {core_id}.")
    else:
        print(
            f"Writing {AVAHI_FILE} (core_id {core_id}, port {api_port}). sudo may ask for your password."
        )
        subprocess.run(
            [*sudo_prefix(), "tee", str(AVAHI_FILE)],
            input=xml,
            text=True,
            stdout=subprocess.DEVNULL,
            check=True,
        )
    linux_wait_until_seen(core_id)


def linux_wait_until_seen(core_id: str) -> None:
    if shutil.which("avahi-browse") is None:
        print("Written. Install avahi-utils to check it with avahi-browse.")
        return
    # avahi needs a few seconds to load the file and answer on every interface.
    for _ in range(5):
        time.sleep(2)
        if f"core_id={core_id}" in linux_browse():
            print("Core is advertised by mDNS. Nodes without CORE_URL will find it.")
            print(
                "avahi-browse also lists docker and lo entries: they are this PC's view"
            )
            print("of itself and are not sent to the lab.")
            return
    raise AdvertiseError(
        "The file is written, but avahi-browse does not show Core yet.\n"
        "Check: journalctl -u avahi-daemon --since '5 min ago'"
    )


def linux_browse() -> str:
    try:
        return subprocess.run(
            ["avahi-browse", "-rtp", SERVICE_TYPE],
            check=False,
            capture_output=True,
            text=True,
            timeout=8,
        ).stdout
    except subprocess.TimeoutExpired as exc:
        return (
            exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        )


def linux_remove() -> None:
    if not AVAHI_FILE.exists():
        print(f"Core is not advertised ({AVAHI_FILE} does not exist).")
        return
    if not confirm(f"Remove {AVAHI_FILE} and stop advertising Core?"):
        print("Nothing changed.")
        return
    subprocess.run([*sudo_prefix(), "rm", "--", str(AVAHI_FILE)], check=True)
    print("Core is no longer advertised.")


def linux_status() -> bool:
    return AVAHI_FILE.exists() and "core_id=" in linux_browse()


# --- macOS: launchd and dns-sd ----------------------------------------------------


def dns_sd_command(core_id: str, api_port: int, events_port: int) -> list[str]:
    """The ``dns-sd -R`` command that registers Core until it is stopped."""
    txt = [f"{k}={v}" for k, v in txt_records(core_id, events_port).items()]
    return [
        "/usr/bin/dns-sd",
        "-R",
        instance_name(core_id),
        SERVICE_TYPE,
        "local",
        str(api_port),
        *txt,
    ]


def launchd_plist(command: list[str]) -> str:
    """A launchd agent that runs ``command`` at login and restarts it if it exits."""
    args = "\n".join(f"        <string>{escape(a)}</string>" for a in command)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        "<!-- Written by core/backend/tools/advertise_core.py (run it with remove to delete). -->\n"
        '<plist version="1.0">\n'
        "<dict>\n"
        f"    <key>Label</key>\n    <string>{LAUNCHD_LABEL}</string>\n"
        "    <key>ProgramArguments</key>\n    <array>\n"
        f"{args}\n"
        "    </array>\n"
        "    <key>RunAtLoad</key>\n    <true/>\n"
        "    <key>KeepAlive</key>\n    <true/>\n"
        "    <key>StandardOutPath</key>\n    <string>/dev/null</string>\n"
        "    <key>StandardErrorPath</key>\n    <string>/dev/null</string>\n"
        "</dict>\n"
        "</plist>\n"
    )


def launchd_plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"


def launchd_domain() -> str:
    return f"gui/{os.getuid()}"


def mac_install(core_id: str, api_port: int, events_port: int) -> None:
    path = launchd_plist_path()
    plist = launchd_plist(dns_sd_command(core_id, api_port, events_port))
    if path.exists() and path.read_text() == plist and mac_loaded():
        print(f"Core is already advertised with core_id {core_id}.")
    else:
        if mac_loaded():
            subprocess.run(
                ["launchctl", "bootout", f"{launchd_domain()}/{LAUNCHD_LABEL}"],
                check=False,
                capture_output=True,
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(plist)
        print(f"Wrote {path} (core_id {core_id}, port {api_port}).")
        subprocess.run(
            ["launchctl", "bootstrap", launchd_domain(), str(path)], check=True
        )
    for _ in range(5):
        time.sleep(1)
        if core_id in mac_lookup(core_id):
            print("Core is advertised by mDNS, now and after every login.")
            print("Nodes without CORE_URL will find it. Allow incoming connections to")
            print(
                f"Docker on ports {api_port} and {events_port} if the macOS firewall is on."
            )
            return
    raise AdvertiseError(
        "The launchd agent is loaded, but dns-sd does not show Core yet.\n"
        f"Check: launchctl print {launchd_domain()}/{LAUNCHD_LABEL}"
    )


def mac_loaded() -> bool:
    return (
        subprocess.run(
            ["launchctl", "print", f"{launchd_domain()}/{LAUNCHD_LABEL}"],
            check=False,
            capture_output=True,
        ).returncode
        == 0
    )


def mac_lookup(core_id: str) -> str:
    """Resolve our instance with ``dns-sd -L``; it never exits by itself."""
    try:
        return subprocess.run(
            ["dns-sd", "-L", instance_name(core_id), SERVICE_TYPE, "local"],
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        ).stdout
    except subprocess.TimeoutExpired as exc:
        return (
            exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        )


def mac_remove() -> None:
    path = launchd_plist_path()
    if not path.exists() and not mac_loaded():
        print("Core is not advertised (no launchd agent).")
        return
    if not confirm(f"Remove {path} and stop advertising Core?"):
        print("Nothing changed.")
        return
    subprocess.run(
        ["launchctl", "bootout", f"{launchd_domain()}/{LAUNCHD_LABEL}"],
        check=False,
        capture_output=True,
    )
    path.unlink(missing_ok=True)
    print("Core is no longer advertised.")


def mac_status() -> bool:
    return mac_loaded()


# --- Windows: Startup folder and zeroconf ------------------------------------------


def windows_state_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Wiresploit"


def windows_startup_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return (
        Path(base)
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / "Startup"
        / WINDOWS_STARTUP_NAME
    )


def windowless_python() -> str:
    """pythonw.exe next to this Python, so no console window stays open."""
    candidate = Path(sys.executable).with_name("pythonw.exe")
    return str(candidate) if candidate.exists() else sys.executable


def run_command(
    core_id: str, api_port: int, events_port: int, python: str
) -> list[str]:
    return [
        python,
        str(Path(__file__).resolve()),
        "--run",
        "--core-id",
        core_id,
        "--api-port",
        str(api_port),
        "--events-port",
        str(events_port),
    ]


def windows_startup_script(command: list[str]) -> str:
    quoted = " ".join(f'"{part}"' for part in command)
    return (
        "@echo off\r\n"
        "rem Written by core/backend/tools/advertise_core.py (run it with remove to delete).\r\n"
        f'start "" {quoted}\r\n'
    )


def require_zeroconf() -> None:
    try:
        import ifaddr  # noqa: F401
        import zeroconf  # noqa: F401
    except ImportError as exc:
        raise AdvertiseError(
            f"This needs the zeroconf package for {sys.executable}:\n"
            f"    {sys.executable} -m pip install zeroconf ifaddr"
        ) from exc


def windows_install(core_id: str, api_port: int, events_port: int) -> None:
    require_zeroconf()
    windows_stop_running()
    command = run_command(core_id, api_port, events_port, windowless_python())
    path = windows_startup_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(windows_startup_script(command))
    print(f"Wrote {path} (core_id {core_id}, port {api_port}).")
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
    )
    subprocess.Popen(
        command,
        creationflags=flags,
        close_fds=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(10):
        time.sleep(1)
        if windows_running_pid():
            print("Core is advertised by mDNS, now and after every login.")
            print("If Windows asks, allow Python on private networks (mDNS, UDP 5353),")
            print(f"and allow Docker on ports {api_port} and {events_port}.")
            print(f"Log: {windows_state_dir() / 'advertiser.log'}")
            return
    raise AdvertiseError(
        "The advertiser did not start. Run it in a console to see why:\n"
        f"    {' '.join(run_command(core_id, api_port, events_port, sys.executable))}"
    )


def windows_running_pid() -> int | None:
    pid_file = windows_state_dir() / "advertiser.pid"
    try:
        pid = int(pid_file.read_text().strip())
    except (OSError, ValueError):
        return None
    result = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
        check=False,
        capture_output=True,
        text=True,
    )
    return pid if str(pid) in result.stdout else None


def windows_stop_running() -> None:
    pid = windows_running_pid()
    if pid:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/F"], check=False, capture_output=True
        )
    (windows_state_dir() / "advertiser.pid").unlink(missing_ok=True)


def windows_remove() -> None:
    path = windows_startup_path()
    if not path.exists() and not windows_running_pid():
        print("Core is not advertised (no Startup entry, no advertiser running).")
        return
    if not confirm(f"Remove {path} and stop advertising Core?"):
        print("Nothing changed.")
        return
    windows_stop_running()
    path.unlink(missing_ok=True)
    print("Core is no longer advertised.")


def windows_status() -> bool:
    return windows_running_pid() is not None


# --- Any platform: advertise from this process with zeroconf ---------------------------


def is_virtual(name: str) -> bool:
    return bool(LOOPBACK_NAME.match(name)) or name.lower().startswith(VIRTUAL_PREFIXES)


def lan_addresses(adapters) -> list[str]:
    """IPv4 addresses of the real interfaces; loopback and link-local left out."""
    addresses = []
    for adapter in adapters:
        names = (adapter.name, getattr(adapter, "nice_name", "") or "")
        if any(n and is_virtual(n) for n in names):
            continue
        for ip in adapter.ips:
            if ip.is_IPv4 and not ip.ip.startswith(("127.", "169.254.")):
                addresses.append(ip.ip)
    return addresses


def run_forever(core_id: str, api_port: int, events_port: int) -> None:
    """Register Core with zeroconf and keep it registered until stopped."""
    require_zeroconf()
    import ifaddr
    from zeroconf import ServiceInfo, Zeroconf

    addresses = lan_addresses(ifaddr.get_adapters())
    if not addresses:
        raise AdvertiseError("No LAN address found. Connect to the lab network first.")
    short = core_id[:8]
    info = ServiceInfo(
        f"{SERVICE_TYPE}.local.",
        f"{instance_name(core_id)}.{SERVICE_TYPE}.local.",
        port=api_port,
        properties=txt_records(core_id, events_port),
        server=f"wiresploit-core-{short}.local.",
        parsed_addresses=addresses,
    )
    state = windows_state_dir() if platform.system() == "Windows" else None
    if state:
        state.mkdir(parents=True, exist_ok=True)
        (state / "advertiser.pid").write_text(str(os.getpid()))
        if sys.stdout is None:  # pythonw.exe has no console: write a log instead
            log = open(state / "advertiser.log", "a", buffering=1)  # noqa: SIM115
            sys.stdout = sys.stderr = log
    zc = Zeroconf()
    stop = False

    def on_signal(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    try:
        zc.register_service(info)
        print(
            f"{time.strftime('%Y-%m-%d %H:%M:%S')} advertising Core {core_id} on "
            f"{', '.join(addresses)} port {api_port}. Ctrl+C stops it.",
            flush=True,
        )
        while not stop:
            time.sleep(1)
    finally:
        zc.unregister_service(info)
        zc.close()
        if state:
            (state / "advertiser.pid").unlink(missing_ok=True)


# --- Command line ------------------------------------------------------------------------


PLATFORMS = {
    "Linux": (linux_install, linux_remove, linux_status),
    "Darwin": (mac_install, mac_remove, mac_status),
    "Windows": (windows_install, windows_remove, windows_status),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Advertise the Dockerised Core by mDNS (C-24)."
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--remove", action="store_true", help="stop advertising Core")
    group.add_argument(
        "--status", action="store_true", help="say whether Core is advertised"
    )
    group.add_argument(
        "--run",
        action="store_true",
        help="advertise from this process with zeroconf until stopped",
    )
    parser.add_argument(
        "--core-id", help="use this core_id instead of reading it from Docker"
    )
    parser.add_argument("--api-port", type=int)
    parser.add_argument("--events-port", type=int)
    args = parser.parse_args(argv)

    system = platform.system()
    api_port, events_port = ports()
    api_port = args.api_port or api_port
    events_port = args.events_port or events_port
    try:
        if args.core_id is not None and not CORE_ID_PATTERN.match(args.core_id):
            raise AdvertiseError(f"Not a core_id: {args.core_id}")
        if args.run:
            run_forever(args.core_id or read_core_id(), api_port, events_port)
            return 0
        if system not in PLATFORMS:
            raise AdvertiseError(
                f"{system} is not supported. Use --run to advertise from this process."
            )
        install, remove, status = PLATFORMS[system]
        if args.remove:
            remove()
        elif args.status:
            advertised = status()
            print("Core is advertised." if advertised else "Core is not advertised.")
            return 0 if advertised else 1
        else:
            install(args.core_id or read_core_id(), api_port, events_port)
    except AdvertiseError as exc:
        print(exc, file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        print(f"Failed: {' '.join(map(str, exc.cmd))}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
