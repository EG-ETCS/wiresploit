#!/usr/bin/env python3
"""A stand-in for Core's status endpoint, for tests and the bench.

Module: fake_core
Purpose: Accept ``PUT /api/v1/nodes/<node_id>/status`` like Core will, keep
    every status it receives, and print them, so the Node agent can be built
    and tried before Core hosts the real endpoint.
Owner: node

    python3 node/agent/fake_core.py --port 8000 --token <token>

Then set ``CORE_URL=http://<this-host>:8000`` and the same ``NODE_TOKEN`` in
the Node's node.conf. This is the legacy mode (D-37, D-39): there are no
announce or pairing routes, so an unpaired Node without ``NODE_TOKEN`` gets
404 on its announce here. To try pairing, use
core/backend/tools/dev_with_agents.py. Each status is printed as one JSON line. A status
with a wrong or missing token gets 401, like Core.

Only the standard library is used. Not installed on the Pi.
"""

import argparse
import hmac
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATUS_PATH_RE = re.compile(r"^/api/v1/nodes/([^/]+)/status$")


class FakeCore:
    """A small HTTP endpoint that records status PUTs.

    Args:
        token: The bearer token to accept.
        host: Address to listen on.
        port: Port to listen on; 0 picks a free one.
        echo: Print each status as a JSON line.
    """

    def __init__(self, token, host="127.0.0.1", port=0, echo=False):
        self.token = token
        self.echo = echo
        self.statuses = []
        self.capabilities = {}  # node_id -> the last capability list sent
        self.revs = {}  # node_id -> the capabilities_rev sent with that list
        self.answer = 204  # set to another code to make sends fail
        self._lock = threading.Lock()
        self._received = threading.Condition(self._lock)
        self.httpd = ThreadingHTTPServer((host, port), self._handler())
        self.httpd.daemon_threads = True
        self._thread = None

    @property
    def url(self):
        """Base URL to use as ``CORE_URL``."""
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}"

    def start(self):
        """Serve in a background thread."""
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        """Stop serving."""
        self.httpd.shutdown()
        self.httpd.server_close()

    def wait_for(self, count, timeout=5.0):
        """Wait until ``count`` statuses have arrived.

        Returns:
            A copy of the statuses received so far.
        """
        with self._received:
            self._received.wait_for(lambda: len(self.statuses) >= count, timeout)
            return list(self.statuses)

    def forget(self, node_id):
        """Drop the stored capability list, so the next reply says ``null``."""
        with self._lock:
            self.capabilities.pop(node_id, None)
            self.revs.pop(node_id, None)

    def _record(self, node_id, body):
        with self._received:
            if "capabilities" in body:
                self.capabilities[node_id] = body["capabilities"]
                self.revs[node_id] = body.get("capabilities_rev")
            self.statuses.append({"node_id_in_path": node_id, **body})
            self._received.notify_all()
        if self.echo:
            print(json.dumps(body), flush=True)

    def _reply(self, node_id, body):
        """Core's 200 reply: the stored rev, or None when it has no list."""
        with self._lock:
            rev = self.revs.get(node_id)
        return {
            "node_id": node_id,
            "state": body.get("state"),
            "capabilities_rev": rev,
        }

    def _handler(self):
        core = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def _answer(self, code, body=None):
                data = b"" if body is None else json.dumps(body).encode()
                self.send_response(code)
                if data:
                    self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_PUT(self):
                match = STATUS_PATH_RE.match(self.path)
                if not match:
                    self._answer(404, {"error": "not_found"})
                    return
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                auth = self.headers.get("Authorization", "")
                expected = f"Bearer {core.token}"
                if not hmac.compare_digest(auth.encode(), expected.encode()):
                    self._answer(401, {"error": "unauthorized"})
                    return
                try:
                    body = json.loads(raw)
                except ValueError:
                    self._answer(400, {"error": "invalid_json"})
                    return
                if core.answer == 204:
                    core._record(match.group(1), body)
                    self._answer(200, core._reply(match.group(1), body))
                    return
                self._answer(core.answer)

        return Handler


def main(argv=None):
    """Run a fake Core until Ctrl-C."""
    parser = argparse.ArgumentParser(
        description="A stand-in for Core's status endpoint."
    )
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--token", required=True, help="the NODE_TOKEN to accept")
    args = parser.parse_args(argv)
    core = FakeCore(args.token, args.host, args.port, echo=True)
    print(f"fake Core listening on {core.url}", file=sys.stderr)
    try:
        core.httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
