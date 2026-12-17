"""Send the Node's status to Core.

Module: status_reporter
Purpose: A thread that, while the Node is not paired, announces it to every
    Core found; once paired, sends ``PUT <core url>/api/v1/nodes/<node_id>/status``
    to its own Core at start, on every state change and every 5 s.
Owner: node

Core marks a Node Unreachable after 15 s without a status (3 missed). Every
send carries the whole current status, so a lost one never leaves Core wrong
for more than 5 s and a repeated one does no harm (D-33).

``reason`` says why a status was sent:

- ``start``: the agent started, or the first send that works after a failure.
- ``change``: the state, Capture or an action changed.
- ``heartbeat``: the 5 s timer.

Each round is one ``tick()``; the thread calls it, then waits 5 s (less when
``notify()`` fires). ``mode`` says what the round did, for the LED:

- ``looking``: not paired and no Core found.
- ``unpaired``: not paired; the Node announced itself to the Cores found.
- ``paired``: the paired Core answered. A reporter that is paired never sends
  to another Core.
- ``lost``: 3 sends in a row failed. ``on_core_lost`` is called once, then the
  reporter keeps trying; the next success sets ``paired`` again.

A 401 from the paired Core means it revoked the pairing: ``on_revoked`` is
called (the agent clears ``pairing.json``) and the next tick announces again.
Legacy mode: with ``NODE_TOKEN`` set and no pairing, the status goes to the
configured Core with that token as before (D-37); a 401 there stops the legacy send (the Node then announces, so it can be
paired) and a later pairing reports normally.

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
LOST_AFTER = 3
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


def _request(url, body, method, headers, timeout):
    data = json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json", **headers}
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, _json_object(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, {}


def http_put_json(url, body, token, timeout=SEND_TIMEOUT_S):
    """PUT a JSON body with the bearer token.

    Returns:
        ``(status, body)``: the response status code and the parsed JSON
        reply, or ``{}`` when the reply is empty or not a JSON object. HTTP
        errors return their code; network errors raise ``OSError``.
    """
    return _request(url, body, "PUT", {"Authorization": f"Bearer {token}"}, timeout)


def http_post_json(url, body, timeout=SEND_TIMEOUT_S):
    """POST a JSON body with no token (the announce).

    Returns:
        ``(status, body)``, as for ``http_put_json``.
    """
    return _request(url, body, "POST", {}, timeout)


def _json_object(raw):
    """Parse a reply body to a dict; ``{}`` when empty or not a JSON object."""
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def announce_url(core_url):
    """Return Core's announce URL."""
    return core_url.rstrip("/") + "/api/v1/nodes/announce"


class FixedFinder:
    """A finder for the ``CORE_URL`` override: the one Core, whatever its id.

    The Core's ``core_id`` is unknown for a fixed URL, so ``find`` accepts any
    id: the user chose this address deliberately.
    """

    def __init__(self, record):
        self.record = record

    def start(self):
        """Nothing to start."""

    def stop(self):
        """Nothing to stop."""

    def cores(self):
        """The one Core."""
        return [self.record]

    def find(self, core_id):
        """The one Core, for any ``core_id``."""
        return self.record


class StatusReporter:
    """Announces the Node and sends its status in a background thread.

    Args:
        get_status: Returns the status body without ``address``, ``sent_at``
            and ``reason`` (``NodeAgent.status``). Its ``node_id`` and
            ``name`` are used for the announce.
        finder: ``CoreFinder`` (or ``FixedFinder``): ``cores()`` and
            ``find(core_id)``.
        get_pairing: Returns the saved ``Pairing``, or None.
        address_for: ``address_for(core) -> str``: the agent's own URL as seen
            from that Core.
        clock: Returns the current UTC time string (``agent_state.utc_now``).
        send_put: ``send_put(url, body, token) -> (status, body)``.
        send_post: ``send_post(url, body) -> (status, body)``.
        heartbeat_s: Seconds between rounds.
        lost_after: Failed rounds in a row before Core counts as lost.
        on_core_lost: Called once per loss; when it returns False (the
            session did not end) it is called again on the next failed tick.
        on_led_color: Called with the ``led_color`` of each status reply.
        on_revoked: Called on a 401 from the paired Core.
        get_capabilities: Returns the capability record list
            (``lambda: agent.capabilities``). Sent when Core lacks the rev.
        legacy_token: ``NODE_TOKEN``. With no pairing, status goes to
            ``legacy_core`` (or the first Core found) with this token.
        legacy_core: The ``CoreRecord`` for legacy mode, or None.
    """

    def __init__(
        self,
        get_status,
        finder,
        get_pairing,
        address_for,
        clock,
        send_put=http_put_json,
        send_post=http_post_json,
        heartbeat_s=HEARTBEAT_S,
        lost_after=LOST_AFTER,
        on_core_lost=None,
        on_led_color=None,
        on_revoked=None,
        get_capabilities=None,
        legacy_token="",
        legacy_core=None,
    ):
        self.get_status = get_status
        self.finder = finder
        self.get_pairing = get_pairing
        self.address_for = address_for
        self.clock = clock
        self.send_put = send_put
        self.send_post = send_post
        self.heartbeat_s = heartbeat_s
        self.lost_after = lost_after
        self.on_core_lost = on_core_lost
        self.on_led_color = on_led_color
        self.on_revoked = on_revoked
        self.get_capabilities = get_capabilities
        self.legacy_token = legacy_token
        self.legacy_core = legacy_core
        self.mode = "looking"
        self.acked_rev = None
        self.revoked = False
        self._failures = 0
        self._lost_reported = False
        self._need_start = True
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._changed = False
        self._lock = threading.Lock()
        self._thread = None

    def start(self):
        """Start the thread. The first round runs at once."""
        self._thread = threading.Thread(
            target=self._run, name="status-reporter", daemon=True
        )
        self._thread.start()

    def notify(self):
        """Ask for a round now (a status with ``reason: change``)."""
        with self._lock:
            self._changed = True
        self._wake.set()

    def stop(self, timeout=5.0):
        """Stop the thread and wait for it."""
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def build(self, reason, core):
        """Return the full status body for one send to ``core``.

        The capability list is added on ``start``, and when the current rev
        differs from ``acked_rev``, but only once the rev is known. Before the
        first scan the rev is None and no list is sent, so Core treats the
        capabilities as unknown.
        """
        body = dict(self.get_status())
        body["address"] = self.address_for(core)
        body["sent_at"] = self.clock()
        body["reason"] = reason
        rev = body.get("capabilities_rev")
        if (
            self.get_capabilities is not None
            and rev is not None
            and (reason == "start" or rev != self.acked_rev)
        ):
            body["capabilities"] = self.get_capabilities()
        return body

    def events_url(self):
        """Return the Fluent Bit URL of the Core this Node reports to, or None.

        Paired: the paired Core's ``events`` port from its mDNS record (or
        CORE_URL's host on port 9880). NODE_TOKEN mode: the legacy Core's. Not
        paired: None, because an unpaired Node has no Core to send events to.
        The URL ends in ``/``, the same form a hand-set FLUENT_BIT_URL takes.
        """
        pairing = self.get_pairing()
        if pairing is not None:
            core = self.finder.find(pairing.core_id)
        elif self.legacy_token and not self.revoked:
            core = self.legacy_core
        else:
            core = None
        if core is None or not core.events_url:
            return None
        return core.events_url.rstrip("/") + "/"

    def tick(self):
        """Run one round: announce, or send the status, and update ``mode``."""
        pairing = self.get_pairing()
        if pairing is not None:
            self._tick_reporting(
                self.finder.find(pairing.core_id), pairing.token, paired=True
            )
        elif self.legacy_token and not self.revoked:
            core = self.legacy_core
            if core is None:
                found = self.finder.cores()
                core = found[0] if found else None
            self._tick_reporting(core, self.legacy_token, paired=False)
        else:
            self._tick_announce()

    def _tick_announce(self):
        self._reset_loss()
        cores = self.finder.cores()
        self.mode = "unpaired" if cores else "looking"
        status = self.get_status()
        for core in cores:
            if self.get_pairing() is not None:
                # Paired while this round ran (a slow Core earlier in the
                # list): another announce would make Core drop the pairing.
                return
            body = {
                "node_id": status["node_id"],
                "name": status.get("name") or status["node_id"],
                "address": self.address_for(core),
            }
            try:
                code, _ = self.send_post(announce_url(core.url), body)
            except OSError as exc:
                LOG.warning("announce to %s failed: %s", core.url, exc)
                continue
            if not 200 <= code < 300:
                LOG.warning("announce to %s not accepted: HTTP %s", core.url, code)

    def _tick_reporting(self, core, token, paired):
        outcome = "failed"
        if core is not None:
            outcome = self._put_status(core, token)
        if outcome == "revoked":
            self._reset_loss()
            if paired:
                LOG.error("Core refused the pairing token (401): unpaired")
                self.mode = "looking"
                if self.on_revoked is not None:
                    self.on_revoked(token)
            else:
                LOG.error("Core refused NODE_TOKEN (401): legacy status stopped")
                self.revoked = True
                self.mode = "looking"
            return
        if outcome == "ok":
            self._reset_loss()
            self.mode = "paired"
            return
        self._failures += 1
        self._need_start = True
        if self._failures >= self.lost_after:
            self.mode = "lost"
            if not self._lost_reported:
                LOG.error("Core lost after %d failed sends", self._failures)
                # False means the session did not end: try again next tick.
                done = True
                if self.on_core_lost is not None:
                    done = self.on_core_lost() is not False
                self._lost_reported = done

    def _reset_loss(self):
        self._failures = 0
        self._lost_reported = False

    def _put_status(self, core, token):
        """Send one status. Returns ``"ok"``, ``"revoked"`` or ``"failed"``."""
        with self._lock:
            changed, self._changed = self._changed, False
        if self._need_start:
            reason = "start"
        elif changed:
            reason = "change"
        else:
            reason = "heartbeat"
        node_id = self.get_status()["node_id"]
        try:
            code, reply = self.send_put(
                status_url(core.url, node_id), self.build(reason, core), token
            )
        except OSError as exc:
            LOG.warning("status not sent: %s", exc)
            return "failed"
        if code == 401:
            return "revoked"
        if not 200 <= code < 300:
            LOG.warning("status not accepted: HTTP %s", code)
            return "failed"
        self._need_start = False
        self.acked_rev = reply.get("capabilities_rev")
        if self.on_led_color is not None:
            # None (Core has no colour for this Node) resets the LED to white.
            self.on_led_color(reply.get("led_color"))
        return "ok"

    def _run(self):
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # one bad round must not end the thread
                LOG.exception("status round failed")
            self._wake.wait(self.heartbeat_s)
            self._wake.clear()
