"""The Node's identity, its pairing code and its pairing record.

Module: pairing
Purpose: Give the Node a stable ``node_id`` (the Pi's serial number), make and
    compare the pairing code printed on the sticker, and keep the record of
    the Core the Node is paired with.
Owner: node

The pairing code is ``XXXXX-XXXXX`` over the base32 alphabet (A-Z, 2-7), so
it avoids the look-alike characters 0, 1, 8 and 9. The pairing record is one
small JSON file, written atomically with mode 600 because it holds the Node's
own token. Only the standard library is used.
"""

import hmac
import json
import logging
import os
import re
import secrets
import tempfile
from dataclasses import asdict, dataclass

LOG = logging.getLogger("node_agent.pairing")

SERIAL_NUMBER_PATH = "/sys/firmware/devicetree/base/serial-number"
CODE_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
CODE_GROUP_LENGTH = 5
_NOT_CODE_CHARS = re.compile(r"[\s-]")


def read_node_id(path=SERIAL_NUMBER_PATH, fallback=""):
    """Return the Node's ID: the Pi serial number in lower case.

    Args:
        path: The device-tree serial number file.
        fallback: Returned when the file is missing or unreadable, so a dev
            machine still has an ID (the agent passes ``NODE_NAME``).

    Returns:
        The serial with whitespace and NUL characters removed, lower case;
        ``fallback`` when there is no usable serial.
    """
    try:
        with open(path, "rb") as serial_file:
            raw = serial_file.read()
    except OSError:
        return fallback
    text = raw.decode("ascii", errors="ignore")
    serial = "".join(ch for ch in text if not ch.isspace() and ch != "\x00")
    return serial.lower() or fallback


def new_pairing_code():
    """Return a new random pairing code in the form ``XXXXX-XXXXX``."""

    def group():
        return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_GROUP_LENGTH))

    return f"{group()}-{group()}"


def _normalise_code(code):
    return _NOT_CODE_CHARS.sub("", code or "").upper()


def code_matches(expected, given):
    """Return True when ``given`` is the pairing code ``expected``.

    Case, dashes and spaces are ignored. An empty ``expected`` never matches,
    so a Node with no code set cannot be paired. The comparison takes the
    same time wherever the codes differ.
    """
    wanted = _normalise_code(expected)
    if not wanted:
        return False
    return hmac.compare_digest(
        wanted.encode("utf-8"), _normalise_code(given).encode("utf-8")
    )


@dataclass
class Pairing:
    """The Core a Node is paired with."""

    core_id: str
    token: str
    led_color: str
    paired_at: str


class PairingFile:
    """The pairing record on disk."""

    def __init__(self, path):
        self.path = path

    def load(self):
        """Return the saved ``Pairing``, or None.

        None means the Node is not paired: the file is missing, or it is
        corrupt (which is logged, so a damaged record is not silent).
        """
        try:
            with open(self.path, encoding="utf-8") as pairing_file:
                data = json.load(pairing_file)
        except FileNotFoundError:
            LOG.info("no pairing file at %s", self.path)
            return None
        except (OSError, ValueError) as error:
            LOG.warning("pairing file %s is unreadable: %s", self.path, error)
            return None
        try:
            return Pairing(
                core_id=data["core_id"],
                token=data["token"],
                led_color=data["led_color"],
                paired_at=data["paired_at"],
            )
        except (KeyError, TypeError) as error:
            LOG.warning("pairing file %s is corrupt: %r", self.path, error)
            return None

    def save(self, record):
        """Write ``record`` atomically with mode 600."""
        folder = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(folder, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=folder, prefix=".pairing-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                json.dump(asdict(record), tmp_file)
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, self.path)
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    def clear(self):
        """Delete the pairing record; a missing file is fine."""
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass
