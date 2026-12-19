"""The Node agent's state machine.

Module: agent_state
Purpose: Hold the Node state and the open session, and carry out Core's
    orders: create a session, start and stop Capture, close the session.
Owner: node

No HTTP here: ``agent_api`` calls these methods and turns ``AgentError`` into
responses, so the state machine can be tested without FastAPI.

States (D-33): Online (no session), Ready (session open, nothing running),
Running (Capture running). Unpaired arrives with pairing; Unreachable is
Core's view only and never reported by the Node.

Every order can be repeated: the same create, start, stop or close again
returns the same answer and changes nothing, so Core can retry after a
timeout.

Each session folder, ``<CAPTURES_DIR>/<session_id>/``, holds:

- ``session.json``: the common session config as received, plus ``created``
  and, once closed, ``closed``.
- ``capture_plan.json``: the plan of the latest Capture run: recorded
  channels, buses and what pi5la decodes. sr2es reads it (POC 3).
- ``capture.json``: one entry per Capture run in ``runs``, each with the
  config as received, the pi5la arguments used, start and stop times.
- the bursts and ``pi5la.log``.

The folder name is the session ID, so sr2es's ``session_id_for()`` puts
Core's session ID on every event without any change.
"""

import json
import logging
import os
import threading
import time

import agent_errors as errs
from agent_errors import AgentError
from capture_plan import PLAN_FILE_NAME, PlanError
from capture_runner import StartFailedError, count_bursts

LOG = logging.getLogger("node_agent.state")

ONLINE = "Online"
READY = "Ready"
RUNNING = "Running"
CLOSED = "Closed"

SESSION_FILE_NAME = "session.json"
CAPTURE_FILE_NAME = "capture.json"
AGENT_KIND = "pi5la"
AGENT_VERSION = "0.2.0"

LOG = logging.getLogger("node_agent.timing")


class StepTimer:
    """Measure the steps of one order and log them on one line at INFO.

    Core logs the same kind of line for its side of Start, so the two can
    be put next to each other to see where the time goes.

    Args:
        operation: Short name of the order, such as ``capture_start``.
        session_id: The session the order is for.
    """

    def __init__(self, operation, session_id):
        self.operation = operation
        self.session_id = session_id
        self._started = self._last = time.perf_counter()
        self._steps = []

    def step(self, name, seconds=None):
        """End the current step and name it.

        Args:
            name: The step's name.
            seconds: The step's length when it was measured elsewhere. The
                current step then keeps running.
        """
        if seconds is None:
            now = time.perf_counter()
            seconds, self._last = now - self._last, now
        self._steps.append((name, seconds))

    def log(self, outcome):
        """Log the total time and each step."""
        total_ms = (time.perf_counter() - self._started) * 1000
        steps = ", ".join(f"{name} {sec * 1000:.0f} ms" for name, sec in self._steps)
        LOG.info(
            "%s session_id=%s %s in %.0f ms: %s",
            self.operation,
            self.session_id,
            outcome,
            total_ms,
            steps or "-",
        )


def utc_now():
    """Return the current UTC time as ISO 8601 with nine fractional digits.

    Same format as event timestamps, for example
    ``2026-12-03T09:40:01.592849000Z``.
    """
    ns = time.time_ns()
    seconds, fraction = divmod(ns, 1_000_000_000)
    return (
        time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(seconds)) + f".{fraction:09d}Z"
    )


def write_json(path, data):
    """Write JSON atomically: to a temporary file, fsync, then rename."""
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as out:
        json.dump(data, out, indent=2)
        out.write("\n")
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp_path, path)


def read_json(path):
    """Read a JSON file, or return None when it is missing or unreadable."""
    try:
        with open(path, encoding="utf-8") as src:
            return json.load(src)
    except (OSError, ValueError):
        return None


class Session:
    """The open session and its Capture state."""

    def __init__(self, session_id, folder, config, created):
        self.session_id = session_id
        self.folder = folder
        self.config = config
        self.created = created
        self.capture_state = "idle"  # idle | running | stopped | failed
        self.capture_config: dict | None = None
        self.started: str | None = None
        self.stopped: str | None = None
        self.argv: list | None = None
        self.last_error: str | None = None

    @property
    def dut_id(self):
        """The DUT ID from the common config, or None."""
        return (self.config or {}).get("dut_id")


class NodeAgent:
    """The Node's state and the orders Core can give it.

    Args:
        node_id: This Node's ID: the Pi serial number (``NODE_NAME`` on a
            machine with no serial).
        captures_dir: Where session folders are created.
        runner: A ``CaptureRunner``. Its ``on_exit`` is set to this agent.
        capabilities: The capability records (``capabilities.scan``); the
            onboard record's ``detail`` is the ``capture`` block of
            ``GET /node``. ``set_capabilities`` replaces them.
        on_change: Called with no arguments after every state change; the
            status reporter uses it to send a status at once.
        name: The label Core shows (``NODE_NAME``). Defaults to ``node_id``.
        pairing: The saved ``Pairing``, or None while the Node is not paired.

    Attributes:
        on_pairing_change: Called with no arguments after pairing and after
            unpairing; the agent uses it to stop or start announcing.
    """

    def __init__(
        self,
        node_id,
        captures_dir,
        runner,
        capabilities=None,
        on_change=None,
        name=None,
        pairing=None,
    ):
        self.node_id = node_id
        self.name = name or node_id
        self.pairing = pairing
        # Held by everything that changes ``pairing``: the pair and unpair
        # routes and the revoked-token handler.
        self.pairing_lock = threading.Lock()
        self.on_pairing_change = None
        self.captures_dir = captures_dir
        self.runner = runner
        self.runner.on_exit = self._capture_exited
        self.capabilities = list(capabilities or [])
        self.capabilities_rev = None
        self.on_change = on_change
        self.session = None
        self.last_error = None
        # _orders serialises orders (a stop can take 10 s); _lock guards the
        # fields read by status(), so reads never wait for an order.
        self._orders = threading.Lock()
        self._lock = threading.RLock()

    # ------------------------------------------------------------ state
    @property
    def state(self):
        """The Node state: Online, Ready or Running."""
        with self._lock:
            if self.session is None:
                return ONLINE
            if self.session.capture_state == "running":
                return RUNNING
            return READY

    def _changed(self):
        if self.on_change is not None:
            self.on_change()

    def _session_dir(self, session_id):
        return os.path.join(self.captures_dir, session_id)

    def _open_session(self, session_id):
        """Return the open session with this ID, or raise 404 or 409."""
        if self.session is not None and self.session.session_id == session_id:
            return self.session
        if self._closed_record(session_id) is None:
            raise AgentError(404, errs.NO_SUCH_SESSION, f"no session {session_id}")
        raise AgentError(409, errs.WRONG_STATE, f"session {session_id} is closed")

    def _closed_record(self, session_id):
        return read_json(os.path.join(self._session_dir(session_id), SESSION_FILE_NAME))

    # ------------------------------------------------------------ reads
    def node_info(self, full=True):
        """Body of ``GET /api/v1/node``.

        Args:
            full: False for a caller without the token: identity and state only.
        """
        with self._lock:
            onboard = self._onboard()
            info = {
                "node_id": self.node_id,
                "name": self.name,
                "paired": self.pairing is not None,
                "kind": AGENT_KIND,
                "functions": ["capture"] if onboard else [],
                "state": self.state,
            }
            if full:
                info["version"] = AGENT_VERSION
                info["session_id"] = self.session.session_id if self.session else None
                info["capture"] = dict((onboard or {}).get("detail", {}))
                info["capabilities"] = list(self.capabilities)
                info["capabilities_rev"] = self.capabilities_rev
            return info

    def _onboard(self):
        """The onboard analyzer's record when it is available, else None."""
        for record in self.capabilities:
            if record.get("id") == "onboard":
                return record if record.get("available") else None
        return None

    def set_capabilities(self, records, rev):
        """Replace the capability records (called by the watcher)."""
        with self._lock:
            self.capabilities = list(records)
            self.capabilities_rev = rev

    def capture_block(self, session):
        """The ``capture`` part of a session or status body."""
        return {
            "state": session.capture_state,
            "started": session.started,
            "stopped": session.stopped,
            "bursts": count_bursts(session.folder),
            "last_error": session.last_error,
        }

    def session_body(self, session_id):
        """Body of ``GET /api/v1/sessions/{session_id}``.

        Raises:
            AgentError: 404 when the Node has no such session.
        """
        with self._lock:
            session = self.session
            if session is not None and session.session_id == session_id:
                return {
                    "session_id": session_id,
                    "state": self.state,
                    "created": session.created,
                    "capture": self.capture_block(session),
                    "actions": {"state": "idle"},
                }
        record = self._closed_record(session_id)
        if record is None:
            raise AgentError(404, errs.NO_SUCH_SESSION, f"no session {session_id}")
        folder = self._session_dir(session_id)
        runs = (read_json(os.path.join(folder, CAPTURE_FILE_NAME)) or {}).get(
            "runs", []
        )
        last_run = runs[-1] if runs else {}
        return {
            "session_id": session_id,
            "state": CLOSED,
            "created": record.get("created"),
            "closed": record.get("closed"),
            "capture": {
                "state": "stopped" if runs else "idle",
                "started": last_run.get("started"),
                "stopped": last_run.get("stopped"),
                "bursts": count_bursts(folder),
                "last_error": last_run.get("last_error"),
            },
            "actions": {"state": "idle"},
        }

    def status(self):
        """The status body the reporter sends, without ``address``,
        ``sent_at`` and ``reason``."""
        with self._lock:
            session = self.session
            capture = {"state": "idle", "bursts": 0}
            if session is not None:
                capture = {
                    "state": session.capture_state,
                    "bursts": count_bursts(session.folder),
                }
            return {
                "node_id": self.node_id,
                "name": self.name,
                "state": self.state,
                "session_id": session.session_id if session else None,
                "capture": capture,
                "actions": {"state": "idle", "action_id": None},
                "last_error": self.last_error,
                "capabilities_rev": self.capabilities_rev,
            }

    # ------------------------------------------------------------ orders
    def create_session(self, session_id, config):
        """Open a session with the common session config.

        Args:
            session_id: Core's session ID, already checked by the model.
            config: The common session config as a dict.

        Returns:
            ``(http_status, body)``: 201 when created, 200 when it was
            already open, or was open on disk when the agent restarted (the
            session is picked up again with the config it was opened with).

        Raises:
            AgentError: 409 when another session is open, or this ID was
                closed before.
        """
        timer = StepTimer("session_open", session_id)
        outcome = "failed"
        try:
            status, body = self._create_session(session_id, config, timer)
            outcome = f"HTTP {status}"
            return status, body
        finally:
            timer.log(outcome)

    def _create_session(self, session_id, config, timer):
        with self._orders:
            timer.step("order_wait")
            with self._lock:
                if self.session is not None:
                    if self.session.session_id == session_id:
                        return 200, self._create_body(self.session)
                    raise AgentError(
                        409,
                        errs.WRONG_STATE,
                        f"session {self.session.session_id} is open; close it first",
                        session_id=self.session.session_id,
                    )
                record = self._closed_record(session_id)
                if record is not None and record.get("closed") is None:
                    # Open when the agent stopped: pick it up again, so a
                    # restart does not strand the session Core set up.
                    session = Session(
                        session_id,
                        self._session_dir(session_id),
                        record.get("config") or config,
                        record.get("created") or utc_now(),
                    )
                    self.session = session
                    self.last_error = None
                    reopened = True
                elif record is not None:
                    raise AgentError(
                        409,
                        errs.WRONG_STATE,
                        f"session {session_id} was closed; use a new session ID",
                    )
                else:
                    reopened = False
            if reopened:
                self._changed()
                return 200, self._create_body(session)
            with self._lock:
                folder = self._session_dir(session_id)
                os.makedirs(folder, exist_ok=True)
                session = Session(session_id, folder, config, utc_now())
                write_json(
                    os.path.join(folder, SESSION_FILE_NAME),
                    {
                        "session_id": session_id,
                        "created": session.created,
                        "closed": None,
                        "config": config,
                    },
                )
                timer.step("write_session")
                self.session = session
                self.last_error = None
            self._changed()
            return 201, self._create_body(session)

    def _create_body(self, session):
        return {
            "session_id": session.session_id,
            "state": self.state,
            "created": session.created,
        }

    def capture_start(self, session_id, capture_config):
        """Start Capture in the open session.

        Args:
            session_id: The session to record into.
            capture_config: The capture config as a dict.

        Returns:
            The response body.

        Raises:
            AgentError: 404 or 409 for the wrong session, 409 when another
                config is running, 400 for a refused value, 500 when pi5la
                exits during start.
        """
        timer = StepTimer("capture_start", session_id)
        outcome = "failed"
        try:
            body = self._capture_start(session_id, capture_config, timer)
            outcome = "ok"
            return body
        finally:
            timer.log(outcome)

    def _capture_start(self, session_id, capture_config, timer):
        with self._orders:
            timer.step("order_wait")
            with self._lock:
                session = self._open_session(session_id)
                if session.capture_state == "running":
                    if session.capture_config == capture_config:
                        return self._capture_body(session)
                    raise AgentError(
                        409,
                        errs.WRONG_STATE,
                        "a capture with another config is running in "
                        f"session {session_id}; stop it first",
                    )
            try:
                argv, warnings, plan = self.runner.build_argv(
                    capture_config, session.dut_id, session.folder
                )
            except PlanError as exc:
                raise AgentError(
                    400, errs.INVALID_CONFIG, str(exc), field=exc.field
                ) from exc
            except ValueError as exc:
                raise AgentError(400, errs.INVALID_CONFIG, str(exc)) from exc
            timer.step("build_argv")
            started = utc_now()
            write_json(os.path.join(session.folder, PLAN_FILE_NAME), plan)
            timer.step("write_plan")
            self._record_run(
                session.folder,
                {
                    "config": capture_config,
                    "pi5la_args": argv[1:],
                    "warnings": warnings,
                    "started": started,
                    "stopped": None,
                    "exit_code": None,
                    "last_error": None,
                },
            )
            timer.step("write_run")
            try:
                self.runner.start(argv, session.folder)
            except StartFailedError as exc:
                with self._lock:
                    session.capture_state = "failed"
                    session.last_error = self.last_error = str(exc)
                self._finish_run(session.folder, None, str(exc))
                self._changed()
                raise AgentError(500, errs.START_FAILED, str(exc)) from exc
            # pi5la_start includes the check that pi5la stays up (0.5 s).
            spawn_s = getattr(self.runner, "last_spawn_s", None)
            if spawn_s is not None:
                timer.step("pi5la_spawn", spawn_s)
            timer.step("pi5la_start")
            with self._lock:
                session.capture_state = "running"
                session.capture_config = capture_config
                session.started = started
                session.stopped = None
                session.argv = argv
                session.last_error = None
            self._changed()
            return self._capture_body(session, warnings)

    def _capture_body(self, session, warnings=None):
        body = {
            "session_id": session.session_id,
            "state": self.state,
            "capture": {
                "state": session.capture_state,
                "started": session.started,
                "pi5la_args": (session.argv or [])[1:],
            },
        }
        if warnings:
            body["warnings"] = warnings
        return body

    def capture_stop(self, session_id):
        """Stop Capture. Waits until pi5la has exited (up to 10 s).

        Returns:
            The response body; the same body again when already stopped.

        Raises:
            AgentError: 404 or 409 for the wrong session.
        """
        with self._orders:
            with self._lock:
                session = self._open_session(session_id)
                was_running = session.capture_state == "running"
            if was_running:
                self._stop_capture(session)
                self._changed()
            return self._stop_body(session)

    def _stop_capture(self, session):
        code = self.runner.stop()
        with self._lock:
            session.capture_state = "stopped"
            session.stopped = utc_now()
        self._finish_run(session.folder, code, None)

    def _stop_body(self, session):
        return {
            "session_id": session.session_id,
            "state": self.state,
            "capture": {
                "state": session.capture_state,
                "stopped": session.stopped,
                "bursts": count_bursts(session.folder),
            },
        }

    def close_session(self, session_id):
        """Stop Capture if it runs and close the session.

        Returns:
            The response body; the same body again for a closed session.

        Raises:
            AgentError: 404 when the Node has no such session, 409 when
                another session is open and this one was never opened here.
        """
        with self._orders:
            with self._lock:
                session = self.session
                is_open = session is not None and session.session_id == session_id
            if not is_open:
                record = self._closed_record(session_id)
                if record is None or not record.get("closed"):
                    raise AgentError(
                        404, errs.NO_SUCH_SESSION, f"no session {session_id}"
                    )
                return {
                    "session_id": session_id,
                    "state": self.state,
                    "bursts": count_bursts(self._session_dir(session_id)),
                }
            assert session is not None
            if session.capture_state == "running":
                self._stop_capture(session)
            path = os.path.join(session.folder, SESSION_FILE_NAME)
            record = read_json(path) or {
                "session_id": session_id,
                "config": session.config,
                "created": session.created,
            }
            record["closed"] = utc_now()
            write_json(path, record)
            with self._lock:
                self.session = None
            self._changed()
            return {
                "session_id": session_id,
                "state": self.state,
                "bursts": count_bursts(session.folder),
            }

    def on_core_lost(self):
        """Core is lost: stop Capture and close the open session.

        The session folder stays on disk, closed; the Node goes back to
        Online. If closing fails, Capture is stopped directly so recording
        ends anyway.

        Returns:
            True when no session is open any more; False when the close
            failed (the caller may try again).
        """
        with self._lock:
            session = self.session
        if session is None:
            return True
        LOG.error("Core lost: closing session %s", session.session_id)
        try:
            self.close_session(session.session_id)
            return True
        except Exception:  # recording must end
            LOG.exception("could not close session %s", session.session_id)
        try:
            with self._orders:
                if session.capture_state == "running":
                    self._stop_capture(session)
                    self._changed()
        except Exception:  # retried next tick
            LOG.exception("could not stop Capture of %s", session.session_id)
        return False

    def shutdown(self):
        """Stop Capture when the agent itself is stopped. The session stays open
        on disk only; a restarted agent starts Online."""
        with self._orders:
            with self._lock:
                session = self.session
            if session is not None and session.capture_state == "running":
                self._stop_capture(session)

    # ------------------------------------------------------------ helpers
    def _capture_exited(self, code, last_error):
        """pi5la ended by itself: record it and tell Core."""
        with self._lock:
            session = self.session
            if session is None or session.capture_state != "running":
                return
            session.capture_state = "failed" if code not in (0, 2) else "stopped"
            session.stopped = utc_now()
            message = last_error or f"pi5la exited with code {code}"
            session.last_error = self.last_error = message
        self._finish_run(session.folder, code, message)
        self._changed()

    @staticmethod
    def _record_run(folder, run):
        path = os.path.join(folder, CAPTURE_FILE_NAME)
        data = read_json(path) or {"runs": []}
        data["runs"].append(run)
        write_json(path, data)

    @staticmethod
    def _finish_run(folder, exit_code, last_error):
        path = os.path.join(folder, CAPTURE_FILE_NAME)
        data = read_json(path)
        if not data or not data.get("runs"):
            return
        run = data["runs"][-1]
        run["stopped"] = utc_now()
        run["exit_code"] = exit_code
        run["last_error"] = last_error
        write_json(path, data)
