#!/usr/bin/env python3
"""
Decode captures and forward event documents to Fluent Bit.

Module: sr2es
Purpose: Decode pi5la captures and forward event documents to Fluent Bit.
Owner: node

    capture (.sr, or a monitor session directory)
        -> decode with sigrok-cli, or none at all for --protocol raw
        -> events grouped into messages by idle gap
        -> one document per message, written as NDJSON
        -> optional HTTP forwarding to Fluent Bit: each burst's events as one
           JSON array per request, split only above FLUENT_BIT_MAX_REQUEST_BYTES

The protocol is declared by whoever ran the capture, never guessed here. When
the Node agent started the capture, the session folder holds capture_plan.json
(D-34, D-35): every bus in it (UART rx and tx, SPI, I2C, raw) is decoded from
each burst by one generic sigrok runner and a description per protocol
(BUS_DECODERS), and each event carries its bus_name and direction. Without a
plan, pi5la records one protocol in each burst's sidecar, and --protocol says it
for a capture made some other way: "uart" decodes; "raw" ships a burst
undecoded, so a bus nothing understands still gets timestamped and stored.

Document fields, in this order:

    timestamp     date_nanos, when the message's first bit was sampled
    node_id       the Node that captured it: --node-id, else NODE_NAME from the
                  environment or node.conf; left out when empty
    session_id    the monitor session folder's name (mon-20260921-112520), or
                  the capture file's name for a single .sr capture. A burst file
                  named burst-NNNN.sr belongs to its folder's session, so
                  sending one burst by hand gives the same session_id as --ship
    dut_id        the device under test: the burst's sidecar, else --dut-id,
                  else DUT_ID from the environment or node.conf; left out when
                  empty
    event_type    "onboard"
    protocol      "UART", "RAW", ...
    duration      nanoseconds from the first bit to the last
    length_bytes  bytes in the message
    payload_hex   the message's bytes, lowercase hex (UART only)
    psf           flat: a common core (channel, gpio, file, burst, samples,
                  clock state, first_edge_time_ns) plus the declared protocol's
                  own fields (baud_rate and friends for UART, edges and
                  active_channels for raw), and last psf.event_id

psf.event_id is the SHA-256 of the canonical document without psf.event_id
itself, so it covers node_id, session_id and dut_id and is the same every time
the same capture is decoded. It sits inside psf because the Core index's
top-level mapping is strict and psf is a flattened field. An event file written
by an older sr2es with a top-level event_id is converted on read: the value
moves into psf.

A DUT ID is 1-64 characters of A-Z a-z 0-9 . _ : -, the rule pi5la and the
test page also apply. ``--dut-id ""`` means no DUT ID for this run, even when
DUT_ID is set in the environment or node.conf; a burst's sidecar still wins,
so a resend keeps the DUT ID the burst was captured with.

Absolute time comes from the sidecar pi5la writes beside every capture
(``<capture>.sr.meta.json``, or burst-NNNN.sr.meta.json in a monitor session), which
carries integer nanoseconds so a timestamp is not rounded to the ~240 ns a
double can hold at today's epoch values.

    --ship DIR  is how pi5la hands over a burst the instant it closes: it takes
    whatever in DIR has not been acknowledged yet, decodes and forwards it,
    deletes what Fluent Bit accepted, and leaves the rest for another retry.
    Each decoded burst also gets a small burst-NNNN.sr.preview.json with its
    first PREVIEW_MAX_BYTES bytes, kept like the sidecar, so the test page can
    show a burst's bytes after its .sr and .ndjson are gone.

A burst's events go to Fluent Bit as one JSON array per request, which its HTTP
input turns into one record per element. A burst whose array would pass
FLUENT_BIT_MAX_REQUEST_BYTES is split into several requests, in event order;
an event is never split. A burst counts as accepted only when every request got
a 2xx answer. If one fails, the whole burst is sent again later, which is safe:
each event carries the same psf.event_id every time, for Core to index it under.

FLUENT_BIT_URL, NODE_NAME and DUT_ID are read from the environment or node.conf,
with the command-line flag taking precedence. Elasticsearch credentials and
indexing stay on Core.

Examples:

    sr2es.py capture.sr --baud 115200
    sr2es.py captures/mon-test --channel 0
    sr2es.py --ship captures/mon-test --fluent-bit-url "http://<core-host>:9880/"
    sr2es.py capture.sr --node-id bench-node --dut-id ""
"""

import argparse
import datetime
import glob
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

PROTOCOL = "UART"            # uppercase, like the "TCP" documents in the index
EVENT_TYPE = "onboard"       # what the index's existing UART documents use
DEFAULT_UART_TYPE = "TTL-3V3"   # what the 74LVC245 buffer feeds the Pi
MAX_PAYLOAD_HEX = 64 * 1024      # 32 kB of bytes; longer messages are truncated
MAX_TEXT = 2000                  # psf.text stays well under the 8191 ignore_above
DEFAULT_GAP_BYTES = 10.0         # idle byte-times that end a message
STALE_LOCK_S = 600               # a lock older than this was left by a dead shipper
SHIPPED_LOG = "shipped.ndjson"   # audit trail of events accepted by Fluent Bit
PREVIEW_MAX_BYTES = 256          # bytes kept per burst in <burst>.sr.preview.json
FLUENT_BIT_TIMEOUT_S = 15
FLUENT_BIT_RETRIES = 3          # attempts per request, the first one included
# Largest JSON array per request. Fluent Bit's HTTP input buffer is 1 MiB
# (Buffer_Max_Size 1M) and one event can carry 64 KiB of payload hex.
FLUENT_BIT_MAX_REQUEST_BYTES = 512 * 1024
RETRY_BASE_SECONDS = 0.5
DEFAULT_NODE_ID = "wiresploit-node"   # NODE_NAME's default, outside a Node folder
DUT_ID_MAX = 64
DUT_ID_RE = re.compile(r"[A-Za-z0-9._:-]{1,%d}" % DUT_ID_MAX)
BURST_FILE_RE = re.compile(r"^burst-\d+\.sr$")

# psf keys every document carries, whatever the protocol. A protocol's own
# fields sit beside these, flat, so nothing here may be shadowed.
CORE_FIELDS = (
    "channel", "gpio", "port", "file", "burst", "byte_count", "text", "error",
    "start_sample", "end_sample", "samplerate_hz", "gap_before_s",
    "first_edge_time_ns", "clock_synchronised", "clock_max_error_us",
    "clock_drift_ns", "time_source", "errors", "payload_truncated", "event_id",
)

# Sidecar keys passed straight into psf. Everything else in a sidecar is either
# used directly (rates, samples) or is provenance the document does not need.
PASSTHROUGH_FIELDS = (
    "burst", "gap_before_s", "first_edge_time_ns",
    "clock_synchronised", "clock_max_error_us", "clock_drift_ns",
)

# sigrok-cli --protocol-decoder-samplenum prints either
#   "1234-5678 uart-1: 6a"            (0.7: no class name)
#   "1234-5678 uart-1: rx-data: 6a"   (with the class)
# so the class is optional.
ANNOTATION_RE = re.compile(
    r"^(?P<start>\d+)-(?P<end>\d+)\s+(?P<decoder>[\w-]+):\s+"
    r"(?:(?P<cls>[a-z][\w-]*):\s+)?(?P<text>.*)$")
HEX_RE = re.compile(r"\b[0-9A-Fa-f]{2}\b")
ERROR_TEXT_RE = re.compile(r"error|break|parity|framing", re.I)
UTC_TIMESTAMP_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,9})?Z$")


class Error(Exception):
    """Raised for bad input, decoder failures, or forwarding errors."""

    def __init__(self, message, retryable=False):
        super().__init__(message)
        self.retryable = retryable


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Treat redirects as rejection so they cannot masquerade as acceptance."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# --------------------------------------------------------------------------
# capture metadata


def meta_start_ns(meta, fallback_key="start_time"):
    """
    A capture's start, in integer nanoseconds.

    pi5la writes start_time_ns for exactly this reason: a double holds only
    ~240 ns at today's epoch values, which is coarser than a sample at 50 MSa/s
    and coarser than a bit on a fast bus. The float is still read for captures
    made before the sidecar carried nanoseconds.
    """
    if meta.get("start_time_ns") is not None:
        return int(meta["start_time_ns"])
    return epoch_nanos(float(meta[fallback_key]))


def psf_from_meta(meta):
    """The sidecar fields that belong in a document, as psf keys."""
    extra = {k: meta[k] for k in PASSTHROUGH_FIELDS if meta.get(k) is not None}
    for key in ("protocol", "decode_channel", "baud", "edges", "active_channels",
                "samples", "dut_id", "channels", "base_gpio"):
        if meta.get(key) is not None:
            extra["_" + key] = meta[key]       # consumed below, not emitted as-is
    return extra


def load_sidecar(sr_path):
    """burst-NNNN.sr / capture.sr -> its .meta.json, or None if there is none."""
    try:
        with open(sr_path + ".meta.json") as f:
            return json.load(f)
    except OSError:
        return None
    except ValueError as e:
        raise Error("%s.meta.json is malformed: %s" % (sr_path, e))


def load_meta(path):
    """
    Where a capture starts in wall-clock time and how fast it was sampled.

    Returns a list of (sr_path, start_ns, samplerate_hz, psf_extra); one entry
    for a .sr file, one per burst for a monitor session directory.

    A monitor session prefers each burst's own sidecar over index.json: the
    sidecar is written once, after that burst's .sr is final, whereas index.json
    is rewritten on every burst and so can be read mid-write.
    """
    if os.path.isdir(path):
        items = []
        for sr_path in sorted(glob.glob(os.path.join(path, "burst-*.sr"))):
            meta = load_sidecar(sr_path)
            if meta:
                items.append((sr_path, meta_start_ns(meta),
                              float(meta["samplerate_hz"]), psf_from_meta(meta)))
        if items:
            return items

        # No sidecars: an older session, described only by index.json.
        index_path = os.path.join(path, "index.json")
        try:
            with open(index_path) as f:
                index = json.load(f)
        except OSError as e:
            raise Error("cannot read %s: %s" % (index_path, e))
        rate = float(index["samplerate_hz"])
        # The DUT ID is recorded once for the session, not per burst entry.
        session = {"dut_id": index["dut_id"]} if "dut_id" in index else {}
        for burst in index.get("bursts", []):
            items.append((
                os.path.join(path, burst["file"]),
                meta_start_ns(burst),
                rate,
                psf_from_meta(dict(burst, burst=burst["file"], **session)),
            ))
        if not items:
            raise Error("%s has no bursts" % path)
        return items

    meta = load_sidecar(path)
    if meta:
        try:
            return [(path, meta_start_ns(meta), float(meta["samplerate_hz"]),
                     psf_from_meta(meta))]
        except (KeyError, ValueError) as e:
            raise Error("%s.meta.json is malformed: %s" % (path, e))

    # No sidecar (an older capture): fall back to the file's modification time
    # and ask sigrok for the rate. The timestamps are then approximate.
    rate = samplerate_of(path)
    sys.stderr.write("warning: no %s.meta.json, using the file's mtime; timestamps are "
                     "approximate\n" % os.path.basename(path))
    return [(path, epoch_nanos(os.path.getmtime(path)), rate, {"time_source": "mtime"})]


def samplerate_of(path, sigrok="sigrok-cli"):
    """Sample rate from the .sr metadata, via sigrok-cli -i FILE --show."""
    try:
        out = subprocess.run([sigrok, "-i", path, "--show"], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=60).stdout.decode(
                                 "utf-8", "replace")
    except (OSError, subprocess.SubprocessError) as e:
        raise Error("cannot run %s: %s" % (sigrok, e))
    m = re.search(r"samplerate:\s*([\d.]+)\s*(k|M|G)?Hz", out, re.I)
    if not m:
        raise Error("cannot read the sample rate from %s" % path)
    scale = {"k": 1e3, "M": 1e6, "G": 1e9}.get(m.group(2) or "", 1.0)
    return float(m.group(1)) * scale


# --------------------------------------------------------------------------
# decoding


_ANNOTATION_CACHE = {}
# Error-ish classes worth keeping, if this sigrok build has them. Names differ
# between versions, so they are matched against what the decoder reports.
ERROR_CLASSES = ("rx-packet-error", "rx-parity-err", "rx-break", "error", "warning")


def uart_classes(sigrok="sigrok-cli"):
    """
    Annotation classes this sigrok's UART decoder actually has.

    Class names vary between versions (0.7's uart has no rx-packet-error, for
    example), and naming a missing one makes sigrok-cli fail outright, so ask
    it rather than assume.
    """
    if sigrok in _ANNOTATION_CACHE:
        return _ANNOTATION_CACHE[sigrok]
    try:
        out = subprocess.run([sigrok, "-P", "uart", "--show"], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT,
                             timeout=60).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError) as e:
        raise Error("cannot run %s: %s" % (sigrok, e))
    available = set(re.findall(r"^\s*-?\s*([a-z0-9][a-z0-9-]*):", out, re.M))
    wanted = ["rx-data"] + [c for c in ERROR_CLASSES if c in available]
    if "rx-data" not in available:
        wanted = ["rx-data"]          # trust the default name and let sigrok complain
    _ANNOTATION_CACHE[sigrok] = wanted
    return wanted


def decode_uart(path, channel, baud, base_gpio=2, sigrok="sigrok-cli"):
    """Run sigrok-cli and return its annotation lines."""
    argv = [
        sigrok, "-i", path,
        "-P", "uart:rx=GPIO%d:baudrate=%d:format=hex" % (base_gpio + channel, baud),
        "-A", "uart=" + ":".join(uart_classes(sigrok)),
        "--protocol-decoder-samplenum",
    ]
    try:
        done = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=600)
    except (OSError, subprocess.SubprocessError) as e:
        raise Error("cannot run %s: %s" % (sigrok, e))
    if done.returncode != 0:
        raise Error("sigrok-cli failed: %s" %
                    done.stderr.decode("utf-8", "replace").strip()[:400])
    return done.stdout.decode("utf-8", "replace").splitlines()


def parse_annotations(lines):
    """
    Annotation lines -> [{start, end, byte, error}], in sample order.

    Unparsable lines are skipped: sigrok prints headers and other classes too.
    """
    events = []
    for line in lines:
        m = ANNOTATION_RE.match(line.strip())
        if not m:
            continue
        text = m.group("text").strip()
        cls = m.group("cls") or ""
        hexes = HEX_RE.findall(text)
        # Without a class name, an error shows only in the text ("frame error").
        is_error = bool(ERROR_TEXT_RE.search(cls)) or (not hexes and
                                                       bool(ERROR_TEXT_RE.search(text)))
        if not hexes and not is_error:
            continue
        events.append({
            "start": int(m.group("start")),
            "end": int(m.group("end")),
            "byte": int(hexes[0], 16) if hexes else None,
            "error": is_error,
            "text": text,
        })
    events.sort(key=lambda e: e["start"])
    return events


def group_messages(events, gap_samples):
    """Split the byte stream wherever the line is idle for longer than gap_samples."""
    messages = []
    current = []
    for event in events:
        if current and event["start"] - current[-1]["end"] > gap_samples:
            messages.append(current)
            current = []
        current.append(event)
    if current:
        messages.append(current)
    return messages


# --------------------------------------------------------------------------
# documents


def epoch_nanos(epoch_seconds):
    """
    Seconds since the epoch -> integer nanoseconds.

    A double holds only ~240 ns of resolution at 2026 epoch values, which is
    coarser than one sample at 50 MSa/s, so everything downstream works in
    integers. The sidecar carries microseconds, so that is the real limit on
    the capture's start time; sample offsets stay exact.
    """
    return int(round(epoch_seconds * 1e6)) * 1000


def iso_nanos(nanos):
    """Return a zero-padded UTC ISO-8601 timestamp with nanosecond precision."""
    whole, rest = divmod(int(nanos), 1000000000)
    stamp = datetime.datetime.fromtimestamp(whole, datetime.timezone.utc)
    value = "%04d-%02d-%02dT%02d:%02d:%02d.%09dZ" % (
        stamp.year, stamp.month, stamp.day, stamp.hour, stamp.minute, stamp.second,
        rest)
    return validate_timestamp(value)


def validate_timestamp(timestamp):
    """Validate a zero-padded UTC ISO-8601 timestamp accepted by date_nanos.

    Timestamps are not repaired or replaced. Invalid values fail before an
    event is sent, preserving the source time and the local retry files.
    """
    if not isinstance(timestamp, str) or not UTC_TIMESTAMP_RE.fullmatch(timestamp):
        raise Error(
            "timestamp must be UTC ISO 8601 with zero-padded date/time fields, "
            "up to 9 fractional digits, and a trailing Z; got %r" % timestamp)
    try:
        datetime.datetime.strptime(timestamp[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError as e:
        raise Error("invalid UTC timestamp %r: %s" % (timestamp, e))
    return timestamp


def printable(payload):
    """Render bytes as readable text for psf.text.

    Printable ASCII is kept, newline, carriage return and tab become escapes,
    and every other byte becomes ``\\xNN``.

    Args:
        payload: The message's bytes.

    Returns:
        The text, cut to MAX_TEXT characters.
    """
    out = []
    for b in payload:
        if b == 0x0a:
            out.append("\\n")
        elif b == 0x0d:
            out.append("\\r")
        elif b == 0x09:
            out.append("\\t")
        elif 0x20 <= b < 0x7f:
            out.append(chr(b))
        else:
            out.append("\\x%02x" % b)
    return "".join(out)[:MAX_TEXT]


def core_psf(opts, extra):
    """The psf keys every document carries, whatever is on the bus."""
    psf = {
        "channel": opts.channel,
        "gpio": opts.base_gpio + opts.channel,
        "port": opts.port or ("ch%d" % opts.channel),
        "file": os.path.basename(opts.current_file),
    }
    psf.update({k: v for k, v in extra.items()
                if not k.startswith("_") and v is not None})
    return psf


def uart_fields(opts, extra):
    """UART's own psf fields, as that bus describes itself."""
    return {
        "uart_type": opts.uart_type,
        "baud_rate": extra.get("_baud") or opts.baud,
        "data_bits": 8,
        "parity": "none",
        "stop_bits": 1,
    }


# --------------------------------------------------------------------------
# protocols
#
# The bus is declared before a capture runs and recorded with every burst, so
# nothing here has to guess. Adding I2C or SPI means adding an entry: a decoder
# command line, the annotation classes to ask for, how to group events into
# messages, and the psf fields that bus describes itself with.


class ProtocolSpec:
    """How one declared protocol is decoded and described.

    Adding a bus means adding a PROTOCOLS entry built from one of these.

    Args:
        name: Uppercase protocol name, the document's ``protocol`` field.
        decode: ``(path, opts) -> annotation lines``; None ships the burst raw.
        group: ``(events, opts, rate_hz) -> [[event, ...]]``, one list per message.
        fields: ``(opts, extra) -> dict`` of the protocol's own psf fields.
    """

    def __init__(self, name, decode=None, group=None, fields=None):
        self.name = name                # uppercase, the document's "protocol"
        self.decode = decode            # (path, opts) -> annotation lines; None = raw
        self.group = group              # (events, opts, rate_hz) -> [[event, ...]]
        self.fields = fields or (lambda opts, extra: {})


def _uart_decode(path, opts):
    # documents_for sets opts.channel and opts.baud from the burst's sidecar.
    return decode_uart(path, opts.channel, opts.baud, opts.base_gpio, opts.sigrok)


def _uart_group(events, opts, rate_hz):
    gap_samples = opts.gap_bytes * 10.0 / opts.baud * rate_hz   # 10 bits per byte
    return group_messages(events, gap_samples)


def _raw_fields(opts, extra):
    fields = {}
    if extra.get("_edges") is not None:
        fields["edges"] = extra["_edges"]
    if extra.get("_active_channels") is not None:
        fields["active_channels"] = extra["_active_channels"]
    return fields


PROTOCOLS = {
    "uart": ProtocolSpec("UART", decode=_uart_decode, group=_uart_group,
                         fields=uart_fields),
    "raw": ProtocolSpec("RAW", fields=_raw_fields),
}

# psf is flat, so a protocol field that shadowed a core one would silently
# replace it. Fail at import instead of in production.
for _name, _spec in PROTOCOLS.items():
    class _Probe:
        channel = 0
        base_gpio = 2
        baud = 115200
        port = None
        uart_type = DEFAULT_UART_TYPE
    _clash = set(_spec.fields(_Probe(), {})) & set(CORE_FIELDS)
    assert not _clash, "protocol %s shadows core psf field(s): %s" % (_name, _clash)


# --------------------------------------------------------------------------
# capture plans: every bus of a burst (D-34, POC 3)
#
# The Node agent writes capture_plan.json into the session folder before pi5la
# starts. It lists the channels that are on and the buses they form. When a
# burst's folder has one, every bus in it is decoded from the same burst, and
# the sidecar's single protocol is not used.
#
# Decoding is one generic sigrok runner driven by a description per protocol
# (BUS_DECODERS) for UART, SPI and I2C. Any other sigrok decoder the Node
# offers (D-40) is decoded by generic_messages: its annotations, grouped by
# idle gaps, go into psf. A description is only needed for richer events.
#
# Plan version 2 (D-40) holds sigrok's own option ids, checked and filled in
# by the agent, and passed to sigrok-cli as they are. Version 1 plans use the
# older names and are converted on read (legacy_options).

PLAN_FILE_NAME = "capture_plan.json"
PLAN_VERSION = 2
PLAN_VERSIONS = (1, 2)
GENERIC_MAX_ANNOTATIONS = 64     # annotation texts kept per generic event
I2C_LINE_RE = re.compile(
    r"^(?P<kind>Start|Repeat start|Stop|ACK|NACK|Address (?:read|write)|"
    r"Data (?:read|write))(?::\s*(?P<value>[0-9A-Fa-f]{2}))?", re.IGNORECASE)


class Stream:
    """One sigrok run over a bus: the annotation classes that carry one
    direction's data and errors.

    sigrok-cli 0.7 prints annotations without their class, so each direction
    is asked for in its own run and its direction is known from that.

    Args:
        direction: The value of psf.direction, for example "rx" or "mosi".
        wire: The plan wire this direction needs, or None for always.
        classes: Annotation classes to ask for.
        classes_with: ``{wire: classes}`` used instead when that wire is in
            the plan, for example SPI's whole-transfer classes when CS is.
    """

    def __init__(self, direction, wire, classes, classes_with=None):
        self.direction = direction
        self.wire = wire
        self.classes = classes
        self.classes_with = classes_with or {}

    def classes_for(self, wires):
        for wire, classes in self.classes_with.items():
            if wire in wires:
                return classes
        return self.classes


class BusDecoder:
    """How one protocol is decoded with sigrok and described in psf.

    Args:
        name: The document's ``protocol`` field, for example "SPI".
        decoder: sigrok's decoder id.
        pins: Plan wire type -> sigrok channel name.
        options: ``(plan options) -> {sigrok option: value}``.
        streams: The sigrok runs to make (one per direction).
        fields: ``(bus) -> dict`` of the protocol's own psf fields.
        messages: ``(lines, stream, bus) -> [message]``; None groups
            bytes by idle gap. A message is a dict with ``start``, ``end``,
            ``payload`` (bytes), ``errors`` (list) and ``fields`` (dict).
    """

    def __init__(self, name, decoder, pins, options, streams, fields, messages=None):
        self.name = name
        self.decoder = decoder
        self.pins = pins
        self.options = options
        self.streams = streams
        self.fields = fields
        self.messages = messages


def parse_lines(lines):
    """sigrok annotation lines -> [{start, end, text, bytes, error}], in order.

    A line holding hex bytes gives them all (SPI transfers print several); a
    line with no bytes is kept only when it reads like an error.
    """
    out = []
    for line in lines:
        m = ANNOTATION_RE.match(line.strip())
        if not m:
            continue
        text = m.group("text").strip()
        words = text.split()
        data = [int(w, 16) for w in words if HEX_RE.fullmatch(w)]
        is_bytes = bool(words) and len(data) == len(words)
        if not is_bytes and not ERROR_TEXT_RE.search(text):
            continue
        out.append({
            "start": int(m.group("start")),
            "end": int(m.group("end")),
            "text": text,
            "bytes": data if is_bytes else [],
            "error": not is_bytes,
        })
    out.sort(key=lambda e: (e["start"], e["end"]))
    return out


def gap_messages(lines, stream, bus, gap_bytes=DEFAULT_GAP_BYTES):
    """Group decoded bytes into messages wherever the line is idle.

    A line with several bytes (an SPI transfer) is a message of its own. Single
    bytes are joined until the silence before the next one is longer than
    ``gap_bytes`` times the typical byte's length in this burst.
    """
    events = parse_lines(lines)
    singles = [e for e in events if len(e["bytes"]) <= 1]
    lengths = sorted(e["end"] - e["start"] for e in singles if e["bytes"])
    typical = lengths[len(lengths) // 2] if lengths else 0
    gap = gap_bytes * typical
    messages, current = [], []

    def close():
        if current and any(e["bytes"] for e in current):
            messages.append({
                "start": current[0]["start"],
                "end": current[-1]["end"],
                "payload": bytes(b for e in current for b in e["bytes"]),
                "errors": [e["text"] for e in current if e["error"]],
                "fields": {},
            })
        current.clear()

    for event in events:
        if len(event["bytes"]) > 1:
            close()
            current.append(event)
            close()
            continue
        if current and event["start"] - current[-1]["end"] > gap:
            close()
        current.append(event)
    close()
    return messages


def i2c_messages(lines, stream, bus):
    """Group I2C annotations into transactions, from Start to Stop.

    The payload is the data bytes; the address, read or write, and the NACK
    count go into psf. A repeated start begins a new transaction.
    """
    messages, current = [], None

    def close(end):
        if current and current["address"] is not None:
            messages.append({
                "start": current["start"],
                "end": end,
                "payload": bytes(current["data"]),
                "errors": [],
                "fields": {
                    "i2c_address": f"0x{current['address']:02X}",
                    "i2c_rw": current["rw"],
                    "i2c_nack_count": current["nacks"],
                },
                "direction": current["rw"],
            })

    for line in sorted(lines, key=_annotation_start):
        m = ANNOTATION_RE.match(line.strip())
        if not m:
            continue
        item = I2C_LINE_RE.match(m.group("text").strip())
        if not item:
            continue
        kind = item.group("kind").lower()
        start, end = int(m.group("start")), int(m.group("end"))
        if kind in ("start", "repeat start"):
            if current:
                close(start)
            current = {"start": start, "address": None, "rw": None, "data": [],
                       "nacks": 0}
        elif current is None:
            continue
        elif kind.startswith("address"):
            current["address"] = int(item.group("value"), 16)
            current["rw"] = "read" if kind.endswith("read") else "write"
        elif kind.startswith("data") and item.group("value"):
            current["data"].append(int(item.group("value"), 16))
        elif kind == "nack":
            current["nacks"] += 1
        elif kind == "stop":
            close(end)
            current = None
    if current:
        close(current["start"])
    return messages


def _annotation_start(line):
    m = ANNOTATION_RE.match(line.strip())
    return (int(m.group("start")), int(m.group("end"))) if m else (0, 0)


def legacy_options(protocol, options):
    """Options of a version 1 plan -> sigrok's names (as the agent's
    decoder_rules.legacy_options; change the two together)."""
    out = dict(options or {})
    if protocol == "uart":
        if "baud" in out:
            out["baudrate"] = out.pop("baud")
        if out.get("stop_bits") == 2:
            out["stop_bits"] = 1.0  # sigrok has no 2.0; rx needs only the first
    elif protocol == "spi":
        if "mode" in out:
            mode = int(out.pop("mode"))
            out["cpol"], out["cpha"] = mode >> 1, mode & 1
        if "bit_order" in out:
            out["bitorder"] = out.pop("bit_order")
        for key in ("bitorder", "cs_polarity"):
            if isinstance(out.get(key), str):
                out[key] = out[key].replace("_", "-")
    elif protocol == "i2c":
        out.pop("address_bits", None)
    return out


def _number(value):
    """1.0 -> 1, so psf keeps whole numbers whole."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _uart_options(o):
    out = dict(o)
    if "stop_bits" in out:
        out["stop_bits"] = f"{float(out['stop_bits']):.1f}"
    out["format"] = "hex"
    return out


def _spi_options(o):
    return dict({"wordsize": 8}, **o)


BUS_DECODERS = {
    "uart": BusDecoder(
        "UART", "uart", {"rx": "rx", "tx": "tx"}, _uart_options,
        [Stream("rx", "rx", ["rx-data", "rx-parity-err", "rx-break", "rx-warnings"]),
         Stream("tx", "tx", ["tx-data", "tx-parity-err", "tx-break", "tx-warnings"])],
        lambda bus: {"baud_rate": bus["options"].get("baudrate", 115200),
                     "data_bits": bus["options"].get("data_bits", 8),
                     "parity": bus["options"].get("parity", "none"),
                     "stop_bits": _number(bus["options"].get("stop_bits", 1))},
    ),
    "spi": BusDecoder(
        "SPI", "spi", {"clk": "clk", "mosi": "mosi", "miso": "miso", "cs": "cs"},
        _spi_options,
        [Stream("mosi", "mosi", ["mosi-data", "warnings"],
                {"cs": ["mosi-transfer", "warnings"]}),
         Stream("miso", "miso", ["miso-data", "warnings"],
                {"cs": ["miso-transfer", "warnings"]})],
        lambda bus: {"spi_mode": 2 * int(bus["options"].get("cpol", 0))
                     + int(bus["options"].get("cpha", 0)),
                     "spi_bit_order": bus["options"].get("bitorder", "msb-first")
                     .replace("-", "_"),
                     "spi_cs_polarity": bus["options"].get("cs_polarity", "active-low")
                     .replace("-", "_")},
    ),
    "i2c": BusDecoder(
        "I2C", "i2c", {"scl": "scl", "sda": "sda"}, dict,
        [Stream(None, None, ["start", "repeat-start", "stop", "ack", "nack",
                             "address-read", "address-write", "data-read",
                             "data-write", "warnings"])],
        lambda bus: {},
        messages=i2c_messages,
    ),
}


def load_plan(sr_path):
    """The capture plan of the session a burst belongs to, or None.

    Raises:
        Error: The plan exists but cannot be read, or is a version this
            sr2es does not know.
    """
    path = os.path.join(os.path.dirname(os.path.abspath(sr_path)), PLAN_FILE_NAME)
    try:
        with open(path) as f:
            plan = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise Error(f"{path} is unreadable: {e}")
    if not isinstance(plan, dict) or plan.get("version") not in PLAN_VERSIONS:
        version = plan.get("version") if isinstance(plan, dict) else None
        raise Error(f"{path}: unknown plan version {version!r}")
    if plan["version"] == 1:
        for bus in plan.get("buses", []):
            bus["options"] = legacy_options(bus.get("protocol"), bus.get("options"))
    return plan


def run_sigrok(path, decoder, pins, options, classes, sigrok):
    """Run one sigrok decoder over a burst and return its annotation lines.

    ``classes`` None asks for every annotation class of the decoder.
    """
    spec = ":".join([decoder] + [f"{k}={v}" for k, v in pins.items()] +
                    [f"{k}={v}" for k, v in options.items()])
    shown = decoder if classes is None else decoder + "=" + ":".join(classes)
    argv = [sigrok, "-i", path, "-P", spec, "-A", shown,
            "--protocol-decoder-samplenum"]
    try:
        done = subprocess.run(argv, capture_output=True, timeout=600, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        raise Error(f"cannot run {sigrok}: {e}")
    if done.returncode != 0:
        reason = done.stderr.decode("utf-8", "replace").strip()[:400]
        raise Error(f"sigrok-cli {decoder} failed: {reason}")
    return done.stdout.decode("utf-8", "replace").splitlines()


def decode_bus(sr_path, bus, base_gpio, sigrok, gap_bytes=DEFAULT_GAP_BYTES):
    """Decode one plan bus of a burst into messages, each with its direction."""
    spec = bus_decoder(bus)
    wires = bus["wires"]
    pins = {spec.pins[w]: f"GPIO{base_gpio + ch}" for w, ch in wires.items()}
    options = spec.options(bus.get("options") or {})
    out = []
    for stream in spec.streams:
        if stream.wire is not None and stream.wire not in wires:
            continue
        lines = run_sigrok(sr_path, spec.decoder, pins, options,
                           stream.classes_for(wires), sigrok)
        if spec.messages:
            found = spec.messages(lines, stream, bus)
        else:
            found = gap_messages(lines, stream, bus, gap_bytes)
        for message in found:
            message.setdefault("direction", stream.direction)
            message["channel"] = wires.get(stream.wire) if stream.wire else \
                _data_channel(bus)
            out.append(message)
    out.sort(key=lambda m: (m["start"], m["end"]))
    return out


def generic_messages(lines, stream, bus, gap_bytes=DEFAULT_GAP_BYTES):
    """Group any decoder's annotations into messages wherever the line is idle.

    For decoders without a description (D-40). Every annotation is kept as
    text in ``psf.annotations``, except single-character ones (bit values),
    which would bury the rest. Lines that are one hex byte make the payload.
    """
    events = []
    for line in lines:
        m = ANNOTATION_RE.match(line.strip())
        if not m:
            continue
        text = m.group("text").strip()
        if m.group("cls"):
            text = f"{m.group('cls')}: {text}"
        events.append({"start": int(m.group("start")), "end": int(m.group("end")),
                       "text": text})
    events.sort(key=lambda e: (e["start"], e["end"]))
    lengths = sorted(e["end"] - e["start"] for e in events)
    typical = lengths[len(lengths) // 2] if lengths else 0
    gap = gap_bytes * max(typical, 1)
    messages, current = [], []

    def close():
        if not current:
            return
        words = [e["text"] for e in current if len(e["text"]) > 1]
        payload = bytes(int(e["text"], 16) for e in current
                        if re.fullmatch(r"[0-9A-Fa-f]{2}", e["text"]))
        errors = [t for t in words if ERROR_TEXT_RE.search(t)]
        messages.append({
            "start": current[0]["start"],
            "end": max(e["end"] for e in current),
            "payload": payload,
            "errors": errors,
            "fields": {
                "decoder": bus["protocol"],
                "annotations": words[:GENERIC_MAX_ANNOTATIONS],
                "annotation_count": len(words),
            },
        })
        current.clear()

    for event in events:
        if current and event["start"] - max(e["end"] for e in current) > gap:
            close()
        current.append(event)
    close()
    return messages


def generic_decoder(bus):
    """A description for a decoder sr2es has none for: one sigrok run with
    every annotation class, the plan's wire ids as sigrok's channel names."""
    return BusDecoder(
        bus.get("decoder_name") or bus["protocol"].upper(), bus["protocol"],
        {wire: wire for wire in bus["wires"]}, dict,
        [Stream(None, None, None)], lambda b: {}, messages=generic_messages)


def bus_decoder(bus):
    """The description to decode a plan bus with."""
    return BUS_DECODERS.get(bus["protocol"]) or generic_decoder(bus)


def _data_channel(bus):
    """The channel a bus's data travels on, for psf.channel."""
    for wire in ("sda", "rx", "mosi", "miso", "level"):
        if wire in bus["wires"]:
            return bus["wires"][wire]
    return min(bus["wires"].values())


def plan_bus_fields(bus, plan):
    """psf fields every event of a plan bus carries: its name and wiring."""
    names = {str(ch["channel"]): ch.get("name") for ch in plan.get("channels", [])}
    fields = {"bus_name": bus["bus_name"]}
    for wire, ch in sorted(bus["wires"].items()):
        fields[f"{bus['protocol']}_{wire}_channel"] = ch
    fields["channel_names"] = ",".join(
        f"ch{ch}={names.get(str(ch)) or f'ch{ch}'}"
        for ch in sorted(set(bus["wires"].values())))
    return fields


def plan_documents(sr_path, start_ns, rate_hz, opts, extra, plan):
    """Every document one burst gives under a capture plan, in time order."""
    base_gpio = int(plan.get("base_gpio", opts.base_gpio))
    recorded = extra.get("_channels")
    names = {ch["channel"]: ch.get("name") for ch in plan.get("channels", [])}
    docs = []
    for bus in plan.get("buses", []):
        highest = max(bus["wires"].values())
        if recorded is not None and highest >= int(recorded):
            raise Error(f"bus {bus['bus_name']} uses ch{highest}, but this burst "
                        f"recorded {recorded} channel(s)")
        if bus["protocol"] == "raw":
            ch = _data_channel(bus)
            active = extra.get("_active_channels")
            if active is not None and ch not in active:
                continue
            opts.channel, opts.port = ch, names.get(ch)
            doc = build_raw_document(start_ns, rate_hz, opts, extra,
                                     extra.get("_samples") or 0)
            doc["psf"].pop("event_id", None)
            doc["psf"].update(plan_bus_fields(bus, plan))
            docs.append(stamp_event_id(doc))
            continue
        spec = bus_decoder(bus)
        for message in decode_bus(sr_path, bus, base_gpio, opts.sigrok, opts.gap_bytes):
            opts.channel, opts.base_gpio = message["channel"], base_gpio
            opts.port = names.get(message["channel"])
            docs.append(plan_document(message, start_ns, rate_hz, opts, extra, spec,
                                      bus, plan))
    docs.sort(key=lambda d: (d["timestamp"], d["psf"].get("start_sample", 0)))
    return docs


def plan_document(message, start_ns, rate_hz, opts, extra, spec, bus, plan):
    """One decoded message of a plan bus -> one document."""
    payload = message["payload"]
    hex_payload = payload.hex()
    truncated = len(hex_payload) > MAX_PAYLOAD_HEX
    if truncated:
        hex_payload = hex_payload[:MAX_PAYLOAD_HEX]
    errors = message["errors"]
    psf = core_psf(opts, extra)
    psf.update({
        "byte_count": len(payload),
        "text": printable(payload),
        "error": bool(errors),
        "start_sample": message["start"],
        "end_sample": message["end"],
        "samplerate_hz": int(rate_hz),
    })
    if errors:
        psf["errors"] = errors[:20]
    if truncated:
        psf["payload_truncated"] = True
    psf.update(plan_bus_fields(bus, plan))
    if message.get("direction"):
        psf["direction"] = message["direction"]
    psf.update(spec.fields(bus))
    psf.update(message.get("fields") or {})
    document = {
        "timestamp": iso_nanos(start_ns + round(message["start"] * 1e9 / rate_hz)),
    }
    document.update(identity_fields(opts))
    document.update({
        "event_type": EVENT_TYPE,
        "protocol": spec.name,
        "duration": round((message["end"] - message["start"]) / rate_hz * 1e9),
        "length_bytes": len(payload),
        "payload_hex": hex_payload,
        "psf": psf,
    })
    return stamp_event_id(document)


def plan_keeps_samples(plan):
    """Whether a plan's bursts keep their .sr once shipped: only when no bus
    is decoded, because then the samples are the only copy of the traffic."""
    return all(bus.get("protocol") == "raw" for bus in plan.get("buses", []))


def valid_dut_id(value):
    """Return whether a DUT ID follows the rule pi5la and the test page apply.

    Args:
        value: The candidate ID.

    Returns:
        True for a string of 1 to DUT_ID_MAX characters, each a letter, a
        digit, ``.``, ``_``, ``:`` or ``-``.
    """
    return isinstance(value, str) and bool(DUT_ID_RE.fullmatch(value))


def session_id_for(path):
    """Name the capture session a path belongs to, from the path alone.

    Args:
        path: A monitor session folder, a burst-NNNN.sr inside one, or a
            single .sr capture.

    Returns:
        The folder's base name for a session folder or a burst file in one,
        otherwise the capture file's name. No clock is read, so the same path
        always gives the same ID.
    """
    full = os.path.abspath(path)
    if os.path.isdir(full):
        return os.path.basename(full)
    name = os.path.basename(full)
    if BURST_FILE_RE.match(name):
        return os.path.basename(os.path.dirname(full))
    return name


def identity_fields(opts):
    """The top-level fields that say where an event came from, in order.

    Args:
        opts: The parsed command line; ``node_id``, ``session_id`` and
            ``dut_id`` are read when present.

    Returns:
        A dict of node_id, session_id and dut_id, each left out when empty.
    """
    fields = {}
    for key in ("node_id", "session_id", "dut_id"):
        value = getattr(opts, key, None)
        if value:
            fields[key] = value
    return fields


def build_document(message, start_ns, rate_hz, opts, extra_psf, spec=None):
    """One decoded message -> one document, with psf.event_id set last."""
    spec = spec or PROTOCOLS[opts.protocol]
    first, last = message[0], message[-1]
    payload = bytes(e["byte"] for e in message if e["byte"] is not None)
    errors = [e["text"] for e in message if e["error"]]

    hex_payload = payload.hex()
    truncated = len(hex_payload) > MAX_PAYLOAD_HEX
    if truncated:
        hex_payload = hex_payload[:MAX_PAYLOAD_HEX]

    # psf is flat: the common core, then the declared protocol's own fields
    # beside it. PROTOCOLS guarantees the two never collide.
    psf = core_psf(opts, extra_psf)
    psf.update({
        "byte_count": len(payload),
        "text": printable(payload),
        "error": bool(errors),
        "start_sample": first["start"],
        "end_sample": last["end"],
        "samplerate_hz": int(rate_hz),
    })
    if errors:
        psf["errors"] = errors[:20]
    if truncated:
        psf["payload_truncated"] = True
    psf.update(spec.fields(opts, extra_psf))
    if spec.name == "UART":
        psf["framing_error"] = bool(errors)

    document = {
        "timestamp": iso_nanos(start_ns + int(round(first["start"] * 1e9 / rate_hz))),
    }
    document.update(identity_fields(opts))
    document.update({
        "event_type": EVENT_TYPE,
        "protocol": spec.name,
        "duration": int(round((last["end"] - first["start"]) / rate_hz * 1e9)),
        "length_bytes": len(payload),
        "payload_hex": hex_payload,
        "psf": psf,
    })
    return stamp_event_id(document)


def build_raw_document(start_ns, rate_hz, opts, extra_psf, samples):
    """
    One burst -> one document, with nothing decoded.

    This is what makes an unknown bus useful: when it started, how long it ran,
    how much it switched and on which lines. Everything here comes from the
    sidecar pi5la already wrote, so no decoder runs at all.
    """
    spec = PROTOCOLS["raw"]
    psf = core_psf(opts, extra_psf)
    psf.update({
        "byte_count": 0,
        "text": "",
        "error": False,
        "start_sample": 0,
        "end_sample": int(samples),
        "samplerate_hz": int(rate_hz),
    })
    psf.update(spec.fields(opts, extra_psf))

    # An undecoded burst is timestamped at its first edge when one was recorded:
    # the pre-roll means the file itself starts earlier than the traffic.
    first_edge = extra_psf.get("first_edge_time_ns")
    document = {
        "timestamp": iso_nanos(int(first_edge) if first_edge else start_ns),
    }
    document.update(identity_fields(opts))
    document.update({
        "event_type": EVENT_TYPE,
        "protocol": spec.name,
        "duration": int(round(samples / rate_hz * 1e9)),
        "length_bytes": 0,
        "psf": psf,
    })
    return stamp_event_id(document)


def stable_event_id(document):
    """Return a deterministic ID for an event document's contents.

    The hash covers the canonical JSON of the document without psf.event_id,
    and without a top-level event_id an older sr2es wrote, so hashing a
    document that already carries its ID gives that same ID.

    Args:
        document: The event document.

    Returns:
        The SHA-256 of the canonical document, as lowercase hex.
    """
    body = {key: value for key, value in document.items() if key != "event_id"}
    psf = body.get("psf")
    if isinstance(psf, dict) and "event_id" in psf:
        body["psf"] = {key: value for key, value in psf.items() if key != "event_id"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def stamp_event_id(document):
    """Give a document its psf.event_id, as psf's last key, and nothing top-level.

    A top-level event_id, which an older sr2es wrote, is moved into psf with
    its value kept, so a resend of an old event file reaches the strict index
    with the ID it was first sent under. A document that already has
    psf.event_id keeps it.

    Args:
        document: The event document; changed in place.

    Returns:
        The same document.

    Raises:
        Error: The document's psf is not a JSON object.
    """
    legacy_id = document.pop("event_id", None)
    psf = document.setdefault("psf", {})
    if not isinstance(psf, dict):
        raise Error("an event's psf must be a JSON object, got %r" % (psf,))
    event_id = psf.pop("event_id", None) or legacy_id or stable_event_id(document)
    psf["event_id"] = event_id
    return document


def event_id_of(document):
    """Return a document's psf.event_id, or None when it has none."""
    psf = document.get("psf")
    return psf.get("event_id") if isinstance(psf, dict) else None


def documents_for(path, opts):
    """Every document a capture yields, in burst then sample order.

    ``opts.session_id`` names the session; when it is unset, session_id_for
    derives it from ``path``.
    """
    flag_channel, flag_baud = opts.channel, opts.baud
    flag_port, flag_base_gpio = getattr(opts, "port", None), opts.base_gpio
    flag_dut_id = getattr(opts, "dut_id", None)
    flag_session_id = getattr(opts, "session_id", None)
    if not flag_session_id:
        opts.session_id = session_id_for(path)
    try:
        return _documents_for(path, opts, flag_channel, flag_baud, flag_dut_id)
    finally:
        # A sweep calls this once per burst with the same opts, so one burst's
        # sidecar must not become the next burst's default.
        opts.channel, opts.baud = flag_channel, flag_baud
        opts.port, opts.base_gpio = flag_port, flag_base_gpio
        opts.dut_id = flag_dut_id
        opts.session_id = flag_session_id


def _documents_for(path, opts, flag_channel, flag_baud, flag_dut_id=None):
    """documents_for's loop; the flag_ arguments are the defaults."""
    docs = []
    flag_port, flag_base_gpio = getattr(opts, "port", None), opts.base_gpio
    for sr_path, start_ns, rate_hz, extra in load_meta(path):
        opts.current_file = sr_path
        opts.port, opts.base_gpio = flag_port, flag_base_gpio
        opts.channel = flag_channel     # one burst's sidecar must not set the next's
        opts.baud = flag_baud
        opts.dut_id = flag_dut_id
        # The DUT the burst was captured from beats the flag and node.conf, so
        # sending it again later keeps its dut_id and so its event_id.
        # "" is recorded too: captured with no DUT, so none is filled in later.
        if "_dut_id" in extra:
            if extra["_dut_id"] and not valid_dut_id(extra["_dut_id"]):
                raise Error("%s.meta.json has an invalid dut_id %r"
                            % (sr_path, extra["_dut_id"]))
            opts.dut_id = extra["_dut_id"]

        # The session's capture plan, when there is one, says what every bus
        # is, so each is decoded from this burst (D-34).
        plan = load_plan(sr_path)
        if plan is not None:
            docs.extend(plan_documents(sr_path, start_ns, rate_hz, opts, extra, plan))
            continue

        # A burst records the protocol it was captured under. Trust that over
        # the command line: the flag may just be a sweep's default, while the
        # sidecar was written by whoever knew what was on the wire.
        declared = extra.get("_protocol") or opts.protocol
        if declared not in PROTOCOLS:
            sys.stderr.write("%s: unknown protocol %r, shipping it raw\n"
                             % (sr_path, declared))
            declared = "raw"
        if declared != opts.protocol:
            sys.stderr.write("%s: captured as %s, not %s; using %s\n"
                             % (os.path.basename(sr_path), declared, opts.protocol,
                                declared))
        spec = PROTOCOLS[declared]
        if extra.get("_decode_channel") is not None:
            opts.channel = int(extra["_decode_channel"])
        # The baud the burst was captured at, like its channel, beats the flag:
        # a sweep's --baud is only a default.
        if extra.get("_baud"):
            opts.baud = int(extra["_baud"])

        if spec.decode is None:
            samples = extra.get("_samples") or 0
            docs.append(build_raw_document(start_ns, rate_hz, opts, extra, samples))
            continue

        events = parse_annotations(spec.decode(sr_path, opts))
        if not events:
            sys.stderr.write("%s: nothing decoded (check --channel and --baud)\n" % sr_path)
            continue
        for message in spec.group(events, opts, rate_hz):
            docs.append(build_document(message, start_ns, rate_hz, opts, extra, spec))
    return docs


def write_ndjson(docs, path):
    """Write one event document per line, atomically, for retries and audit.

    The file is flushed to disk before it is renamed into place, and the
    folder after, so a power cut cannot leave an empty or partial .ndjson
    under the final name: the shipper would read it as a decoded burst.

    Args:
        docs: Event documents; each gets its psf.event_id (stamp_event_id).
        path: Where the file goes.

    Returns:
        The path written.
    """
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.writelines(json.dumps(stamp_event_id(doc)) + "\n" for doc in docs)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    fsync_directory(os.path.dirname(path) or ".")
    return path


def payload_bytes(value):
    """Turn a document's payload_hex into bytes, tolerating odd input.

    sr2es writes payload_hex as contiguous lowercase hex, but an event file
    from elsewhere may carry spaces, uppercase or an odd final digit. Anything
    that is not a hex digit is dropped, and so is a trailing half byte.

    Args:
        value: The payload_hex value, normally a str.

    Returns:
        The bytes it holds; empty for anything that is not a str.
    """
    if not isinstance(value, str):
        return b""
    digits = re.sub(r"[^0-9A-Fa-f]", "", value)
    return bytes.fromhex(digits[: len(digits) // 2 * 2])


def write_preview(sr_path, docs):
    """Write the first bytes of a decoded burst to <sr_path>.preview.json.

    The test page shows a burst's bytes from this file, because the .sr and
    .ndjson are deleted once Fluent Bit accepts the burst. Like the sidecar it
    is never deleted. It is written atomically, flushed before the rename and
    the folder after, like write_ndjson.

    The file holds one JSON object:

        protocol   the documents' protocol, for example "UART"
        events     number of documents in the burst
        bytes_hex  the first PREVIEW_MAX_BYTES payload bytes of all documents,
                   in order, as uppercase pairs: "48 69 0A"
        ascii      the same bytes, 0x20-0x7E as is and anything else as "."
        truncated  true when the burst holds more bytes than were kept

    Args:
        sr_path: The burst's .sr file.
        docs: The burst's event documents, in order.

    Returns:
        The path written, or None when no document has a payload_hex (a raw
        burst), in which case nothing is written.

    Raises:
        OSError: The file cannot be written.
    """
    with_payload = [doc for doc in docs if "payload_hex" in doc]
    if not with_payload:
        return None
    kept = bytearray()
    truncated = False
    for doc in with_payload:
        kept += payload_bytes(doc["payload_hex"])
        if len(kept) > PREVIEW_MAX_BYTES:
            truncated = True
            del kept[PREVIEW_MAX_BYTES:]
            break
    protocols = []
    for doc in with_payload:
        name = str(doc.get("protocol", ""))
        if name not in protocols:
            protocols.append(name)
    preview = {
        "protocol": " + ".join(protocols),
        "events": len(docs),
        "bytes_hex": " ".join(f"{b:02X}" for b in kept),
        "ascii": "".join(chr(b) if 0x20 <= b <= 0x7E else "." for b in kept),
        "truncated": truncated,
    }
    path = sr_path + ".preview.json"
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(preview, f)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    fsync_directory(os.path.dirname(path) or ".")
    return path


def fsync_directory(directory):
    """Flush a folder's entries to disk, so a rename in it survives a power cut.

    Best effort: some platforms and file systems refuse to open or sync a
    folder, and that is ignored.

    Args:
        directory: The folder to sync.
    """
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


# --------------------------------------------------------------------------
# Fluent Bit HTTP forwarding


def validate_fluent_bit_url(url):
    """Validate the HTTP(S) endpoint used by Fluent Bit's HTTP input."""
    if not url or any(char.isspace() for char in url) or "<" in url or ">" in url:
        raise Error("FLUENT_BIT_URL must be a complete http:// or https:// URL")
    try:
        parsed = urllib.parse.urlsplit(url)
        port = parsed.port
    except ValueError as e:
        raise Error("invalid FLUENT_BIT_URL: %s" % e)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise Error("FLUENT_BIT_URL must include http(s):// and a host")
    if parsed.username or parsed.password:
        raise Error("FLUENT_BIT_URL must not contain credentials")
    if port is not None and not 1 <= port <= 65535:
        raise Error("FLUENT_BIT_URL port must be between 1 and 65535")
    if parsed.query or parsed.fragment or "?" in url or "#" in url:
        raise Error("FLUENT_BIT_URL must not contain a query or fragment")
    # Any path is accepted, "/" included. Fluent Bit's HTTP input turns the
    # path into the record tag, and routing on it is Core's job (D-28).
    return url


def encode_event(event):
    """Encode one event exactly as it appears inside a request's JSON array.

    Args:
        event: The event document.

    Returns:
        The compact JSON text of the event, as UTF-8 bytes.
    """
    return json.dumps(event, separators=(",", ":")).encode("utf-8")


def batch_events(events, max_bytes=None):
    """Split events into request-sized batches, in event order.

    A batch is sent as one compact JSON array, so its size is the encoded
    events plus one comma between each pair and the two brackets. An event is
    never split: one larger than the cap goes alone in its own batch.

    Args:
        events: Event documents, in the order they must be sent.
        max_bytes: Largest encoded array per batch. None uses
            FLUENT_BIT_MAX_REQUEST_BYTES.

    Returns:
        A list of non-empty lists of events.
    """
    if max_bytes is None:
        max_bytes = FLUENT_BIT_MAX_REQUEST_BYTES
    batches = []
    current = []
    current_bytes = 2  # the "[" and "]" around the array
    for event in events:
        size = len(encode_event(event))
        added = size + (1 if current else 0)  # a comma before every later event
        if current and current_bytes + added > max_bytes:
            batches.append(current)
            current = []
            current_bytes = 2
            added = size
        current.append(event)
        current_bytes += added
    if current:
        batches.append(current)
    return batches


def forward_events(events, fluent_bit_url, timeout=FLUENT_BIT_TIMEOUT_S,
                   urlopen=None):
    """POST events as one JSON array and require a 2xx answer from Fluent Bit.

    Fluent Bit's HTTP input turns each element of the array into one record.
    Every timestamp is validated and every event gets its psf.event_id before
    anything is sent; no top-level event_id is ever sent. There is no
    Idempotency-Key header: Fluent Bit ignores it, and each record's
    psf.event_id, the same on every resend, is what lets Core index a resend
    over the first copy. The caller keeps the array under the input's buffer
    size; batch_events does that.

    Args:
        events: Event documents to send in this one request.
        fluent_bit_url: The Fluent Bit HTTP input URL.
        timeout: Socket timeout, in seconds.
        urlopen: Replacement for the opener's open(), for tests. None uses an
            opener that treats redirects as rejection.

    Returns:
        The HTTP status Fluent Bit answered with.

    Raises:
        Error: A bad URL or timestamp, an empty list, a non-2xx answer, or no
            connection. ``retryable`` is set for connection errors and for
            HTTP 408, 425, 429 and 5xx.
    """
    url = validate_fluent_bit_url(fluent_bit_url)
    if not events:
        raise Error("no events to forward")
    batch = []
    for document in events:
        event = dict(document)          # the caller's dicts stay as they are
        if isinstance(event.get("psf"), dict):
            event["psf"] = dict(event["psf"])
        validate_timestamp(event.get("timestamp"))
        batch.append(stamp_event_id(event))
    body = json.dumps(batch, separators=(",", ":")).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    if urlopen is None:
        opener = urllib.request.build_opener(NoRedirectHandler())
        open_url = opener.open
    else:
        open_url = urlopen
    what = "%d event(s) from psf.event_id %s" % (len(batch), event_id_of(batch[0]))
    try:
        with open_url(request, timeout=timeout) as response:
            status = response.getcode()
            if status < 200 or status >= 300:
                raise Error("Fluent Bit rejected %s with HTTP %d" % (what, status))
            return status
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        retryable = e.code in (408, 425, 429) or e.code >= 500
        raise Error("Fluent Bit rejected %s with HTTP %d: %s" %
                    (what, e.code, detail), retryable=retryable)
    except (urllib.error.URLError, http.client.HTTPException,
            TimeoutError, OSError) as e:
        raise Error("cannot reach Fluent Bit at %s: %s" % (url, e), retryable=True)


def read_event_ndjson(path):
    """Read event documents, also accepting older file formats.

    Bulk-action lines from the oldest format are skipped. A top-level
    event_id from the previous format is moved into psf, keeping its value,
    and an event without one gets its psf.event_id.

    Args:
        path: The NDJSON file.

    Returns:
        The event documents, each with psf.event_id and no top-level event_id.

    Raises:
        Error: The file cannot be read, or a line is not a JSON object.
    """
    events = []
    try:
        with open(path, encoding="utf-8") as event_file:
            for line_number, line in enumerate(event_file, 1):
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except ValueError as e:
                    raise Error("%s line %d is invalid JSON: %s" %
                                (path, line_number, e))
                if (isinstance(event, dict) and len(event) == 1 and
                        next(iter(event)) in ("create", "index")):
                    continue
                if not isinstance(event, dict):
                    raise Error("%s line %d is not a JSON object" %
                                (path, line_number))
                try:
                    events.append(stamp_event_id(event))
                except Error as e:
                    raise Error("%s line %d: %s" % (path, line_number, e))
    except OSError as e:
        raise Error("cannot read %s: %s" % (path, e))
    return events


def forward_ndjson(path, fluent_bit_url, retries=FLUENT_BIT_RETRIES,
                   sleep=time.sleep, urlopen=None, max_request_bytes=None):
    """Forward every event in an NDJSON file as batched JSON-array requests.

    The whole file's timestamps are checked before the first request. The
    events then go in order, as few requests as the size cap allows, and each
    request is retried on retryable errors with exponential backoff.

    Args:
        path: The NDJSON file, one event per line.
        fluent_bit_url: The Fluent Bit HTTP input URL.
        retries: Attempts per request, the first one included.
        sleep: Called with the delay in seconds between attempts.
        urlopen: Passed to forward_events, for tests.
        max_request_bytes: Largest encoded array per request. None uses
            FLUENT_BIT_MAX_REQUEST_BYTES.

    Returns:
        The number of events Fluent Bit accepted, which is every event in the
        file.

    Raises:
        Error: The file cannot be read, a timestamp is invalid, or a request
            failed for good.
    """
    url = validate_fluent_bit_url(fluent_bit_url)
    events = read_event_ndjson(path)
    # Validate the whole file before sending its first event. This avoids a
    # partially forwarded file when a later stored event has a bad timestamp.
    for event in events:
        validate_timestamp(event.get("timestamp"))
    batches = batch_events(events, max_request_bytes)
    # A failure on any batch raises, so the caller keeps the .sr and .ndjson and
    # a later run sends the whole file again. Batches Fluent Bit already
    # accepted are then sent twice, which is harmless: each event carries the
    # same psf.event_id, so Core can index the resend over the same document.
    for number, batch in enumerate(batches, 1):
        for attempt in range(1, retries + 1):
            try:
                forward_events(batch, url, urlopen=urlopen)
                break
            except Error as e:
                if not e.retryable or attempt == retries:
                    raise
                delay = RETRY_BASE_SECONDS * (2 ** (attempt - 1))
                sys.stderr.write(
                    "sr2es: retrying batch %d/%d, %d event(s), after attempt "
                    "%d/%d failed: %s\n" %
                    (number, len(batches), len(batch), attempt, retries, e))
                sleep(delay)
    return len(events)


# --------------------------------------------------------------------------
# forwarding a live monitor session
#
# pi5la spawns this the moment a burst closes, so events reach Fluent Bit while
# capture is still running rather than after it is killed. There is no separate
# queue: what is on disk is the work list, so a crash, a disconnected input or a
# busy shipper all resolve the same way -- the next sweep finds the burst again.


def burst_index(sr_path):
    """The NNNN of burst-NNNN.sr as an int, for sorting; 0 for any other name."""
    m = re.search(r"burst-(\d+)\.sr$", sr_path)
    return int(m.group(1)) if m else 0


def pending_bursts(directory):
    """
    What in this directory still needs forwarding, oldest first.

    Three states, told apart by what is on disk:
      .sr present, sidecar not marked shipped -> decode it and forward
      .ndjson but no .sr                      -> a forward failed; retry it
      sidecar marked shipped                  -> done, skip

    A sidecar that cannot be parsed, usually one pi5la is still writing,
    gives a work item with an ``error`` key, so the sweep can count it as a
    failure and leave it for the next one.
    """
    work = []
    seen = set()
    # Both patterns end in a fixed suffix, so a burst's .meta.json, .lock,
    # .preview.json and their .tmp files are never taken for work.
    for sr_path in glob.glob(os.path.join(directory, "burst-*.sr")):
        try:
            meta = load_sidecar(sr_path)
        except Error as e:
            seen.add(sr_path)
            work.append({"sr": sr_path, "ndjson": sr_path + ".ndjson",
                         "decode": True, "error": str(e)})
            continue
        if meta is None:
            continue            # still being written: no sidecar means not final
        seen.add(sr_path)
        if meta.get("shipped"):
            continue
        # A .ndjson beside an unshipped .sr is a decode that already succeeded
        # and a forward that did not finish. It is written atomically, so if it is
        # there it is complete: re-running sigrok on it would buy nothing.
        ndjson = sr_path + ".ndjson"
        work.append({"sr": sr_path, "ndjson": ndjson,
                     "decode": not os.path.exists(ndjson)})
    for nd in glob.glob(os.path.join(directory, "burst-*.sr.ndjson")):
        sr_path = nd[:-len(".ndjson")]
        if sr_path in seen or os.path.exists(sr_path):
            continue            # the .sr case above already covers it
        work.append({"sr": sr_path, "ndjson": nd, "decode": False})
    work.sort(key=lambda w: burst_index(w["sr"]))
    return work


def take_lock(sr_path):
    """
    Claim a burst, so two overlapping shippers cannot send it twice.

    A lock left behind by a killed shipper would otherwise strand its burst
    forever, so one older than STALE_LOCK_S is taken over.
    """
    lock = sr_path + ".lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        try:
            if time.time() - os.path.getmtime(lock) < STALE_LOCK_S:
                return None
            os.unlink(lock)
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except OSError:
            return None
    except OSError:
        return None
    os.write(fd, b"%d\n" % os.getpid())
    os.close(fd)
    return lock


def mark_shipped(sr_path, docs, keep_sr):
    """
    Record that Fluent Bit accepted a burst, and clean up what it no longer needs.

    The sidecar is the tombstone and always stays: it is what says the burst
    existed and was shipped, even once its samples are gone. The preview
    (write_preview) stays too, so the burst's bytes can still be shown.
    """
    meta = load_sidecar(sr_path) or {}
    meta["shipped"] = True
    meta["shipped_docs"] = docs
    meta["shipped_at"] = iso_nanos(epoch_nanos(time.time()))
    tmp = sr_path + ".meta.json.tmp"
    with open(tmp, "w") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")
    os.replace(tmp, sr_path + ".meta.json")

    gone = [sr_path + ".ndjson"]
    if not keep_sr:
        # The payload is in the documents now, so the samples need not be kept.
        # A raw burst is the exception: its document carries no payload, and
        # deleting the .sr would throw away the only copy of the waveform.
        gone.append(sr_path)
    for path in gone:
        try:
            os.unlink(path)
        except OSError:
            pass


def log_shipped(directory, sr_path, docs, took):
    """Append one line about a forwarded burst to the session's SHIPPED_LOG.

    A failure to write it is reported on stderr and not raised: Fluent Bit did
    accept the burst.

    Args:
        directory: The monitor session directory.
        sr_path: The burst that was shipped.
        docs: Number of documents sent.
        took: Forwarding elapsed time, in milliseconds.
    """
    line = {
        "burst": os.path.basename(sr_path),
        "documents": docs,
        "forward_ms": took,
        "destination": "fluent-bit",
        "at": iso_nanos(epoch_nanos(time.time())),
    }
    try:
        with open(os.path.join(directory, SHIPPED_LOG), "a") as f:
            f.write(json.dumps(line) + "\n")
    except OSError as e:
        sys.stderr.write("sr2es: cannot append to %s: %s\n" % (SHIPPED_LOG, e))


def ship_directory(directory, opts):
    """
    Ship everything outstanding in a monitor directory. Returns an exit code.

    Whatever fails is left exactly as it was, so the next burst's shipper picks
    it up when Fluent Bit becomes reachable again. A failure on one burst,
    such as a sidecar pi5la is still writing, never stops the sweep.
    """
    if not opts.fluent_bit_url:
        sys.stderr.write("sr2es: --ship needs FLUENT_BIT_URL or --fluent-bit-url\n")
        return 1
    try:
        validate_fluent_bit_url(opts.fluent_bit_url)
    except Error as e:
        sys.stderr.write("sr2es: %s\n" % e)
        return 1

    # Every burst in the folder belongs to the folder's session.
    opts.session_id = session_id_for(directory)
    failures = 0
    for work in pending_bursts(directory):
        sr_path = work["sr"]
        if work.get("error"):
            sys.stderr.write("sr2es: %s: %s; left for the next sweep\n"
                             % (os.path.basename(sr_path), work["error"]))
            failures += 1
            continue
        lock = take_lock(sr_path)
        if not lock:
            continue            # another shipper has it
        try:
            if not ship_burst(directory, work, opts):
                failures += 1
        except Error as e:
            sys.stderr.write("sr2es: %s: %s; left for the next sweep\n"
                             % (os.path.basename(sr_path), e))
            failures += 1
        finally:
            try:
                os.unlink(lock)
            except OSError:
                pass
    return 1 if failures else 0


def ndjson_is_usable(path):
    """Return whether an existing .ndjson holds at least one event.

    Args:
        path: The burst's .ndjson file.

    Returns:
        False when the file is empty or cannot be parsed, which is what a
        power cut during an older, unsynced write can leave behind.
    """
    try:
        return bool(read_event_ndjson(path))
    except Error:
        return False


def ship_burst(directory, work, opts):
    """Decode one burst if needed, forward it, and mark it shipped on success.

    Args:
        directory: The monitor session directory.
        work: One item from pending_bursts.
        opts: The parsed command line.

    Returns:
        True when the burst is done (forwarded, or nothing to decode), False
        when it failed and stays on disk for a retry.

    Raises:
        Error: The burst's sidecar cannot be read.
    """
    sr_path = work["sr"]
    decode = work["decode"]
    if not decode and os.path.exists(sr_path) and \
            not ndjson_is_usable(work["ndjson"]):
        # Forwarding an empty file would mark the burst shipped and delete
        # its samples. The .sr is still here, so decode it again instead.
        sys.stderr.write("sr2es: %s is empty or unreadable; decoding %s again\n"
                         % (os.path.basename(work["ndjson"]),
                            os.path.basename(sr_path)))
        try:
            os.unlink(work["ndjson"])
        except OSError:
            pass
        decode = True

    if decode:
        opts.current_file = sr_path
        try:
            docs = documents_for(sr_path, opts)
        except Error as e:
            sys.stderr.write("sr2es: %s: %s\n" % (os.path.basename(sr_path), e))
            return False
        if not docs:
            # Nothing on the wire this decoder understood. Saying so once
            # and marking it shipped beats retrying it on every burst.
            sys.stderr.write("sr2es: %s: nothing decoded; not retrying\n"
                             % os.path.basename(sr_path))
            mark_shipped(sr_path, 0, keep_sr=True)
            return True
        write_ndjson(docs, work["ndjson"])
        try:
            write_preview(sr_path, docs)
        except Exception as e:  # noqa: BLE001
            # The preview is for the test page only: nothing about it may stop
            # the burst from shipping.
            name = os.path.basename(sr_path)
            sys.stderr.write(f"sr2es: cannot write {name}.preview.json: {e}\n")

    try:
        started = time.monotonic()
        n = forward_ndjson(work["ndjson"], opts.fluent_bit_url)
    except Error as e:
        sys.stderr.write("sr2es: %s: %s\n" % (os.path.basename(sr_path), e))
        sys.stderr.write("sr2es: %s is kept for retry\n"
                         % os.path.basename(work["ndjson"]))
        return False

    elapsed_ms = int((time.monotonic() - started) * 1000)
    plan = load_plan(sr_path)
    if plan is not None:
        keep = plan_keeps_samples(plan)
    else:
        keep = PROTOCOLS[declared_protocol(sr_path, opts)].decode is None
    mark_shipped(sr_path, n, keep_sr=keep)
    log_shipped(directory, sr_path, n, elapsed_ms)
    print("forwarded %s: %d event(s) accepted by Fluent Bit" %
          (os.path.basename(sr_path), n))
    return True


def declared_protocol(sr_path, opts):
    """What this burst was captured as; the sidecar knows, the flag guesses."""
    meta = load_sidecar(sr_path) or {}
    name = meta.get("protocol") or opts.protocol
    return name if name in PROTOCOLS else "raw"


def count_ndjson(path):
    """Count event documents in an NDJSON file."""
    try:
        return len(read_event_ndjson(path))
    except Error:
        return 0


# --------------------------------------------------------------------------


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


def _dut_id_arg(value):
    """argparse type for --dut-id: a valid DUT ID, or "" for none."""
    if value == "" or valid_dut_id(value):
        return value
    raise argparse.ArgumentTypeError(
        "%r is not a valid DUT ID: use 1-%d of A-Z a-z 0-9 . _ : -, or \"\" for "
        "none" % (value, DUT_ID_MAX))


def main():
    """Command-line entry point: decode one capture or forward monitor events.

    Returns:
        The process exit code: 0 on success, 1 on any failure. A usage error
        exits through argparse with code 2 instead.
    """
    config = _load_node_config()
    p = argparse.ArgumentParser(
        description="Decode pi5la captures and forward events to Fluent Bit")
    p.add_argument("capture", nargs="?", help=".sr file, or a monitor session directory")
    p.add_argument("--ship", metavar="DIR",
                   help="forward everything not yet accepted in a monitor directory, "
                        "deleting files only after Fluent Bit acknowledges; pi5la runs "
                        "as each burst closes")
    p.add_argument("--protocol", default="uart", choices=sorted(PROTOCOLS),
                   help="what is on the bus (default uart); a burst's own sidecar "
                        "overrides this")
    p.add_argument("--baud", type=int, default=115200, help="UART baud rate (default 115200)")
    p.add_argument("--channel", type=int, default=0, help="capture channel, 0-7 (default 0)")
    p.add_argument("--base-gpio", type=int, default=2, dest="base_gpio",
                   help="GPIO of channel 0 (default 2)")
    p.add_argument("--gap-bytes", type=float, default=DEFAULT_GAP_BYTES, dest="gap_bytes",
                   help="idle byte-times that end a message (default %g)" % DEFAULT_GAP_BYTES)
    p.add_argument("--uart-type", default=DEFAULT_UART_TYPE, dest="uart_type",
                   help="psf.uart_type, e.g. TTL-3V3, RS-232, RS-485 (default %s)"
                        % DEFAULT_UART_TYPE)
    p.add_argument("--port", help="psf.port label for the probed line (default chN)")
    p.add_argument("--out", help="NDJSON output path (default: next to the capture)")
    p.add_argument("--fluent-bit-url", dest="fluent_bit_url",
                   default=((config.get("FLUENT_BIT_URL") or None) if config else
                            os.environ.get("FLUENT_BIT_URL") or None),
                   help="Fluent Bit HTTP input URL (default: FLUENT_BIT_URL in node.conf)")
    p.add_argument("--sigrok",
                   default=(config.get("SIGROK_CLI") or "sigrok-cli") if config else "sigrok-cli",
                   help="sigrok-cli command (default %(default)s)")
    p.add_argument("--node-id", dest="node_id",
                   help="node_id of every event (default: NODE_NAME in node.conf, "
                        "then %s); empty leaves it out" % DEFAULT_NODE_ID)
    p.add_argument("--dut-id", dest="dut_id", type=_dut_id_arg,
                   help="dut_id of every event (default: DUT_ID in node.conf); "
                        "\"\" for none. A burst's sidecar overrides this")
    p.add_argument("--print", action="store_true", dest="print_docs",
                   help="also print the documents")
    opts = p.parse_args()

    if opts.node_id is None:
        opts.node_id = (config.get("NODE_NAME") if config else
                        os.environ.get("NODE_NAME") or DEFAULT_NODE_ID)
    if opts.dut_id is None:
        opts.dut_id = (config.get("DUT_ID") if config else
                       os.environ.get("DUT_ID", ""))
        if opts.dut_id and not valid_dut_id(opts.dut_id):
            p.error("DUT_ID %r in the environment or node.conf is not a valid DUT "
                    "ID: use 1-%d of A-Z a-z 0-9 . _ : -" % (opts.dut_id, DUT_ID_MAX))

    if not opts.capture and not opts.ship:
        p.error("give a capture, or --ship DIR")
    if opts.capture and opts.ship:
        p.error("give a capture or --ship DIR, not both")
    opts.current_file = opts.capture or opts.ship
    opts.session_id = session_id_for(opts.capture or opts.ship)

    if not 0 <= opts.channel <= 7:
        p.error("--channel must be 0-7")
    if opts.baud <= 0:
        p.error("--baud must be positive")
    if opts.fluent_bit_url:
        try:
            validate_fluent_bit_url(opts.fluent_bit_url)
        except Error as e:
            p.error(str(e))

    if opts.ship:
        return ship_directory(opts.ship, opts)

    try:
        docs = documents_for(opts.capture, opts)
    except Error as e:
        sys.stderr.write("sr2es: %s\n" % e)
        return 1

    if not docs:
        sys.stderr.write("sr2es: no messages decoded\n")
        return 1

    out_path = opts.out or (opts.capture.rstrip("/") + ".ndjson")
    write_ndjson(docs, out_path)
    total_bytes = sum(d["length_bytes"] for d in docs)
    print("%d message(s), %d byte(s) -> %s" % (len(docs), total_bytes, out_path))
    if opts.print_docs:
        for doc in docs:
            print(json.dumps(doc, indent=2))

    if not opts.fluent_bit_url:
        print("FLUENT_BIT_URL is not configured; events are saved but not forwarded")
        return 0

    try:
        forwarded = forward_ndjson(out_path, opts.fluent_bit_url)
    except Error as e:
        sys.stderr.write("sr2es: %s\n" % e)
        sys.stderr.write("sr2es: %s is kept; retry when Fluent Bit is reachable\n"
                         % out_path)
        return 1

    print("forwarded %d event(s) to Fluent Bit at %s" %
          (forwarded, opts.fluent_bit_url))
    return 0


if __name__ == "__main__":
    sys.exit(main())
