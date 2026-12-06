#!/usr/bin/env python3
"""
Monitor test page for pi5la.

Runs on the Pi and drives the existing binaries: pi5la for monitor capture,
sigrok-cli for decoding a saved burst. Monitor mode is the only capture mode
on this page (D-31); continuous capture and live listening stay on the pi5la
command line and uart-listen. No authentication by design, so keep it on
a trusted network (see docs/03_Documentation/Node/capture_guide.md, "Capture test page").

    python3 <install_dir>/web_ui/app.py

Paths and the bind address default to node.conf (see node.conf.example);
every flag still overrides them.

Only one job runs at a time, because a capture holds /dev/pio0. Child
processes are started with argument lists (never a shell) built by args.py, in
their own session, so a stop can signal the whole pipeline.
"""

import argparse
import glob
import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time

from flask import Flask, Response, jsonify, render_template, request, send_from_directory

import args as argbuild

def _load_node_config():
    """Load node.conf for the Node this file is in, or None outside a Node.

    Walks up from this file to the folder holding node.conf.example (the Node
    root), so it works from the repo, a build directory or an install folder.
    """
    here = os.path.dirname(os.path.realpath(__file__))
    current = here
    while True:
        if os.path.isfile(os.path.join(current, "node.conf.example")):
            sys.path.insert(0, os.path.join(current, "lib"))
            import node_config
            return node_config.load_config(here)
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent


POSIX = os.name == "posix"  # the Pi; the Windows branches exist only for local smoke tests
MAX_LINES = 2000            # kept per job for late-joining browsers
MAX_DECODE_BYTES = 256 * 1024
DECODE_TIMEOUT_S = 120
STOP_GRACE_S = 10


class Job:
    """One running (or finished) monitor session."""

    def __init__(self, kind, argv, out_name=None):
        self.id = "%d" % (time.time() * 1000)
        self.kind = kind                 # "monitor"
        self.argv = argv
        self.out_name = out_name
        self.started = time.time()
        self.finished = None
        self.exit_code = None
        self.state = "running"           # running | finished | failed
        self.lines = []
        self.procs = []
        self._subscribers = []
        self._lock = threading.Lock()

    # --- output ---------------------------------------------------------
    def emit(self, kind, text):
        event = {"type": kind, "text": text, "t": round(time.time() - self.started, 3)}
        with self._lock:
            self.lines.append(event)
            del self.lines[:-MAX_LINES]
            subscribers = list(self._subscribers)
        for q in subscribers:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass

    def subscribe(self):
        q = queue.Queue(maxsize=1000)
        with self._lock:
            backlog = list(self.lines)
            self._subscribers.append(q)
        return q, backlog

    def unsubscribe(self, q):
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    # --- state ----------------------------------------------------------
    def status(self):
        return {
            "id": self.id,
            "kind": self.kind,
            "state": self.state,
            "argv": self.argv,
            "out_name": self.out_name,
            "elapsed": round((self.finished or time.time()) - self.started, 3),
            "exit_code": self.exit_code,
        }

    def is_running(self):
        return self.state == "running"

    def signal_all(self, sig):
        for proc in self.procs:
            if proc.poll() is None:
                try:
                    if POSIX:
                        os.killpg(os.getpgid(proc.pid), sig)
                    else:
                        proc.kill()   # Windows has no signals; smoke tests only
                except (ProcessLookupError, PermissionError, OSError):
                    pass


class Runner:
    """Holds the one allowed job."""

    def __init__(self, pi5la, sigrok, captures_dir):
        self.pi5la = pi5la
        self.sigrok = sigrok
        self.captures_dir = captures_dir
        self.job = None
        self.lock = threading.Lock()

    def current(self):
        return self.job

    def start(self, job, pipeline):
        """pipeline() starts the processes and returns reader threads."""
        with self.lock:
            if self.job is not None and self.job.is_running():
                raise RuntimeError("a %s is already running; stop it first" % self.job.kind)
            self.job = job
        threads = pipeline(job)
        threading.Thread(target=self._reap, args=(job, threads), daemon=True).start()
        return job

    def _reap(self, job, threads):
        for t in threads:
            t.join()
        codes = []
        for proc in job.procs:
            try:
                codes.append(proc.wait(timeout=STOP_GRACE_S))
            except subprocess.TimeoutExpired:
                proc.kill()
                codes.append(proc.wait())
        job.exit_code = codes[0] if codes else None
        job.finished = time.time()
        # pi5la: 0 ok, 1 error/interrupted, 2 dropped samples. 130/-2 = SIGINT.
        job.state = "finished" if job.exit_code in (0, 2, 130, -2) else "failed"
        job.emit("status", "exit code %s" % job.exit_code)

    def stop(self):
        job = self.job
        if job is None or not job.is_running():
            return False
        job.emit("status", "stopping: sending SIGINT")
        job.signal_all(signal.SIGINT)
        threading.Thread(target=self._force_stop, args=(job,), daemon=True).start()
        return True

    def _force_stop(self, job):
        deadline = time.time() + STOP_GRACE_S
        while time.time() < deadline:
            if not any(p.poll() is None for p in job.procs):
                return
            time.sleep(0.2)
        job.emit("status", "still running after %ds: killing it" % STOP_GRACE_S)
        job.signal_all(getattr(signal, "SIGKILL", signal.SIGTERM))


def _spawn(argv, **kwargs):
    """Popen with the child in its own session, so a stop can signal the group."""
    if POSIX:
        kwargs["start_new_session"] = True
    return subprocess.Popen(argv, **kwargs)


def _pump(job, stream, kind):
    """Forward a child's output into the job, line by line."""
    def run():
        try:
            for raw in iter(stream.readline, b""):
                job.emit(kind, raw.decode("utf-8", "replace").rstrip("\r\n"))
        finally:
            try:
                stream.close()
            except OSError:
                pass
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


def create_app(runner, config=None):
    """Build the Flask app around one Runner.

    Args:
        runner: The Runner that holds the one allowed job.
        config: The loaded NodeConfig, used to tell the page whether a
            FLUENT_BIT_URL is set. None behaves as if no URL is set.
    """
    app = Flask(__name__)
    # pi5la inherits this process's environment and reads node.conf when it
    # starts, so what was loaded here is what a capture started from this page
    # will use. Only booleans reach the browser, never the URL.
    forwarding_url = config.get("FLUENT_BIT_URL") if config is not None else ""
    forwarding = argbuild.forwarding_env(forwarding_url)
    # Shown in the top bar and as the DUT ID placeholder. Neither is secret.
    node = {"node_name": (config.get("NODE_NAME") if config is not None else "")
            or "wiresploit-node",
            "dut_id": config.get("DUT_ID") if config is not None else ""}

    @app.get("/")
    def index():
        return render_template("index.html")

    # --- capture --------------------------------------------------------
    @app.post("/api/capture")
    def start_capture():
        form = dict(request.get_json(silent=True) or {})
        form.update(monitor=True, ship=True, ship_protocol="uart-spi")
        form.setdefault("spi_clk", 1)
        form.setdefault("spi_mosi", 2)
        form.setdefault("spi_cs", 3)
        name = argbuild.new_monitor_dir()
        out_path = os.path.join(runner.captures_dir, name)
        if forwarding["forwarding_url_usable"]:
            dut_id = str(form.get("dut_id") or "").strip() or node["dut_id"]
            if not dut_id:
                return jsonify(error="DUT ID is required for Core forwarding"), 400
            form["dut_id"] = dut_id
        try:
            argv, warnings = argbuild.capture_command(form, runner.pi5la, out_path)
        except argbuild.InvalidInput as e:
            return jsonify(error=str(e)), 400

        job = Job("monitor", argv, out_name=name)

        def pipeline(job):
            proc = _spawn(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            job.procs.append(proc)
            job.emit("status", "started: " + " ".join(argv))
            return [_pump(job, proc.stdout, "out")]

        try:
            runner.start(job, pipeline)
        except RuntimeError as e:
            return jsonify(error=str(e)), 409
        except OSError as e:
            return jsonify(error="cannot run %s: %s" % (runner.pi5la, e)), 500
        return jsonify(job=job.status(), warnings=warnings)

    @app.post("/api/stop")
    def stop():
        return jsonify(stopped=runner.stop())

    @app.get("/api/status")
    def status():
        job = runner.current()
        if job is None:
            return jsonify(job=None, env=forwarding, node=node)
        return jsonify(job=job.status(), lines=job.lines[-200:], env=forwarding, node=node)

    @app.get("/api/events")
    def events():
        job = runner.current()
        if job is None:
            return jsonify(error="no job"), 404
        q, backlog = job.subscribe()

        def stream():
            try:
                for event in backlog:
                    yield "data: %s\n\n" % json.dumps(event)
                while True:
                    try:
                        event = q.get(timeout=15)
                    except queue.Empty:
                        yield ": keepalive\n\n"
                        continue
                    yield "data: %s\n\n" % json.dumps(event)
                    if event["type"] == "status" and event["text"].startswith("exit code"):
                        break
            finally:
                job.unsubscribe(q)

        return Response(stream(), mimetype="text/event-stream",
                        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # --- captures -------------------------------------------------------
    def read_index(session_dir):
        """A monitor session's index.json, or None if it isn't written yet."""
        try:
            with open(os.path.join(session_dir, "index.json"), "r") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def list_bursts(session_dir, name, index):
        """
        Every burst of a session, from the per-burst sidecars.

        A burst accepted by Fluent Bit has had its .sr deleted and only its
        sidecar is left, so listing the files on disk would make it
        disappear from the page. The sidecars are what span the whole session --
        index.json only ever describes the run that wrote it.
        """
        seen, bursts = set(), []
        for meta_path in sorted(glob.glob(os.path.join(session_dir, "burst-*.sr.meta.json"))):
            try:
                with open(meta_path) as f:
                    meta = json.load(f)
            except (OSError, ValueError):
                continue
            sr_name = os.path.basename(meta_path)[:-len(".meta.json")]
            sr_path = os.path.join(session_dir, sr_name)
            try:
                size = os.path.getsize(sr_path)
            except FileNotFoundError:  # the exporter may have just removed it
                size = None
            seen.add(sr_name)
            bursts.append({
                "name": "%s/%s" % (name, sr_name),
                "size": size or 0,
                "start_time": meta.get("start_time"),
                "first_edge_time_ns": meta.get("first_edge_time_ns"),
                "duration_s": meta.get("duration_s"),
                "gap_before_s": meta.get("gap_before_s"),
                "protocol": meta.get("protocol"),
                "decode_channel": meta.get("decode_channel"),
                "baud": meta.get("baud"),
                "spi": meta.get("spi"),
                "active_channels": meta.get("active_channels"),
                "edges": meta.get("edges"),
                "dut_id": meta.get("dut_id"),
                "clock_synchronised": meta.get("clock_synchronised"),
                "clock_max_error_us": meta.get("clock_max_error_us"),
                "shipped": bool(meta.get("shipped")),
                "shipped_docs": meta.get("shipped_docs"),
                "on_disk": size is not None,
                "has_preview": os.path.isfile(sr_path + ".preview.json"),
            })

        # Sessions recorded before sidecars existed are described by index.json.
        for b in index.get("bursts", []):
            sr_name = b.get("file", "")
            if sr_name in seen or not os.path.isfile(os.path.join(session_dir, sr_name)):
                continue
            bursts.append({
                "name": "%s/%s" % (name, sr_name),
                "size": os.stat(os.path.join(session_dir, sr_name)).st_size,
                "start_time": b.get("start_time"),
                "duration_s": b.get("duration_s"),
                "gap_before_s": b.get("gap_before_s"),
                "shipped": False,
                "on_disk": True,
                "has_preview": False,
            })
        bursts.sort(key=lambda b: b["name"])
        return bursts

    def session_summary(name, with_bursts):
        """One monitor session, as the page shows it."""
        path = os.path.join(runner.captures_dir, name)
        index = read_index(path) or {}
        bursts = list_bursts(path, name, index)
        job = runner.current()
        active = bool(job and job.is_running() and job.out_name == name)
        summary = {"kind": "monitor", "name": name,
                   "mtime": os.stat(path).st_mtime,
                   "size": sum(b["size"] for b in bursts),
                   "samplerate_hz": index.get("samplerate_hz"),
                   "channels": index.get("channels"),
                   "base_gpio": index.get("base_gpio"),
                   "protocol": index.get("protocol") or ("uart-spi" if active else None),
                   "started": index.get("started"),
                   "burst_count": len(bursts),
                   "running": active}
        if with_bursts:
            summary["decode_channel"] = index.get("decode_channel")
            summary["spi"] = index.get("spi")
            summary["bursts"] = bursts
        return summary

    def find_session(name):
        """The directory of a session the browser named, or None if it is not one."""
        if not argbuild.MONITOR_DIR_RE.fullmatch(name or ""):
            return None
        path = os.path.join(runner.captures_dir, name)
        return path if os.path.isdir(path) else None

    @app.get("/api/captures")
    def list_captures():
        """Every monitor session, newest first. Older single-file captures are not listed."""
        items = []
        for name in sorted(os.listdir(runner.captures_dir), reverse=True):
            if find_session(name):
                items.append(session_summary(name, with_bursts=False))
        return jsonify(captures=items)

    @app.get("/api/sessions/<name>")
    def get_session(name):
        if not argbuild.MONITOR_DIR_RE.fullmatch(name or ""):
            return jsonify(error="invalid session name"), 400
        if find_session(name) is None:
            return jsonify(error="no such session"), 404
        return jsonify(session=session_summary(name, with_bursts=True))

    @app.get("/api/sessions/<name>/bursts/<burst>/preview")
    def get_preview(name, burst):
        """The first decoded bytes of one burst, written by sr2es.py (D-31)."""
        if not argbuild.MONITOR_DIR_RE.fullmatch(name or "") or \
                not argbuild.BURST_NAME_RE.fullmatch(burst or ""):
            return jsonify(error="invalid burst name"), 400
        path = os.path.join(runner.captures_dir, name, burst + ".preview.json")
        try:
            with open(path) as f:
                preview = json.load(f)
        except FileNotFoundError:
            return jsonify(error="no preview for this burst"), 404
        except (OSError, ValueError):
            return jsonify(error="the preview file cannot be read"), 500
        return jsonify(preview=preview)

    @app.get("/api/captures/<path:ref>")
    def download(ref):
        try:
            safe = argbuild.safe_capture_ref(ref)
        except argbuild.InvalidInput as e:
            return jsonify(error=str(e)), 400
        return send_from_directory(runner.captures_dir, safe, as_attachment=True)

    def remove(safe):
        """Delete one capture, or a whole monitor session directory."""
        path = os.path.join(runner.captures_dir, safe)
        try:
            if os.path.isdir(path):
                for entry in os.listdir(path):
                    os.remove(os.path.join(path, entry))
                os.rmdir(path)
            else:
                os.remove(path)
        except FileNotFoundError:
            return jsonify(error="no such capture"), 404
        return jsonify(deleted=safe)

    @app.delete("/api/captures/<path:ref>")
    def delete(ref):
        try:
            safe = argbuild.safe_capture_ref(ref)
        except argbuild.InvalidInput as e:
            return jsonify(error=str(e)), 400
        return remove(safe)

    @app.delete("/api/sessions/<name>")
    def delete_session(name):
        if not argbuild.MONITOR_DIR_RE.fullmatch(name or ""):
            return jsonify(error="invalid session name"), 400
        return remove(name)

    @app.post("/api/decode")
    def decode():
        form = request.get_json(silent=True) or {}
        try:
            safe = argbuild.safe_capture_ref(form.get("name", ""))
            channels = int(form.get("channels", 8))
            base = int(form.get("base_gpio", 2))
            capture = os.path.join(runner.captures_dir, safe)
            steps = argbuild.decode_commands(capture, form, channels, base, runner.sigrok)
        except (argbuild.InvalidInput, ValueError) as e:
            return jsonify(error=str(e)), 400
        if not os.path.exists(capture):
            return jsonify(error="no such capture"), 404
        output = []
        exit_code = 0
        try:
            for kind, argv in steps:
                spi = kind in ("mosi", "miso")
                done = subprocess.run(argv, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE if spi else subprocess.STDOUT,
                                      timeout=DECODE_TIMEOUT_S)
                exit_code = exit_code or done.returncode
                if spi:
                    output.append(format_spi_decode(kind, done.stdout, done.stderr))
                else:
                    if len(steps) > 1:
                        output.append(("%s\n" % kind.upper()).encode("ascii"))
                    output.append(done.stdout)
                if len(steps) > 1:
                    output.append(b"\n")
        except subprocess.TimeoutExpired:
            return jsonify(error="decoding timed out after %ds" % DECODE_TIMEOUT_S), 504
        except OSError as e:
            return jsonify(error="cannot run %s: %s" % (runner.sigrok, e)), 500
        combined = b"".join(output)
        text = combined[:MAX_DECODE_BYTES].decode("utf-8", "replace")
        if len(combined) > MAX_DECODE_BYTES:
            text += "\n... truncated ..."
        commands = [argv for _, argv in steps]
        return jsonify(argv=commands[0] if len(commands) == 1 else commands,
                       exit_code=exit_code, text=text)

    return app


def format_spi_decode(direction, payload, diagnostics):
    """Show SPI bytes as readable text, with dots for nonprinting bytes."""
    heading = f"SPI {direction.upper()}\n".encode("ascii")
    if not payload:
        return heading + b"No bytes decoded.\n" + diagnostics

    # Leave room for both directions and their diagnostics in one response.
    limit = MAX_DECODE_BYTES // 4
    sample = payload[:limit]
    display = "".join(
        chr(byte) if 32 <= byte <= 126 or byte in (9, 10, 13) else "."
        for byte in sample
    ).rstrip("\r\n")
    result = f"{display}\n".encode("ascii")
    if len(payload) > limit:
        result += b"... truncated ...\n"
    return heading + result + diagnostics


def main():
    config = _load_node_config()
    if config is None:
        sys.exit("app.py: not inside a Node folder (no node.conf.example above it)")
    p = argparse.ArgumentParser(description="monitor test page for pi5la")
    p.add_argument("--pi5la", default=config.get_pi5la_bin(),
                   help="path to the pi5la binary (default %(default)s)")
    p.add_argument("--sigrok", default=config.get("SIGROK_CLI"),
                   help="sigrok-cli command (default %(default)s)")
    p.add_argument("--captures", default=config.get_path("CAPTURES_DIR"),
                   help="directory for .sr files (default %(default)s)")
    p.add_argument("--host", default=config.get("WEB_UI_HOST"),
                   help="bind address, 127.0.0.1 for local only (default %(default)s)")
    p.add_argument("--port", type=int, default=int(config.get("WEB_UI_PORT")),
                   help="listen port (default %(default)s)")
    opts = p.parse_args()

    os.makedirs(opts.captures, exist_ok=True)
    runner = Runner(opts.pi5la, opts.sigrok, os.path.abspath(opts.captures))
    if not os.path.exists(runner.pi5la):
        print("warning: %s not found; captures will fail" % runner.pi5la)
    print("pi5la web UI on http://%s:%d  (captures in %s)" % (opts.host, opts.port,
                                                              runner.captures_dir))
    print("No authentication: keep this on a trusted network.")
    create_app(runner, config).run(host=opts.host, port=opts.port, threaded=True)


if __name__ == "__main__":
    main()
