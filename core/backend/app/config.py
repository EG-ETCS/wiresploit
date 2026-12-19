"""Settings for the session and DUT services, read once from the environment.

ES_URL            Elasticsearch base URL           (default http://localhost:9200)
ES_API_KEY        Elasticsearch API key, the "encoded" value Elasticsearch shows
                  when the key is created (ES_API is accepted too). Used instead
                  of ES_USER / ES_PASS when set.
ES_USER, ES_PASS  Elasticsearch basic-auth login   (optional, same names Fluent Bit uses)
WIRESPLOIT_NODES  Optional. Nodes announce themselves with their status (D-37);
                  list here only a Node that cannot reach Core:
                  "pi-a=http://<pi-host>:8701,pi-b=http://<pi-host>:8701"
WIRESPLOIT_NODE_TOKEN  Bearer token shared with every Node agent (D-33): sent
                  with every order, and required on every status report.
                  Empty: orders are refused by the Nodes and reports with 401.
NODE_TIMEOUT_S    How long the Core waits for one node to answer (default 5)
WIRESPLOIT_DATA_DIR  Folder for Core's own files, such as core_id (default /data)
WIRESPLOIT_EXPORT_DIR  Folder where each counted session is written as files
                  (session.json, events.ndjson, SHA256SUMS), one subfolder per
                  session (default <WIRESPLOIT_DATA_DIR>/sessions)
WIRESPLOIT_MDNS   "on" (default) advertises Core by mDNS; "off" does not
WIRESPLOIT_MDNS_INTERFACES  Optional, comma separated interface names (eth0,wlan0):
                  advertise only their addresses. Default: every interface
                  except loopback and docker, br-, veth and virbr ones
WIRESPLOIT_EVENTS_PORT  Fluent Bit HTTP input port Nodes send events to
                  (default 9880)
WIRESPLOIT_API_PORT  Port Core's API listens on, advertised by mDNS (default 8000)
SESSION_SYNC_S    How often the Core sends the saved session to nodes that do
                  not have it yet, e.g. a node that connected later (default 5)
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# The protection circuit and level shifter accept DUT logic voltages in this
# range. Every voltage check (API, Session Service, UI) reads these values.
VOLTAGE_MIN_V = 1.8
VOLTAGE_MAX_V = 5.0
VOLTAGE_STEP_V = 0.1


@dataclass(frozen=True, slots=True)
class Settings:
    es_url: str
    es_api_key: str | None
    es_user: str | None
    es_pass: str | None
    nodes: str
    node_token: str | None
    node_timeout_s: float
    session_sync_s: float
    data_dir: Path
    mdns: bool
    events_port: int
    api_port: int
    mdns_interfaces: tuple[str, ...] = ()
    export_dir: Path = Path("/data/sessions")


def _mdns_setting(value: str) -> bool:
    value = value.strip().lower()
    if value not in ("on", "off"):
        raise ValueError(f"WIRESPLOIT_MDNS must be 'on' or 'off', got {value!r}")
    return value == "on"


def load_settings() -> Settings:
    data_dir = Path(os.environ.get("WIRESPLOIT_DATA_DIR", "/data"))
    return Settings(
        es_url=os.environ.get("ES_URL", "http://localhost:9200").rstrip("/"),
        es_api_key=(os.environ.get("ES_API_KEY") or os.environ.get("ES_API") or "").strip() or None,
        es_user=os.environ.get("ES_USER") or None,
        es_pass=os.environ.get("ES_PASS") or None,
        nodes=os.environ.get("WIRESPLOIT_NODES", ""),
        node_token=os.environ.get("WIRESPLOIT_NODE_TOKEN", "").strip() or None,
        node_timeout_s=float(os.environ.get("NODE_TIMEOUT_S", "5")),
        session_sync_s=float(os.environ.get("SESSION_SYNC_S", "5")),
        data_dir=data_dir,
        mdns=_mdns_setting(os.environ.get("WIRESPLOIT_MDNS", "on")),
        events_port=int(os.environ.get("WIRESPLOIT_EVENTS_PORT", "9880")),
        api_port=int(os.environ.get("WIRESPLOIT_API_PORT", "8000")),
        mdns_interfaces=tuple(
            name.strip()
            for name in os.environ.get("WIRESPLOIT_MDNS_INTERFACES", "").split(",")
            if name.strip()
        ),
        export_dir=Path(os.environ.get("WIRESPLOIT_EXPORT_DIR") or data_dir / "sessions"),
    )
