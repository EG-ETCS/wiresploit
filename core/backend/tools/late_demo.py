"""Late-packet demo for the live timeline ("show now, fix later").

Two modes:

  live (default) - what an analyst sees with real traffic: several nodes
    capture UART bursts, each burst is sent after it is decoded, Fluent-Bit
    style batches go out every 50 ms, and now and then a node's Wi-Fi stalls
    so a whole burst arrives seconds late.

  slow - step by step: 2 packets/s, every 5th held back 3 s, each printed.

Every payload starts with the packet's TRUE capture order, e.g.
"[00042] temp=23.4C". In the UI the No. column should match that number
on every row, however late the packet arrived.

Events are stamped with the session_id and dut_id of the session being
recorded, taken from the Core (GET /sessions/current); the live timeline only
shows those. The real test (from backend/):
  1. python tools/fake_pi_node.py --events off      # nodes that answer Start/Stop
     (or real Pis), listed in WIRESPLOIT_NODES in backend/.env
  2. In the UI: configure the session, Confirm, Start capture
  3. python tools/late_demo.py                      # straight to the Core
     python tools/late_demo.py --target http://localhost:9880/packets   # through Fluent Bit
  4. Stop capture in the UI when it is done.

  python tools/late_demo.py                                # live, ~200 packets/s for 30 s
  python tools/late_demo.py --rate 500 --seconds 60        # heavier traffic
  python tools/late_demo.py --hiccup-chance 0.15           # flaky Wi-Fi: many late bursts
  python tools/late_demo.py --hiccup-max 10                # very late bursts (up to 10 s)
  python tools/late_demo.py --mode slow                    # step by step
  python tools/late_demo.py --mode slow --late-every 3 --late-by 6
"""
import argparse
import hashlib
import random
import time

# Same helpers and UART settings as fake_pi.py, so events follow the schema.
from fake_pi import BAUD_RATE, BITS_PER_FRAME, NS_PER_S, SAMPLERATE_HZ, escape_text, iso_timestamp
from recording_session import Recording, add_arguments, describe, find_recording, post_events

RED, GREEN, YELLOW, DIM, BOLD, RESET = (
    "\033[31m", "\033[32m", "\033[33m", "\033[2m", "\033[1m", "\033[0m")

MESSAGES = [
    "hello es", "temp=23.{n}C", "AT+CIPSEND={n}", "OK", "wifi: connected",
    "adc ch0={n}", "boot: rst cause 1", "i2c scan: 0x3c 0x68", "heartbeat", "cmd ack {n}",
]


def make_event(order: int, frame: dict, recording: Recording) -> dict:
    """One schema event. `order` is the true capture order (shown in the payload)."""
    session, dut = recording.session_id, recording.dut_id
    message = random.choice(MESSAGES).format(n=random.randint(0, 99))
    payload = f"[{order:05d}] {message}\r\n".encode()
    frame_samples = len(payload) * BITS_PER_FRAME * SAMPLERATE_HZ // BAUD_RATE
    timestamp = iso_timestamp(frame["captured_ns"])
    return {
        "timestamp": timestamp,
        "node_id": frame["node"],
        "session_id": session,
        "dut_id": dut,
        "event_type": "onboard",
        "protocol": "UART",
        "duration": frame_samples * NS_PER_S // SAMPLERATE_HZ,
        "length_bytes": len(payload),
        "payload_hex": payload.hex(),
        "psf": {
            "channel": 0, "gpio": 2, "port": "ch0",
            "text": escape_text(payload), "byte_count": len(payload), "error": False,
            "file": frame["burst"], "burst": frame["burst"],
            "start_sample": frame["start_sample"], "end_sample": frame["start_sample"] + frame_samples,
            "samplerate_hz": SAMPLERATE_HZ, "gap_before_s": frame["gap_before_s"],
            "first_edge_time_ns": frame["captured_ns"],
            "clock_synchronised": True, "clock_max_error_us": random.randint(200, 2000),
            "clock_drift_ns": random.randint(-50_000, 50_000),
            "uart_type": recording.uart_type, "baud_rate": BAUD_RATE,
            "data_bits": 8, "parity": "none", "stop_bits": 1, "framing_error": False,
            "event_id": hashlib.sha256(
                f"{frame['node']}|{session}|{timestamp}|{order}".encode()).hexdigest(),
        },
    }


# ---- schedules: frames with capture time and send time (seconds from start) ----

def live_schedule(args, nodes: list[str]) -> list[dict]:
    """Bursty UART traffic per node; a burst is sent when decoded (+ hiccups)."""
    frames = []
    frame_s = 20 * BITS_PER_FRAME / BAUD_RATE            # ~20-byte line on the wire
    mean_burst = 14
    bursts_per_s = max(args.rate / len(nodes) / mean_burst, 0.01)
    for node in nodes:
        t, burst_no, last_end, sample = random.uniform(0, 0.2), 0, None, 20_000
        while t < args.seconds:
            burst_no += 1
            burst_start = t
            size = random.randint(3, 2 * mean_burst - 3)
            decode_s = random.uniform(0.02, 0.08)         # Pi decodes the burst
            hiccup_s = (random.uniform(0.5, args.hiccup_max)
                        if random.random() < args.hiccup_chance else 0.0)
            burst_frames = []
            for _ in range(size):
                gap = 0.0 if last_end is None else t - last_end
                burst_frames.append({"node": node, "captured": t, "gap_before_s": round(gap, 6),
                                     "burst": f"burst-{burst_no:04d}.sr", "start_sample": sample,
                                     "hiccup_s": hiccup_s})
                sample += int(frame_s * SAMPLERATE_HZ) + random.randint(20, 300)
                last_end = t + frame_s
                t = last_end + random.uniform(0.00005, 0.0003)
            send_at = last_end + decode_s + hiccup_s
            for frame in burst_frames:
                frame["send_at"] = send_at
            frames.extend(burst_frames)
            # Quiet line until the next burst (measured start to start, so the
            # average rate matches --rate).
            t = max(t, burst_start + random.expovariate(bursts_per_s))
            sample += random.randint(50_000, 400_000)
    return frames


def slow_schedule(args, nodes: list[str]) -> list[dict]:
    """One packet every 1/rate s; every Nth held back late_by seconds."""
    frames = []
    for index in range(args.count):
        captured = index / args.rate
        held = args.late_every and (index + 1) % args.late_every == 0
        frames.append({"node": nodes[index % len(nodes)], "captured": captured,
                       "send_at": captured + (args.late_by if held else 0.0),
                       "gap_before_s": 0.0, "burst": "burst-demo.sr",
                       "start_sample": 20_000 + index * 4_000,
                       "hiccup_s": args.late_by if held else 0.0})
    return frames


# ---- sending ---------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["live", "slow"], default="live")
    ap.add_argument("--flush", type=float, default=0.05, help="seconds between batches (like Fluent Bit Flush)")
    live = ap.add_argument_group("live mode")
    live.add_argument("--rate", type=float, default=None, help="packets/s, all nodes (live 200, slow 2)")
    live.add_argument("--seconds", type=float, default=30, help="how long to capture")
    live.add_argument("--hiccup-chance", type=float, default=0.05, help="chance a burst is stalled")
    live.add_argument("--hiccup-max", type=float, default=3.0, help="longest stall, seconds")
    slow = ap.add_argument_group("slow mode")
    slow.add_argument("--count", type=int, default=30)
    slow.add_argument("--late-every", type=int, default=5, help="hold back every Nth packet (0 = none)")
    slow.add_argument("--late-by", type=float, default=3.0, help="seconds a held-back packet is delayed")
    add_arguments(ap)
    args = ap.parse_args()
    if args.rate is None:
        args.rate = 200.0 if args.mode == "live" else 2.0

    recording = find_recording(args)
    nodes = recording.nodes
    frames = live_schedule(args, nodes) if args.mode == "live" else slow_schedule(args, nodes)

    # Real wall-clock capture times, then number frames in TRUE capture order.
    start_wall_ns, start = time.time_ns(), time.monotonic()
    for frame in frames:
        frame["captured_ns"] = start_wall_ns + int(frame["captured"] * NS_PER_S)
    frames.sort(key=lambda frame: (frame["captured_ns"], frame["node"]))
    for order, frame in enumerate(frames, start=1):
        frame["order"] = order
        frame["event"] = make_event(order, frame, recording)
    pending = sorted(frames, key=lambda frame: (frame["send_at"], frame["captured_ns"]))

    verbose = args.mode == "slow"
    print(f"{BOLD}{args.mode} mode: {len(frames)} packets, batches every {args.flush}s{RESET}")
    print(f"{DIM}{describe(recording, args.target)}")
    print(f"Row No. should match the [number] in each payload.{RESET}\n")

    sent = late = rejected = 0
    newest_sent_ns = 0
    announced_hiccups = set()
    next_status = 1.0
    while pending:
        now = time.monotonic() - start
        batch = []
        while pending and pending[0]["send_at"] <= now:
            batch.append(pending.pop(0))
        if batch:
            result = post_events(args.target, [frame["event"] for frame in batch]) or {}
            if result.get("rejected") and not rejected:
                print(f"{RED}  ! the Core rejected events: is the session still recording? "
                      f"(GET /live/stats says why){RESET}")
            rejected += result.get("rejected", 0)
            for frame in batch:
                is_late = frame["captured_ns"] < newest_sent_ns
                late += is_late
                sent += 1
                ts = frame["event"]["timestamp"][11:23]
                if verbose:
                    color, note = (RED, "SENT LATE (goes ABOVE newer rows)") if is_late else (GREEN, "sent")
                    print(f"{color}  #{frame['order']:<4} {frame['node']}  captured {ts}  {note}{RESET}")
                elif frame["hiccup_s"] and (frame["node"], frame["burst"]) not in announced_hiccups:
                    announced_hiccups.add((frame["node"], frame["burst"]))
                    size = sum(1 for f in frames if f["node"] == frame["node"] and f["burst"] == frame["burst"])
                    print(f"{RED}  ! {frame['node']} Wi-Fi stall: {size} packets from {ts} "
                          f"arrive {frame['hiccup_s']:.1f}s late (first one #{frame['order']}){RESET}")
            newest_sent_ns = max(newest_sent_ns, max(frame["captured_ns"] for frame in batch))
        if verbose and pending and pending[0]["send_at"] > now + args.flush:
            for frame in pending:
                if frame["hiccup_s"] and frame["send_at"] - frame["hiccup_s"] <= now and not frame.get("shown"):
                    frame["shown"] = True
                    print(f"{DIM}  #{frame['order']:<4} {frame['node']}  captured "
                          f"{frame['event']['timestamp'][11:23]}  held back {frame['hiccup_s']:g}s{RESET}")
        if not verbose and now >= next_status:
            still_held = sum(1 for frame in pending if frame["hiccup_s"] and frame["captured"] <= now)
            print(f"{YELLOW}  t={now:4.0f}s  sent {sent:>6}  ({sent / now:5.0f}/s)  "
                  f"late so far {late:>5}  still stalled {still_held:>4}{RESET}")
            next_status += 1.0
        time.sleep(args.flush)

    print(f"\n{BOLD}Done: {sent} packets, {late} arrived late and had to be moved into place.{RESET}")
    if rejected:
        print(f"{RED}The Core rejected {rejected} of them (not the recording session).{RESET}")
    print("Check the UI: No. column = payload [number] on every row, timestamps increase top to bottom.")


if __name__ == "__main__":
    main()
