"""Send the Node's status to Core.

Module: status_reporter
Purpose: A thread that sends ``PUT <CORE_URL>/api/v1/nodes/<node_id>/status``
    at start, on every state change and every 5 s, and retries with backoff.
Owner: node

Core marks a Node Unreachable after 15 s without a status (3 missed). Every
send carries the whole current status, so a lost one never leaves Core wrong
for more than 5 s and a repeated one does no harm (D-33).

``reason`` says why a status was sent:

- ``start``: the agent started, or the first send that works after a failure.
- ``change``: the state, Capture or an action changed.
- ``heartbeat``: the 5 s timer.

A failed send is retried after 1, 2, 4 ... 30 s. A 401 means Core revoked the
token: the reporter logs it and stops sending.

Capabilities: the status body always carries ``capabilities_rev``. The whole
capability list rides along only on the first send after a start or failure
(``reason: start``) and whenever Core's last acknowledged rev differs from the
current one. Core's 2xx reply holds the rev it stored; the reporter keeps it
as ``acked_rev``. A failed send leaves ``acked_rev`` unchanged. A reply with no
``capabilities_rev`` (an older Core) sets ``acked_rev`` to None, so the list is
then sent every time, which is harmless.

Only the standard library is used, so the reporter adds no dependency.
"""

import json
import logging
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request

HEARTBEAT_S = 5.0
BACKOFF_FIRST_S = 1.0
BACKOFF_MAX_S = 30.0
SEND_TIMEOUT_S = 3.0

LOG = logging.getLogger("node_agent.status")


def core_url_from(core_url, fluent_bit_url, core_port):
    """Return Core's base URL: ``CORE_URL``, or Fluent Bit's host.

    Fluent Bit runs on the Core PC, so when ``CORE_URL`` is empty the agent
    sends its status to the host of ``FLUENT_BIT_URL`` on ``CORE_PORT``, with
    the same scheme. One address in node.conf then serves both.

    Args:
        core_url: ``CORE_URL``. Wins when set.
        fluent_bit_url: ``FLUENT_BIT_URL``, for example
            ``http://<core-host>:9880/``.
        core_port: ``CORE_PORT``, the port of Core's control API.

    Returns:
        The base URL, for example ``http://<core-host>:8000``, or ``""`` when
        neither setting gives a host.
    """
    if core_url:
        return core_url.rstrip("/")
    if not fluent_bit_url:
        return ""
    try:
        parts = urllib.parse.urlsplit(fluent_bit_url)
        host = parts.hostname
        port = int(core_port)
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not host:
        return ""
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    return f"{parts.scheme}://{host}:{port}"


def status_url(core_url, node_id):
    """Return Core's status URL for this Node.

    Args:
        core_url: ``CORE_URL``, for example ``http://<core-host>:8000``.
        node_id: This Node's name.
    """
    return "{}/api/v1/nodes/{}/status".format(
        core_url.rstrip("/"),
        urllib.parse.quote(node_id, safe=""),
    )


def local_address(core_url, port):
    """Return the URL Core should send orders to: this Node's address on the
    network that reaches Core.

    Opening a UDP socket towards Core sends no packet; it only makes the
    kernel pick the outgoing interface.

    Args:
        core_url: ``CORE_URL``.
        port: The port the Node agent listens on.
    """
    host = urllib.parse.urlsplit(core_url).hostname or "127.0.0.1"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect((host, 9))
            ip = probe.getsockname()[0]
    except OSError:
        ip = "127.0.0.1"
    return f"http://{ip}:{port}"


def http_put_json(url, body, token, timeout=SEND_TIMEOUT_S):
    """PUT a JSON body with the bearer token.

    Returns:
        ``(status, body)``: the response status code and the parsed JSON
        reply, or ``{}`` when the reply is empty or not a JSON object. HTTP
        errors return their code; network errors raise ``OSError``.
    """
    data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method="PUT",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, _json_object(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, {}


def _json_object(raw):
    """Parse a reply body to a dict; ``{}`` when empty or not a JSON object."""
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


class StatusReporter:
    """Sends the status in a background thread.

    Args:
        get_status: Returns the status body without ``address``, ``sent_at``
            and ``reason`` (``NodeAgent.status``).
        url: Core's status URL (``status_url``).
        token: ``NODE_TOKEN``.
        address: Where Core sends its orders (``local_address``).
        clock: Returns the current UTC time string (``agent_state.utc_now``).
        send: ``send(url, body, token) -> (status, body)``;
            ``http_put_json`` by default.
        heartbeat_s: Seconds between heartbeats.
        backoff_max_s: Longest wait between retries.
        get_capabilities: Returns the capability record list
            (``lambda: agent.capabilities``). Sent when Core lacks the rev.
    """

    def __init__(
        self,
        get_status,
        url,
        token,
        address,
        clock,
        send=http_put_json,
        heartbeat_s=HEARTBEAT_S,
        backoff_first_s=BACKOFF_FIRST_S,
        backoff_max_s=BACKOFF_MAX_S,
        get_capabilities=None,
    ):
        self.get_status = get_status
        self.url = url
        self.token = token
        self.address = address
        self.clock = clock
        self.send = send
        self.heartbeat_s = heartbeat_s
        self.backoff_first_s = backoff_first_s
        self.backoff_max_s = backoff_max_s
        self.get_capabilities = get_capabilities
        self.acked_rev = None
        self.revoked = False
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._changed = False
        self._lock = threading.Lock()
        self._thread = None

    def start(self):
        """Start the thread. The first status goes out at once."""
        self._thread = threading.Thread(
            target=self._run, name="status-reporter", daemon=True
        )
        self._thread.start()

    def notify(self):
        """Ask for a status now, with ``reason: change``."""
        with self._lock:
            self._changed = True
        self._wake.set()

    def stop(self, timeout=5.0):
        """Stop the thread and wait for it."""
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def build(self, reason):
        """Return the full status body for one send.

        The capability list is added on ``start``, and when the current rev
        differs from ``acked_rev``, but only once the rev is known. Before the
        first scan the rev is None and no list is sent, so Core treats the
        capabilities as unknown.
        """
        body = dict(self.get_status())
        body["address"] = self.address
        body["sent_at"] = self.clock()
        body["reason"] = reason
        rev = body.get("capabilities_rev")
        if self.get_capabilities is not None and rev is not None and (
            reason == "start" or rev != self.acked_rev
        ):
            body["capabilities"] = self.get_capabilities()
        return body

    def send_once(self, reason):
        """Send one status.

        Returns:
            True when Core answered 2xx.
        """
        try:
            code, reply = self.send(self.url, self.build(reason), self.token)
        except OSError as exc:
            LOG.warning("status not sent: %s", exc)
            return False
        if code == 401:
            LOG.error("Core refused the token (401): status reporting stopped")
            self.revoked = True
            return False
        if not 200 <= code < 300:
            LOG.warning("status not accepted: HTTP %s", code)
            return False
        self.acked_rev = reply.get("capabilities_rev")
        return True

    def _run(self):
        reason = "start"
        backoff = None
        while not self._stop.is_set():
            ok = self.send_once(reason)
            if self.revoked:
                return
            if ok:
                backoff = None
                wait = self.heartbeat_s
            else:
                backoff = (
                    self.backoff_first_s
                    if backoff is None
                    else min(backoff * 2, self.backoff_max_s)
                )
                wait = backoff
            woken = self._wake.wait(wait)
            self._wake.clear()
            with self._lock:
                changed, self._changed = self._changed, False
            if not ok:
                reason = "start"
            elif woken and changed:
                reason = "change"
            else:
                reason = "heartbeat"
