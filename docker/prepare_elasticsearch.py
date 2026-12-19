"""Install the event index template and ingest pipeline for the Compose stack."""

import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

from app.models.event import EVENT_INDEX


def put(path: str, document: dict) -> None:
    """Put a storage definition into the bundled Elasticsearch instance."""
    request = Request(
        os.environ["ES_URL"].rstrip("/") + path,
        data=json.dumps(document).encode(),
        headers={"Content-Type": "application/json"},
        method="PUT",
    )
    with urlopen(request, timeout=15) as response:
        if not json.load(response).get("acknowledged"):
            raise RuntimeError(f"Elasticsearch did not acknowledge {path}")


if __name__ == "__main__":
    put(
        f"/_index_template/{EVENT_INDEX}",
        {
            "index_patterns": [EVENT_INDEX],
            "template": {
                "mappings": {
                    "dynamic": "strict",
                    "properties": {
                        "timestamp": {"type": "date_nanos"},
                        "node_id": {"type": "keyword"},
                        "session_id": {"type": "keyword"},
                        "dut_id": {"type": "keyword"},
                        "event_type": {"type": "keyword"},
                        "protocol": {"type": "keyword"},
                        "duration": {"type": "long"},
                        "length_bytes": {"type": "long"},
                        "payload_hex": {"type": "wildcard"},
                        "psf": {"type": "flattened"},
                    },
                },
            },
        },
    )
    put(
        f"/_ingest/pipeline/{EVENT_INDEX}-drop-fluentbit-time",
        json.loads(Path(__file__).with_name("es-pipeline.json").read_text(encoding="utf-8")),
    )
