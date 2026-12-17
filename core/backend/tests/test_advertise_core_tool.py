"""Tests for tools/advertise_core.py: the files and commands it builds per OS."""

import importlib.util
import plistlib
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tools" / "advertise_core.py"
spec = importlib.util.spec_from_file_location("advertise_core", TOOL)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

CORE_ID = "0b9c1c1e-5f0a-4f55-9d57-0a1b2c3d4e5f"


def test_txt_records_match_what_a_node_reads():
    assert tool.txt_records(CORE_ID, 9880) == {
        "core_id": CORE_ID,
        "api": "v1",
        "events": "9880",
    }


def test_avahi_file_is_valid_xml_with_the_service():
    xml = tool.avahi_service_xml(CORE_ID, 8000, 9880)
    root = ET.fromstring(xml.split("\n", 2)[2])  # skip the declaration and doctype
    service = root.find("service")
    assert service.findtext("type") == "_wiresploit-core._tcp"
    assert service.findtext("port") == "8000"
    assert [t.text for t in service.findall("txt-record")] == [
        f"core_id={CORE_ID}",
        "api=v1",
        "events=9880",
    ]
    # avahi rejects a comment that contains a double hyphen.
    comment = xml.split("<!--", 1)[1].split("-->", 1)[0]
    assert "--" not in comment


def test_dns_sd_command_registers_the_same_record():
    assert tool.dns_sd_command(CORE_ID, 8000, 9880) == [
        "/usr/bin/dns-sd",
        "-R",
        "Wiresploit Core 0b9c1c1e",
        "_wiresploit-core._tcp",
        "local",
        "8000",
        f"core_id={CORE_ID}",
        "api=v1",
        "events=9880",
    ]


def test_launchd_plist_runs_dns_sd_at_login_and_keeps_it_alive():
    command = tool.dns_sd_command(CORE_ID, 8000, 9880)
    plist = plistlib.loads(tool.launchd_plist(command).encode())
    assert plist["Label"] == tool.LAUNCHD_LABEL
    assert plist["ProgramArguments"] == command
    assert plist["RunAtLoad"] is True
    assert plist["KeepAlive"] is True


def test_windows_startup_script_runs_this_tool_with_the_core_id():
    command = tool.run_command(CORE_ID, 8000, 9880, r"C:\Python\pythonw.exe")
    script = tool.windows_startup_script(command)
    assert script.startswith("@echo off\r\n")
    assert f'"--core-id" "{CORE_ID}"' in script
    assert str(TOOL) in script


def adapter(name, *ips, nice_name=None):
    return SimpleNamespace(
        name=name,
        nice_name=nice_name or name,
        ips=[SimpleNamespace(ip=ip, is_IPv4=isinstance(ip, str)) for ip in ips],
    )


def test_lan_addresses_skip_loopback_virtual_and_link_local():
    adapters = [
        adapter("lo", "127.0.0.1"),
        adapter("lo0", "127.0.0.1"),
        adapter("docker0", "172.17.0.1"),
        adapter("br-1a2b", "172.18.0.1"),
        adapter("{GUID-1}", "172.20.0.1", nice_name="vEthernet (WSL)"),
        adapter("{GUID-2}", "169.254.3.4", nice_name="Ethernet 2"),
        adapter("wlp2s0", "192.168.1.9", ("fe80::1", 0, 2)),
        adapter("{GUID-3}", "10.0.0.5", nice_name="Local Area Connection"),
    ]
    assert tool.lan_addresses(adapters) == ["192.168.1.9", "10.0.0.5"]


def test_read_core_id_rejects_output_that_is_not_a_core_id(monkeypatch):
    monkeypatch.setattr(tool.shutil, "which", lambda _: "/usr/bin/docker")
    bad = lambda *a, **k: SimpleNamespace(
        returncode=0, stdout="no such service\n"
    )
    with pytest.raises(tool.AdvertiseError):
        tool.read_core_id(runner=bad)
    good = lambda *a, **k: SimpleNamespace(
        returncode=0, stdout=CORE_ID + "\n"
    )
    assert tool.read_core_id(runner=good) == CORE_ID


def test_main_rejects_a_bad_core_id(capsys):
    assert tool.main(["--run", "--core-id", "nope"]) == 1
    assert "Not a core_id" in capsys.readouterr().err


def test_main_refuses_an_unknown_platform(monkeypatch, capsys):
    monkeypatch.setattr(tool.platform, "system", lambda: "Plan9")
    assert tool.main(["--core-id", CORE_ID]) == 1
    assert "--run" in capsys.readouterr().err
