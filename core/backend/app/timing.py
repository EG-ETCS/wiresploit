"""Step timing for slow operations, and the log setup that shows it.

Start capture crosses the Core, the network and each Node, so a slow Start
can come from any of them. ``StepTimer`` measures each step of one operation
and logs them on one line, for example:

    session_start session_id=S-1 ok in 1830 ms: lock_wait 0 ms, load 2 ms,
    send_session 640 ms, start_nodes 1180 ms, save 8 ms

``configure_app_logging`` makes the ``app.*`` loggers print INFO lines. Without
it only WARNING and above reach the console, because uvicorn configures its
own loggers and nothing else.
"""

from __future__ import annotations

import logging
import os
import time

LOG_LEVEL_ENV = "WIRESPLOIT_LOG_LEVEL"


class StepTimer:
    """Measure the steps of one operation and log them on one line.

    Args:
        logger: Where the line goes (at INFO).
        operation: Short name of the operation, such as ``session_start``.
        **fields: Structured fields for the line, such as ``session_id``.
    """

    def __init__(self, logger: logging.Logger, operation: str, **fields: object):
        self._logger = logger
        self._operation = operation
        self._fields = fields
        self._started = self._last = time.perf_counter()
        self._steps: list[tuple[str, float]] = []

    def step(self, name: str) -> None:
        """End the current step and name it."""
        now = time.perf_counter()
        self._steps.append((name, now - self._last))
        self._last = now

    def log(self, outcome: str = "ok") -> None:
        """Log the total time and each step."""
        total_ms = (time.perf_counter() - self._started) * 1000
        fields = " ".join(f"{key}={value}" for key, value in self._fields.items())
        steps = ", ".join(
            f"{name} {seconds * 1000:.0f} ms" for name, seconds in self._steps
        )
        self._logger.info(
            "%s %s %s in %.0f ms: %s",
            self._operation,
            fields,
            outcome,
            total_ms,
            steps or "-",
        )


def configure_app_logging(*names: str) -> None:
    """Send these loggers to the console at WIRESPLOIT_LOG_LEVEL (default INFO).

    Args:
        *names: Logger names; ``app`` when none are given. The dev launcher
            adds ``node_agent`` for the Node agents it runs in-process.

    Only these loggers are set, so the HTTP and Elasticsearch client
    libraries stay quiet. Calling it twice adds no second handler.
    """
    level = os.environ.get(LOG_LEVEL_ENV, "INFO").upper()
    for name in names or ("app",):
        logger = logging.getLogger(name)
        logger.setLevel(level)
        if not logger.handlers:
            handler = logging.StreamHandler()
            handler.setFormatter(
                logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
            )
            logger.addHandler(handler)
            logger.propagate = False
