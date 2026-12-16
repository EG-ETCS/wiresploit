"""The Core identity: one UUID, kept in the data folder across restarts.

Nodes pair with a ``core_id``, not with an address, so Core keeps the same
``core_id`` when it restarts or moves to a new address.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

CORE_ID_FILE = "core_id"


def load_core_id(data_dir: Path) -> str:
    """Return the core_id in ``data_dir/core_id``, creating it when missing.

    The file is created with mode 600. An existing file is read as it is.
    """
    data_dir = Path(data_dir)
    try:
        return _load_or_create(data_dir)
    except OSError as error:
        raise RuntimeError(
            f"Cannot read or create the core_id in WIRESPLOIT_DATA_DIR "
            f"({data_dir / CORE_ID_FILE}): {error.strerror or error}. "
            f"Set WIRESPLOIT_DATA_DIR to a folder Core can write."
        ) from error


def _load_or_create(data_dir: Path) -> str:
    path = data_dir / CORE_ID_FILE
    try:
        existing = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        existing = ""
    if existing:
        return existing

    data_dir.mkdir(parents=True, exist_ok=True)
    core_id = str(uuid.uuid4())
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(core_id + "\n")
    os.chmod(path, 0o600)
    return core_id
