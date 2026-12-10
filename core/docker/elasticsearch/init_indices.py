"""Create Wiresploit's Elasticsearch indices and ingest pipeline if missing.

Run once by the `es-init` service of core/docker-compose.yml, inside the
Backend image, before Fluent Bit and the Backend start. Nothing that already
exists is changed: an existing index or pipeline is kept as it is, with its
data.

- wiresploit-event: from wiresploit-event.json next to this file. Fluent Bit
  writes it, so it must exist with its strict mapping before the first event
  (D-29). Otherwise Elasticsearch would guess the field types.
- wiresploit-dut, wiresploit-session, wiresploit-node: the Backend's own
  mappings, imported from app/models, so they are never copied.
- the ingest pipeline that drops fluentbit_time, from
  backend/tools/fluent-bit/es-pipeline.json (C-11).

Settings: ES_URL (default http://elasticsearch:9200), ES_API_KEY (optional),
ES_WAIT_S (how long to wait for Elasticsearch, default 180).
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from app.models.dut import DUT_INDEX, DUT_MAPPINGS
from app.models.node_configuration import NODE_INDEX, NODE_MAPPINGS
from app.models.session import SESSION_INDEX, SESSION_MAPPINGS

HERE = Path(__file__).resolve().parent
EVENT_INDEX_FILE = HERE / "wiresploit-event.json"
PIPELINE_FILE = Path(os.environ.get("PIPELINE_FILE", "/pipeline/es-pipeline.json"))
PIPELINE_NAME = "wiresploit-event-drop-fluentbit-time"

ES_URL = os.environ.get("ES_URL", "http://elasticsearch:9200").rstrip("/")
ES_API_KEY = os.environ.get("ES_API_KEY", "").strip()
ES_WAIT_S = float(os.environ.get("ES_WAIT_S", "180"))


def request(method: str, path: str, body: dict | None = None) -> tuple[int, str]:
    """One call to Elasticsearch: (status, response text). Never raises on 4xx/5xx."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(ES_URL + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if ES_API_KEY:
        req.add_header("Authorization", f"ApiKey {ES_API_KEY}")
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


def wait_for_elasticsearch() -> None:
    deadline = time.monotonic() + ES_WAIT_S
    while True:
        try:
            status, _ = request("GET", "/_cluster/health?wait_for_status=yellow&timeout=5s")
            if status == 200:
                return
        except OSError:
            pass
        if time.monotonic() > deadline:
            sys.exit(f"Elasticsearch at {ES_URL} not ready after {ES_WAIT_S:.0f} s")
        time.sleep(2)


def ensure_index(name: str, body: dict) -> None:
    status, _ = request("HEAD", f"/{name}")
    if status == 200:
        print(f"index {name}: exists, kept")
        return
    status, text = request("PUT", f"/{name}", body)
    if status == 200:
        print(f"index {name}: created")
    elif status == 400 and "resource_already_exists_exception" in text:
        print(f"index {name}: exists, kept")
    else:
        sys.exit(f"index {name}: create failed ({status}): {text}")


def ensure_pipeline(name: str, body: dict) -> None:
    status, _ = request("GET", f"/_ingest/pipeline/{name}")
    if status == 200:
        print(f"pipeline {name}: exists, kept")
        return
    status, text = request("PUT", f"/_ingest/pipeline/{name}", body)
    if status != 200:
        sys.exit(f"pipeline {name}: create failed ({status}): {text}")
    print(f"pipeline {name}: created")


def main() -> None:
    wait_for_elasticsearch()
    ensure_pipeline(PIPELINE_NAME, json.loads(PIPELINE_FILE.read_text()))
    ensure_index("wiresploit-event", json.loads(EVENT_INDEX_FILE.read_text()))
    ensure_index(DUT_INDEX, {"mappings": DUT_MAPPINGS})
    ensure_index(SESSION_INDEX, {"mappings": SESSION_MAPPINGS})
    ensure_index(NODE_INDEX, {"mappings": NODE_MAPPINGS})
    print("Elasticsearch ready")


if __name__ == "__main__":
    main()
