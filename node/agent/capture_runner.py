"""Start and stop pi5la for the Node agent.

Module: capture_runner
Purpose: Turn a capture config into a capture plan and pi5la arguments, run pi5la in its own
    process group, and stop it the way the test page does.
Owner: node

The arguments are built by ``capture_command()`` in the test page's
``args.py``, so the agent and the page check a capture with the same rules
and never pass anything through a shell. Stopping sends SIGINT to the whole
process group, so pi5la closes its last burst, then SIGKILL after
``STOP_GRACE_S`` (the same 10 s as ``web_ui/app.py``).

pi5la's output goes to ``pi5la.log`` in the session folder. sr2es ignores
it: its queue is keyed off the burst sidecars.

Where events go: when ``events_url`` is set and returns a URL, pi5la starts
with ``FLUENT_BIT_URL`` set to it in its environment, and the sr2es it spawns
inherits it. The agent sets ``events_url`` only when node.conf has no
``FLUENT_BIT_URL``, so a hand-set URL always wins (D-39).
"""

import glob
import importlib.util
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable

from capture_plan import build_plan

STOP_GRACE_S = 10
START_CHECK_S = 0.5
LOG_FILE_NAME = "pi5la.log"
# Start of the test page's warning for --protocol raw (web_ui/args.py).
RAW_PAGE_WARNING = "raw ships one document per burst"
# Where args.py lives: the repo first, then an install folder.
ARGS_CANDIDATES = ("capture/tools/web_ui/args.py", "web_ui/args.py")


class StartFailedError(RuntimeError):
    """pi5la exited before it was running; the message is its last error line."""


def load_args_module(node_root):
    """Load the test page's ``args.py`` from the Node root.

    It is loaded under its own module name, so it never clashes with another
    module called ``args``.

    Args:
        node_root: The Node root folder (the one holding node.conf.example).

    Returns:
        The loaded module.

    Raises:
        FileNotFoundError: No candidate path holds ``args.py``.
    """
    for candidate in ARGS_CANDIDATES:
        path = os.path.join(node_root, candidate)
        if os.path.isfile(path):
            spec = importlib.util.spec_from_file_location("pi5la_args", path)
            if spec is None or spec.loader is None:
                raise ImportError(f"cannot load {path}")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise FileNotFoundError(f"args.py not found under {node_root}")


def capture_form(plan, dut_id):
    """Map a capture plan to the form fields ``capture_command()`` reads.

    Args:
        plan: A plan from ``capture_plan.build_plan()``.
        dut_id: The session's DUT ID, or None.

    Returns:
        The form dict for ``capture_command()``.
    """
    decode = plan["decode"]
    form = {
        "rate": plan["rate"],
        "channels": plan["width"],
        "base_gpio": plan["base_gpio"],
        "monitor": True,
        "gap": plan["gap"],
        "pre": plan["pre"],
        "post": plan["post"],
        "dut_id": dut_id or "",
        "ship": True,
        "ship_protocol": decode["protocol"],
    }
    if decode["protocol"] == "uart":
        form["decode_channel"] = decode["channel"]
        form["baud"] = decode["baud"]
    return form


def last_line(path):
    """Return the last non-empty line of a text file, or an empty string."""
    try:
        with open(path, encoding="utf-8", errors="replace") as log_file:
            lines = [line.strip() for line in log_file if line.strip()]
    except OSError:
        return ""
    return lines[-1] if lines else ""


def count_bursts(session_dir):
    """Count the finished bursts in a session folder.

    A burst is finished once its sidecar exists (AGENTS.md constraint 12).
    """
    return len(glob.glob(os.path.join(session_dir, "burst-*.sr.meta.json")))


class CaptureRunner:
    """Runs at most one pi5la process.

    Args:
        pi5la_bin: Path of the pi5la binary.
        build_command: ``capture_command(form, pi5la, out_path)`` from args.py.
        on_exit: Called as ``on_exit(exit_code, last_error)`` when pi5la ends
            without being asked to stop.
        start_check_s: How long pi5la must stay up before a start counts.
        stop_grace_s: How long a stop waits after SIGINT before SIGKILL.
    """

    def __init__(
        self,
        pi5la_bin,
        build_command,
        on_exit=None,
        start_check_s=START_CHECK_S,
        stop_grace_s=STOP_GRACE_S,
    ):
        self.pi5la_bin = pi5la_bin
        self.build_command = build_command
        self.on_exit = on_exit
        self.start_check_s = start_check_s
        self.stop_grace_s = stop_grace_s
        self._proc = None
        self._log_path = None
        self._stopping = False
        self._lock = threading.Lock()
        # How long the last Popen took, for the agent's timing log.
        self.last_spawn_s = None
        # Returns the Fluent Bit URL for this capture, or None to leave
        # pi5la's own setting (environment, node.conf) alone.
        self.events_url: Callable[[], str | None] | None = None
        # Returns this Node's decoder catalog (decoders.CatalogCache.get);
        # None checks buses against the builtin UART, SPI and I2C catalog.
        self.get_catalog: Callable[[], dict] | None = None

    def process_env(self):
        """Return the environment for pi5la, or None to inherit this one.

        Returns:
            A copy of ``os.environ`` with ``FLUENT_BIT_URL`` set, when
            ``events_url`` gives a URL; None otherwise.
        """
        url = self.events_url() if self.events_url is not None else None
        if not url:
            return None
        env = dict(os.environ)
        env["FLUENT_BIT_URL"] = url
        return env

    def build_argv(self, capture_config, dut_id, session_dir):
        """Check a capture config, plan it and build the pi5la argument list.

        Args:
            capture_config: A capture config as a dict.
            dut_id: The session's DUT ID, or None.
            session_dir: The session folder pi5la records into.

        Returns:
            ``(argv, warnings, plan)``. ``argv[0]`` is the pi5la binary.

        Raises:
            PlanError: the channels, buses or rate do not fit together.
            ValueError: ``capture_command()`` refused a value (its
                ``InvalidInput`` is a ValueError).
        """
        catalog = self.get_catalog() if self.get_catalog else None
        plan, warnings = build_plan(capture_config, catalog)
        form = capture_form(plan, dut_id)
        argv, more = self.build_command(
            form, pi5la=self.pi5la_bin, out_path=session_dir
        )
        # The development fake is a Python script. Windows cannot execute a
        # .py file directly with CreateProcess, so invoke it with this agent's
        # interpreter. On Linux and the Pi, retain the executable/shebang path.
        if os.name == "nt" and str(argv[0]).lower().endswith(".py"):
            argv.insert(0, sys.executable)
        # sr2es decodes from the plan, so the test page's note about raw
        # bursts keeping their samples does not apply here.
        more = [w for w in more if not w.startswith(RAW_PAGE_WARNING)]
        return argv, warnings + more, plan

    def is_running(self):
        """Return whether pi5la is running."""
        proc = self._proc
        return proc is not None and proc.poll() is None

    def start(self, argv, session_dir):
        """Start pi5la and wait until it has stayed up for ``start_check_s``.

        Args:
            argv: The argument list from ``build_argv``.
            session_dir: The session folder; ``pi5la.log`` is written there.

        Raises:
            RuntimeError: pi5la is already running.
            StartFailedError: pi5la exited during the check.
        """
        with self._lock:
            if self.is_running():
                raise RuntimeError("pi5la is already running")
            self._log_path = os.path.join(session_dir, LOG_FILE_NAME)
            with open(self._log_path, "ab") as log_file:
                process_options = {
                    "stdin": subprocess.DEVNULL,
                    "stdout": log_file,
                    "stderr": subprocess.STDOUT,
                }
                env = self.process_env()
                if env is not None:
                    process_options["env"] = env
                    log_file.write(
                        f"events go to {env['FLUENT_BIT_URL']} (from the Core this Node reports to)\n".encode()
                    )
                    log_file.flush()
                if os.name == "nt":
                    process_options["creationflags"] = (
                        subprocess.CREATE_NEW_PROCESS_GROUP
                    )
                else:
                    process_options["start_new_session"] = True
                spawn_started = time.monotonic()
                self._proc = subprocess.Popen(argv, **process_options)
                self.last_spawn_s = time.monotonic() - spawn_started
            self._stopping = False
            proc = self._proc
        deadline = time.monotonic() + self.start_check_s
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            time.sleep(0.05)
        if proc.poll() is not None:
            message = (
                last_line(self._log_path) or f"pi5la exited with code {proc.returncode}"
            )
            raise StartFailedError(message)
        threading.Thread(target=self._watch, args=(proc,), daemon=True).start()

    def _watch(self, proc):
        code = proc.wait()
        with self._lock:
            asked = self._stopping
        if not asked and self.on_exit is not None:
            self.on_exit(code, last_line(self._log_path))

    def stop(self):
        """Stop pi5la: SIGINT to its group, SIGKILL after the grace period.

        Returns:
            pi5la's exit code, or None when nothing was running.
        """
        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None:
                return None if proc is None else proc.returncode
            self._stopping = True
        _signal_group(proc, signal.SIGINT)
        try:
            return proc.wait(timeout=self.stop_grace_s)
        except subprocess.TimeoutExpired:
            _signal_group(proc, signal.SIGKILL)
            return proc.wait()


def _signal_group(proc, sig):
    """Send a signal to a child's whole process group, if it still exists."""
    if os.name == "nt":
        try:
            if sig == signal.SIGINT:
                proc.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                proc.kill()
        except (ProcessLookupError, PermissionError, OSError):
            pass
        return
    try:
        os.killpg(os.getpgid(proc.pid), sig)
    except (ProcessLookupError, PermissionError, OSError):
        pass
