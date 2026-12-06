"""Fake Raspberry Pi nodes, each on its own fake IP, until the real Pis are ready.

Every 127.x.x.x address on Linux is this computer, so 127.0.0.11 and
127.0.0.12 work like two separate Pis with no setup. Each fake Pi listens on
port 9000 like a real node and:

  - PUT  /session  takes the session + DUT info (JSON 2) -> ready
                   (refuses a voltage outside 1.8-5 V, like the real node)
  - POST /start    starts recording, and sends UART events stamped with the
                   session_id, dut_id and node_id it was given
  - POST /stop     stops recording
  - GET  /node     reports identity/connection details to the Core
  - PUT  /config   accepts a node config and exposes it in GET /status
  - GET  /status   what it holds now (for curl)

Run it (from backend/):
  python tools/fake_pi_node.py

It prints the line to put in backend/.env, e.g.:
  WIRESPLOIT_NODES=pi-a=http://127.0.0.11:9000,pi-b=http://127.0.0.12:9000
Then restart the Core: uvicorn app.main:app --port 8000 --env-file .env

Where the events go (--events):
  http://127.0.0.1:9880/packets  through Fluent Bit, like a real node: Fluent Bit
                                 stores them in wiresploit-event AND forwards them
                                 to the Core's /ingest (live timeline), so Stop
                                 gets a real event_count
  http://127.0.0.1:8000/ingest   straight to the Core: live timeline only, nothing
                                 stored, event_count stays 0 (default; works
                                 without Fluent Bit)
  off                            no events, commands only

More:
  python tools/fake_pi_node.py --pis pi-a=127.0.0.11              # one Pi
  python tools/fake_pi_node.py --rate 100                         # 100 events/s per Pi
  python tools/fake_pi_node.py --refuse pi-b:start                # pi-b fails at Start
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import ipaddress
import json
import random
import time
from urllib.parse import urlparse

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException

from fake_pi import BAUD_RATE, BITS_PER_FRAME, NS_PER_S, SAMPLERATE_HZ, escape_text, iso_timestamp

VOLTAGE_MIN_V, VOLTAGE_MAX_V = 1.8, 5.0
NODE_PORT = 9000
SEND_EVERY_S = 0.1          # events go out in small batches, like Fluent Bit
SAMPLE_LINES = ["AT+GMR", "OK", "temp=23.4C", "door=locked", "rssi=-61", "boot: v1.4.2"]


class FakePi:
    """One fake node: its state, its HTTP API, and its event sender."""

    def __init__(self, node_id: str, ip: str, refuse: set[str], events: "EventSink", rate: float):
        self.node_id, self.ip = node_id, ip
        self.refuse, self.events, self.rate = refuse, events, rate
        self.info: dict | None = None        # the JSON 2 it was given
        self.config: dict | None = None      # current Node Configuration API payload
        self.recording = False
        self.sent = 0
        self.app = self._build_app()

    def log(self, text: str) -> None:
        print(f"[{self.node_id} @ {self.ip}:{NODE_PORT}] {text}", flush=True)

    def _build_app(self) -> FastAPI:
        app = FastAPI(title=f"Fake Pi {self.node_id}")

        @app.put("/session", status_code=202)
        def put_session(body: dict):
            if "session" in self.refuse:
                self.log("PUT /session -> refused (simulated)")
                raise HTTPException(503, "simulated failure")
            if self.recording:
                raise HTTPException(409, "already recording")
            voltage = body.get("dut", {}).get("voltage_v")
            if not isinstance(voltage, (int, float)) or not VOLTAGE_MIN_V <= voltage <= VOLTAGE_MAX_V:
                raise HTTPException(422, f"voltage outside {VOLTAGE_MIN_V}-{VOLTAGE_MAX_V} V: {voltage}")
            self.info = body
            session, dut = body["session"], body["dut"]
            self.log(f"ready: session {session['session_id']} ({session['name']}, "
                     f"analyst {session['analyst']}), DUT {dut['dut_id']} {dut['name']} @ {voltage} V")
            return {"command_id": body.get("command_id"), "accepted": True}

        @app.post("/start", status_code=202)
        def start(body: dict):
            if "start" in self.refuse:
                self.log("POST /start -> refused (simulated)")
                raise HTTPException(500, "simulated failure")
            if not self.info or self.info["session"]["session_id"] != body.get("session_id"):
                raise HTTPException(409, "no session info for this session_id")
            self.recording, self.sent = True, 0
            self.log(f"recording -> events to {self.events.describe()}")
            return {"command_id": body.get("command_id"), "accepted": True}

        @app.post("/stop", status_code=202)
        def stop(body: dict):
            if self.recording:
                self.log(f"stopped after {self.sent} events")
            self.recording = False
            return {"command_id": body.get("command_id"), "accepted": True}

        @app.get("/node")
        def describe():
            return {
                "node_id": self.node_id,
                "port": "fake-node",
                "link": self.ip,
                "firmware": "fake",
                "task": "UART capture" if self.recording else None,
            }

        @app.put("/config", status_code=202)
        def put_config(body: dict):
            setup = body.get("setup")
            capture = body.get("capture")
            if not isinstance(setup, dict) or not isinstance(capture, dict):
                raise HTTPException(422, "config must contain setup and capture objects")
            required_setup = {
                "node_name", "max_capture_size_bytes", "dma_buffer_size_bytes", "dma_periods",
            }
            if not required_setup.issubset(setup):
                raise HTTPException(422, "setup is missing one or more agreed fields")
            required_capture = {
                "sampling_rate_hz", "gap_time_ms", "pre_time_ms", "post_time_ms",
                "max_duration_ms", "silence_timeout_ms", "channels",
            }
            if not required_capture.issubset(capture) or not isinstance(capture["channels"], list):
                raise HTTPException(422, "capture is missing agreed fields or channels is not a list")
            if not capture["channels"]:
                raise HTTPException(422, "capture.channels must contain at least one channel")
            if len(capture["channels"]) > 8:
                raise HTTPException(422, "capture.channels supports at most 8 channels")
            channel_ids = set()
            for channel in capture["channels"]:
                if not isinstance(channel, dict) or not {
                    "channel", "trigger", "protocol", "type", "baud", "clock_hz",
                    "protocol_type", "protocol_config",
                }.issubset(channel):
                    raise HTTPException(422, "each channel must include channel, trigger, protocol, type, protocol_type, and protocol_config")
                if not isinstance(channel["trigger"], dict) or "type" not in channel["trigger"]:
                    raise HTTPException(422, "channel trigger must be an object containing type")
                if not isinstance(channel["channel"], int) or not 0 <= channel["channel"] <= 7:
                    raise HTTPException(422, "channel ID must be between 0 and 7")
                if channel["channel"] in channel_ids:
                    raise HTTPException(422, "capture.channels must not repeat channel IDs")
                channel_ids.add(channel["channel"])
                if channel["protocol"] == "uart" and channel["baud"] is None:
                    raise HTTPException(422, "UART channels require baud")
                if channel["protocol"] in ("spi", "i2c") and channel["clock_hz"] is None:
                    raise HTTPException(422, f"{channel['protocol'].upper()} channels require clock_hz")
            self.config = body
            self.log(f"accepted config: {setup['node_name']} ({len(capture['channels'])} channel(s))")
            return {"accepted": True}

        @app.get("/status")
        def status():
            return {"node_id": self.node_id, "ip": self.ip, "recording": self.recording,
                    "events_sent": self.sent, "session": self.info, "config": self.config}

        return app

    async def send_events_forever(self) -> None:
        """While recording, send UART events at about `rate` per second."""
        counter, sample = 0, 20_000
        while True:
            await asyncio.sleep(SEND_EVERY_S)
            if not self.recording or not self.info or self.events.off:
                continue
            batch = []
            for _ in range(max(1, round(self.rate * SEND_EVERY_S))):
                event, sample = self._event(counter, sample)
                batch.append(event)
                counter += 1
            if await self.events.send(batch):
                self.sent += len(batch)

    def _event(self, counter: int, sample: int) -> tuple[dict, int]:
        session, dut = self.info["session"], self.info["dut"]
        payload = f"[{counter:05d}] {random.choice(SAMPLE_LINES)}\r\n".encode()
        frame_samples = len(payload) * BITS_PER_FRAME * SAMPLERATE_HZ // BAUD_RATE
        start = sample + random.randint(10, 40)
        now_ns = time.time_ns()
        timestamp = iso_timestamp(now_ns)
        event = {
            "timestamp": timestamp,
            "node_id": self.node_id,
            "session_id": session["session_id"],
            "dut_id": dut["dut_id"],
            "event_type": "onboard",
            "protocol": "UART",
            "duration": frame_samples * NS_PER_S // SAMPLERATE_HZ,
            "length_bytes": len(payload),
            "payload_hex": payload.hex(),
            "psf": {
                "channel": 0, "port": "ch0", "text": escape_text(payload),
                "byte_count": len(payload), "error": False,
                "start_sample": start, "end_sample": start + frame_samples,
                "samplerate_hz": SAMPLERATE_HZ, "first_edge_time_ns": now_ns,
                "uart_type": f"TTL-{dut['voltage_v']}V", "baud_rate": BAUD_RATE,
                "data_bits": 8, "parity": "none", "stop_bits": 1, "framing_error": False,
                "event_id": hashlib.sha256(
                    f"{self.node_id}|{session['session_id']}|{timestamp}|{payload.hex()}".encode()
                ).hexdigest(),
            },
        }
        return event, start + frame_samples


class EventSink:
    """Where events go: Fluent Bit's HTTP input, the Core's /ingest, or nowhere.
    Both take a JSON array of events."""

    def __init__(self, target: str):
        self.target = target
        self.off = target == "off"
        if not self.off and urlparse(target).scheme not in ("http", "https"):
            raise SystemExit(f"--events: expected an http:// URL or off, got {target!r}")
        self.client = httpx.AsyncClient(timeout=3)
        self._warned = False

    def describe(self) -> str:
        return "nowhere (--events off)" if self.off else self.target

    async def send(self, batch: list[dict]) -> bool:
        try:
            (await self.client.post(self.target, json=batch)).raise_for_status()
        except (OSError, httpx.HTTPError) as error:
            if not self._warned:   # say it once, not 10 times a second
                print(f"[events] cannot send to {self.target}: {error!r} (will keep trying)", flush=True)
                self._warned = True
            return False
        if self._warned:
            print(f"[events] sending to {self.target} again", flush=True)
            self._warned = False
        return True


def parse_pis(raw: str) -> list[tuple[str, str]]:
    pis = []
    for entry in filter(None, (part.strip() for part in raw.split(","))):
        node_id, _, ip = (piece.strip() for piece in entry.partition("="))
        try:
            if not ipaddress.ip_address(ip).is_loopback:
                raise ValueError
        except ValueError:
            raise SystemExit(f"--pis: {entry!r}: use a 127.x.x.x address, e.g. pi-a=127.0.0.11") from None
        pis.append((node_id, ip))
    return pis


def parse_refuse(values: list[str]) -> dict[str, set[str]]:
    refuse: dict[str, set[str]] = {}
    for value in values:
        node_id, _, command = value.partition(":")
        if command not in ("session", "start"):
            raise SystemExit(f"--refuse: expected NODE:session or NODE:start, got {value!r}")
        refuse.setdefault(node_id, set()).add(command)
    return refuse


async def main(args: argparse.Namespace) -> None:
    events = EventSink(args.events)
    refuse = parse_refuse(args.refuse)
    pis = [FakePi(node_id, ip, refuse.get(node_id, set()), events, args.rate)
           for node_id, ip in parse_pis(args.pis)]

    nodes = ",".join(f"{pi.node_id}=http://{pi.ip}:{NODE_PORT}" for pi in pis)
    print("Fake Pis running. Put this in backend/.env and restart the Core:\n")
    print(f"  WIRESPLOIT_NODES={nodes}\n")
    print(f"Events go to: {events.describe()}. Press Ctrl+C to stop.\n", flush=True)

    servers = [uvicorn.Server(uvicorn.Config(pi.app, host=pi.ip, port=NODE_PORT, log_level="warning"))
               for pi in pis]
    try:
        await asyncio.gather(
            *(server.serve() for server in servers),
            *(pi.send_events_forever() for pi in pis),
        )
    finally:
        await events.client.aclose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pis", default="pi-a=127.0.0.11,pi-b=127.0.0.12",
                        help="node_id=fake IP pairs (default: %(default)s)")
    parser.add_argument("--events", default="http://127.0.0.1:8000/ingest",
                        help="http://127.0.0.1:9880/packets (Fluent Bit), http://127.0.0.1:8000/ingest "
                             "(Core directly) or off (default: %(default)s)")
    parser.add_argument("--rate", type=float, default=20, help="events per second per Pi (default: %(default)s)")
    parser.add_argument("--refuse", action="append", default=[], metavar="NODE:COMMAND",
                        help="simulate a failure, e.g. pi-b:start or pi-a:session")
    try:
        asyncio.run(main(parser.parse_args()))
    except KeyboardInterrupt:
        pass
