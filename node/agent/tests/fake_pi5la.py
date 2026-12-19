#!/usr/bin/env python3
"""A stand-in for pi5la in the agent tests.

Accepts pi5la's flags, writes one finished burst sidecar into the --monitor
folder and runs until SIGINT, then exits 0. Controlled by the environment:

- FAKE_PI5LA_FAIL=1: print an error and exit 1 at once.
- FAKE_PI5LA_EXIT_AFTER=<s>: exit 1 by itself after that many seconds.
- FAKE_PI5LA_IGNORE_SIGINT=1: ignore SIGINT, so only SIGKILL stops it.
"""

import json
import os
import signal
import sys
import time


def main(argv):
    if os.environ.get("FAKE_PI5LA_FAIL"):
        print("pi5la: cannot open /dev/pio0: No such file or directory", flush=True)
        return 1
    folder = argv[argv.index("--monitor") + 1]
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "burst-0001.sr.meta.json"), "w") as out:
        json.dump({"argv": argv}, out)
    print("pi5la: monitoring", flush=True)
    stop = {"now": False}
    if os.environ.get("FAKE_PI5LA_IGNORE_SIGINT"):
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    else:
        signal.signal(signal.SIGINT, lambda *_: stop.update(now=True))
    exit_after = float(os.environ.get("FAKE_PI5LA_EXIT_AFTER") or 0)
    started = time.monotonic()
    while not stop["now"]:
        if exit_after and time.monotonic() - started > exit_after:
            print("pi5la: FIFO stalled, samples lost", flush=True)
            return 1
        time.sleep(0.02)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
