"""Read the protocol decoders this Node's sigrok can run.

Module: decoders
Purpose: Ask sigrok-cli which protocol decoders it has, with each decoder's
    channels and options, so Core can offer exactly those decoders (D-40).
Owner: node

The catalog comes from three sigrok-cli calls: ``-V`` for the versions, ``-L``
for the decoder ids, and ``-P id1,id2,... --show`` for their descriptions.
Only decoders that take logic input are kept: stacked decoders such as
``eeprom24xx`` need another decoder's output and cannot run on a wire.

Some decoders crash sigrok-cli (``cc1101`` segfaults in 0.7.2). The combined
``--show`` stops at the crashing one, so the reader skips it and asks again for
the rest. The parsers are pure functions; tests feed them recorded output.

When sigrok-cli cannot be run, ``builtin_catalog`` gives the UART, SPI and I2C
descriptions recorded from sigrok-cli 0.7.2 (``decoders_builtin.json``), so a
laptop without sigrok still shows the decoders sr2es knows.
"""

import json
import logging
import os
import re
import shutil
import subprocess
import threading

LOG = logging.getLogger("node_agent.decoders")

HERE = os.path.dirname(os.path.abspath(__file__))
BUILTIN_FILE = os.path.join(HERE, "decoders_builtin.json")
CALL_TIMEOUT_S = 120

_LIST_LINE_RE = re.compile(r"^\s{2}(?P<id>[\w.-]+)\s+(?P<name>.+?)\s*$")
_CHANNEL_RE = re.compile(r"^- (?P<id>[\w.-]+) \((?P<name>[^)]*)\): ?(?P<desc>.*)$")
_OPTION_RE = re.compile(r"^- (?P<id>[\w.-]+): (?P<body>.*)$")
_OPTION_BODY_RE = re.compile(r"^(?P<desc>.*) \((?P<values>[^()]*default [^()]*)\)$")
_VALUE_TOKEN_RE = re.compile(r"'[^']*'|[^,]+")


def parse_value(text):
    """One option value as sigrok prints it: ``'none'``, ``8`` or ``1.0``.

    Returns:
        A str for quoted text, an int or float for numbers, else the text.
    """
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] == "'":
        return text[1:-1]
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def parse_option(line):
    """One ``- id: desc (choices..., default x)`` line, or None.

    Returns:
        ``{"id", "desc", "default", "values"}``; ``values`` is None when the
        option takes any value.
    """
    m = _OPTION_RE.match(line)
    if not m:
        return None
    body = m.group("body")
    inner = _OPTION_BODY_RE.match(body)
    if not inner:
        return {
            "id": m.group("id"),
            "desc": body.strip(),
            "default": None,
            "values": None,
        }
    tokens = [
        t.strip() for t in _VALUE_TOKEN_RE.findall(inner.group("values")) if t.strip()
    ]
    default = None
    values = []
    for token in tokens:
        if token.startswith("default "):
            default = parse_value(token[len("default ") :])
        else:
            values.append(parse_value(token))
    return {
        "id": m.group("id"),
        "desc": inner.group("desc").strip(),
        "default": default,
        "values": values or None,
    }


def parse_version(text):
    """``sigrok-cli -V`` -> ``{"sigrok_cli", "libsigrokdecode"}`` (None when missing)."""
    cli = re.search(r"^sigrok-cli (\S+)", text, re.MULTILINE)
    srd = re.search(r"libsigrokdecode (\d[\w.]*)", text)
    return {
        "sigrok_cli": cli.group(1) if cli else None,
        "libsigrokdecode": srd.group(1) if srd else None,
    }


def parse_list(text):
    """``sigrok-cli -L`` -> the decoder ids, in sigrok's order."""
    ids = []
    inside = False
    for line in text.splitlines():
        if line.startswith("Supported protocol decoders"):
            inside = True
            continue
        if inside:
            if not line.strip():
                break
            m = _LIST_LINE_RE.match(line)
            if m:
                ids.append(m.group("id"))
    return ids


def _sections(block):
    """Split one decoder's ``--show`` text into ``{heading: [lines]}``."""
    sections = {}
    current = None
    for line in block.splitlines():
        if line.startswith("Documentation:"):
            break
        if line.endswith(":") and not line.startswith("-"):
            current = line[:-1]
            sections[current] = []
            continue
        head, sep, rest = line.partition(": ")
        if (
            sep
            and not line.startswith("-")
            and head in ("ID", "Name", "Long name", "Description")
        ):
            sections[head] = [rest]
            current = None
            continue
        if current is not None:
            sections[current].append(line)
    return sections


def parse_show(text):
    """``sigrok-cli -P a,b --show`` -> one record per decoder, in order.

    Each record is ``{"id", "name", "long_name", "inputs", "channels",
    "options"}``. A channel is ``{"id", "name", "desc", "required"}``.
    """
    blocks = re.split(r"^(?=ID: )", text, flags=re.MULTILINE)
    decoders = []
    for block in blocks:
        if not block.startswith("ID: "):
            continue
        sections = _sections(block)
        channels = []
        for heading, required in (
            ("Required channels", True),
            ("Optional channels", False),
        ):
            for line in sections.get(heading, []):
                m = _CHANNEL_RE.match(line)
                if m:
                    channels.append(
                        {
                            "id": m.group("id"),
                            "name": m.group("name"),
                            "desc": m.group("desc").strip(),
                            "required": required,
                        }
                    )
        options = [o for o in map(parse_option, sections.get("Options", [])) if o]
        inputs = [
            line[2:].strip()
            for line in sections.get("Possible decoder input IDs", [])
            if line.startswith("- ")
        ]
        decoders.append(
            {
                "id": sections["ID"][0].strip(),
                "name": (sections.get("Name") or [""])[0].strip(),
                "long_name": (sections.get("Long name") or [""])[0].strip(),
                "inputs": inputs,
                "channels": channels,
                "options": options,
            }
        )
    return decoders


def logic_decoders(decoders):
    """Keep the decoders that run on wires: input ``logic`` and a channel."""
    kept = []
    for decoder in decoders:
        if "logic" not in decoder["inputs"] or not decoder["channels"]:
            continue
        kept.append({k: v for k, v in decoder.items() if k != "inputs"})
    return kept


def _run(command):
    """Run sigrok-cli; return ``(returncode, stdout)``. stderr is dropped:
    decoders print SyntaxWarnings there."""
    out = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=CALL_TIMEOUT_S,
        check=False,
    )
    return out.returncode, out.stdout.decode("utf-8", errors="replace")


def show_all(ids, sigrok="sigrok-cli", run=_run):
    """Describe every decoder in ``ids``, skipping any that crash sigrok-cli.

    Returns:
        ``(decoders, skipped)``: parsed records, and the ids left out.
    """
    decoders = []
    skipped = []
    remaining = list(ids)
    while remaining:
        code, out = run([sigrok, "-P", ",".join(remaining), "--show"])
        parsed = parse_show(out)
        if code == 0:
            decoders += parsed
            break
        # A crash loses what sigrok-cli had not flushed yet, and the last
        # block printed may be cut short: keep all but that block, then try
        # the next missing decoders one by one until the crashing one is found.
        parsed = parsed[:-1]
        decoders += parsed
        seen = {d["id"] for d in parsed}
        rest = [i for i in remaining if i not in seen]
        while rest:
            code, out = run([sigrok, "-P", rest[0], "--show"])
            single = parse_show(out)
            if code == 0 and single:
                decoders += single
                rest = rest[1:]
                continue
            LOG.warning("sigrok-cli failed to describe decoder %s; skipped", rest[0])
            skipped.append(rest[0])
            rest = rest[1:]
            break
        remaining = rest
    return decoders, skipped


def builtin_catalog(reason):
    """The recorded UART, SPI and I2C catalog, for a Node without sigrok-cli."""
    with open(BUILTIN_FILE, encoding="utf-8") as handle:
        catalog = json.load(handle)
    catalog["source"] = "builtin"
    catalog["reason"] = reason
    return catalog


def read_catalog(sigrok="sigrok-cli", run=_run):
    """Ask sigrok-cli for its decoders.

    Returns:
        ``{"source": "sigrok-cli", "sigrok_cli", "libsigrokdecode",
        "decoders": [...], "skipped": [...]}``, or the builtin catalog with
        ``source: "builtin"`` and a ``reason`` when sigrok-cli cannot be run.
    """
    try:
        code, version_text = run([sigrok, "-V"])
        if code != 0:
            return builtin_catalog(f"{sigrok} -V exited with {code}")
        _, list_text = run([sigrok, "-L"])
        ids = parse_list(list_text)
        if not ids:
            return builtin_catalog(f"{sigrok} -L listed no decoders")
        decoders, skipped = show_all(ids, sigrok, run)
    except (OSError, subprocess.SubprocessError) as error:
        return builtin_catalog(f"cannot run {sigrok}: {error}")
    catalog = parse_version(version_text)
    catalog["source"] = "sigrok-cli"
    catalog["decoders"] = sorted(logic_decoders(decoders), key=lambda d: d["id"])
    catalog["skipped"] = skipped
    return catalog


def capability_record(catalog):
    """The ``sigrok`` capability record Core reads the decoders from (D-40)."""
    builtin = catalog.get("source") == "builtin"
    name = (
        "Built-in decoder list"
        if builtin
        else f"sigrok-cli {catalog.get('sigrok_cli')}"
    )
    detail = {
        "source": catalog.get("source"),
        "sigrok_cli": catalog.get("sigrok_cli"),
        "libsigrokdecode": catalog.get("libsigrokdecode"),
        "decoders": catalog.get("decoders", []),
    }
    if catalog.get("skipped"):
        detail["skipped"] = catalog["skipped"]
    if builtin:
        detail["reason"] = catalog.get("reason")
    return {
        "id": "sigrok",
        "kind": "decoders",
        "name": name,
        "available": True,
        "capture_supported": True,
        "detail": detail,
    }


def by_id(catalog):
    """``{decoder id: record}`` for a catalog."""
    return {d["id"]: d for d in catalog.get("decoders", [])}


class CatalogCache:
    """Reads the catalog once and again only when the sigrok-cli binary changes.

    Reading takes a second or more on a Pi, so the capability scan, which runs
    every 2 s, calls ``get`` and pays only once.

    Args:
        sigrok: The sigrok-cli command (``SIGROK_CLI`` in node.conf).
        reader: ``(sigrok) -> catalog``; ``read_catalog`` by default.
    """

    def __init__(self, sigrok="sigrok-cli", reader=read_catalog):
        self.sigrok = sigrok
        self.reader = reader
        self._lock = threading.Lock()
        self._key = object()
        self._catalog = None

    def _binary_key(self):
        path = shutil.which(self.sigrok)
        if not path:
            return None
        try:
            stat = os.stat(path)
        except OSError:
            return None
        return (path, stat.st_mtime_ns, stat.st_size)

    def get(self):
        """The catalog, read again if sigrok-cli was installed or changed."""
        with self._lock:
            key = self._binary_key()
            if self._catalog is None or key != self._key:
                self._catalog = self.reader(self.sigrok)
                self._key = key
                LOG.info(
                    "decoder catalog: %d decoders from %s",
                    len(self._catalog.get("decoders", [])),
                    self._catalog.get("source"),
                )
            return self._catalog
