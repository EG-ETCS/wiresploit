import asyncio
import json

from app.live_timeline.reorder_buffer import ReorderBuffer
from app.live_timeline.service import LiveTimelineService
import pytest

from app.models.event import Event, iso_to_ns


def event_dict(ts: str, node: str = "pi-01", **overrides) -> dict:
    """A valid wiresploit-event; overrides replace (or, with None, remove) fields."""
    data = {"timestamp": ts, "node_id": node, "session_id": "s1",
            "dut_id": "dut-1", "event_type": "onboard", "protocol": "I2C",
            "duration": 1000, "length_bytes": 1, "payload_hex": "00", "psf": {}}
    data.update(overrides)
    return {key: value for key, value in data.items() if value is not None}


def make(ts: str, node: str = "pi-01") -> Event:
    return Event.from_dict(event_dict(ts, node))


def test_iso_to_ns_keeps_nanoseconds():
    a = iso_to_ns("2026-11-24T14:52:03.123456789Z")
    b = iso_to_ns("2026-11-24T14:52:03.123456790Z")
    assert b - a == 1


def test_buffer_orders_and_waits_for_delay():
    now = [0]
    buf = ReorderBuffer(delay_ns=1_000, clock=lambda: now[0])
    base = iso_to_ns("2026-11-24T00:00:00Z")
    for offset in (300, 100, 200):
        buf.add(make(f"2026-11-24T00:00:00.000000{offset}Z"))
    assert buf.pop_ready() == []                     # still inside the window
    buf.add(make("2026-11-24T00:00:00.000002000Z"))  # newest moves the watermark
    out = [e.timestamp_ns - base for e in buf.pop_ready()]
    assert out == [100, 200, 300]


def test_idle_flush_and_late_flag():
    now = [0]
    buf = ReorderBuffer(delay_ns=1_000, clock=lambda: now[0])
    buf.add(make("2026-11-24T00:00:00.000000500Z"))
    now[0] = 2_000                                   # idle longer than delay
    assert len(buf.pop_ready()) == 1
    buf.add(make("2026-11-24T00:00:00.000000100Z"))  # older than already sent
    now[0] = 4_000
    late = buf.pop_ready()
    assert late[0].late is True and buf.late_count == 1


def test_tie_broken_by_node_id():
    now = [0]
    buf = ReorderBuffer(delay_ns=1, clock=lambda: now[0])
    buf.add(make("2026-11-24T00:00:00Z", "pi-02"))
    buf.add(make("2026-11-24T00:00:00Z", "pi-01"))
    now[0] = 10
    assert [e.node_id for e in buf.pop_ready()] == ["pi-01", "pi-02"]


def recording(svc: LiveTimelineService) -> LiveTimelineService:
    """The session the test events belong to is the one recording."""
    svc.recording_started("s1", "dut-1")
    return svc


def test_ingest_counts_bad_lines():
    svc = recording(LiveTimelineService(ReorderBuffer()))
    body = "\n".join([
        json.dumps(event_dict("2026-11-24T00:00:00.1Z", "a", protocol="SPI", date=1.0)),
        "not json",
        json.dumps({"node_id": "a"}),
    ]).encode()
    assert svc.ingest(body) == {"accepted": 1, "rejected": 2}


def test_stream_delivers_ordered_batch():
    async def scenario():
        svc = recording(LiveTimelineService(ReorderBuffer(delay_ns=0), tick_s=0.001))
        await svc.start()
        stream = svc.stream()
        first = asyncio.ensure_future(stream.__anext__())
        await asyncio.sleep(0.01)
        lines = [event_dict(f"2026-11-24T00:00:0{s}Z", "a", protocol="UART")
                 for s in (3, 1, 2)]
        svc.ingest("\n".join(json.dumps(l) for l in lines).encode())
        batch = await asyncio.wait_for(first, 2)
        await svc.stop()
        return [e.timestamp for e in batch]

    assert asyncio.run(scenario()) == [
        "2026-11-24T00:00:01Z", "2026-11-24T00:00:02Z", "2026-11-24T00:00:03Z"]


def test_every_viewer_gets_every_batch():
    async def scenario():
        svc = recording(LiveTimelineService(ReorderBuffer(delay_ns=1), tick_s=0.001))
        await svc.start()
        streams = [svc.stream(), svc.stream()]   # e.g. two browser tabs
        waiting = [asyncio.ensure_future(s.__anext__()) for s in streams]
        await asyncio.sleep(0.01)
        assert svc.stats()["viewers_connected"] == 2
        svc.ingest(json.dumps(event_dict("2026-11-24T00:00:01Z", "a")).encode())
        batches = [await asyncio.wait_for(w, 2) for w in waiting]
        await streams[0].aclose()                # one tab closes, the other still watches
        connected = svc.stats()["viewers_connected"]
        await svc.stop()
        return [len(b) for b in batches], connected

    assert asyncio.run(scenario()) == ([1, 1], 1)


@pytest.mark.parametrize("field", ["dut_id", "event_type", "duration", "length_bytes",
                                   "timestamp", "node_id", "session_id", "protocol"])
def test_event_without_required_field_is_rejected(field):
    with pytest.raises(ValueError, match=field):
        Event.from_dict(event_dict("2026-11-24T00:00:00Z", **{field: None}))


@pytest.mark.parametrize("field", ["dut_id", "event_type"])
def test_event_with_empty_required_string_is_rejected(field):
    with pytest.raises(ValueError, match=field):
        Event.from_dict(event_dict("2026-11-24T00:00:00Z", **{field: ""}))


@pytest.mark.parametrize("value", [1.5, True, "abc"])
def test_non_integer_duration_is_rejected(value):
    with pytest.raises(ValueError, match="duration"):
        Event.from_dict(event_dict("2026-11-24T00:00:00Z", duration=value))


def test_zero_duration_and_length_are_accepted():
    event = Event.from_dict(event_dict("2026-11-24T00:00:00Z", duration=0, length_bytes=0))
    assert (event.duration, event.length_bytes) == (0, 0)


def test_ingest_drops_events_missing_required_fields():
    svc = recording(LiveTimelineService(ReorderBuffer()))
    body = "\n".join(json.dumps(line) for line in [
        event_dict("2026-11-24T00:00:00Z"),
        event_dict("2026-11-24T00:00:01Z", dut_id=None),
        event_dict("2026-11-24T00:00:02Z", length_bytes=None),
    ]).encode()
    assert svc.ingest(body) == {"accepted": 1, "rejected": 2}
    assert len(svc._buffer) == 1


def test_zero_delay_releases_immediately_sorted_and_flags_late():
    """Show now: with delay 0 every tick releases what has arrived, sorted."""
    now = [0]
    buf = ReorderBuffer(delay_ns=0, clock=lambda: now[0])
    for offset in (300, 100, 200):
        buf.add(make(f"2026-11-24T00:00:00.000000{offset}Z"))
    first = buf.pop_ready()                          # same tick, no waiting
    assert [e.timestamp for e in first] == [
        "2026-11-24T00:00:00.000000100Z", "2026-11-24T00:00:00.000000200Z",
        "2026-11-24T00:00:00.000000300Z"]
    buf.add(make("2026-11-24T00:00:00.000000150Z"))  # older than already sent
    late = buf.pop_ready()
    assert len(late) == 1 and late[0].late is True



# --- Only the session being recorded is shown -----------------------------------------

def ingest(svc: LiveTimelineService, **fields) -> dict:
    return svc.ingest(json.dumps(event_dict("2026-11-24T00:00:00Z", **fields)).encode())


def test_nothing_recording_rejects_every_event():
    svc = LiveTimelineService(ReorderBuffer())
    assert ingest(svc) == {"accepted": 0, "rejected": 1}
    assert svc.stats()["rejected_not_this_session"] == {"no_session": 1}


def test_only_the_generated_session_and_dut_ids_are_accepted():
    svc = LiveTimelineService(ReorderBuffer())
    svc.recording_started("S-abc", "DUT-123")
    assert ingest(svc, session_id="S-abc", dut_id="DUT-123") == {"accepted": 1, "rejected": 0}
    assert ingest(svc, session_id="S-old", dut_id="DUT-123") == {"accepted": 0, "rejected": 1}
    assert ingest(svc, session_id="S-abc", dut_id="DUT-999") == {"accepted": 0, "rejected": 1}
    assert svc.stats()["rejected_not_this_session"] == {"other_session": 1, "wrong_dut": 1}
    assert svc.stats()["recording_session_id"] == "S-abc" and len(svc._buffer) == 1


def test_events_still_in_flight_after_stop_are_shown_for_a_grace_period():
    svc = LiveTimelineService(ReorderBuffer())
    svc.recording_started("S-abc", "DUT-123")
    svc.recording_stopped("S-abc", grace_s=60)
    assert ingest(svc, session_id="S-abc", dut_id="DUT-123")["accepted"] == 1
    svc.recording_stopped("S-abc")                        # no effect: not recording any more
    svc._ending = ("S-abc", "DUT-123", 0.0)               # grace period over
    assert ingest(svc, session_id="S-abc", dut_id="DUT-123") == {"accepted": 0, "rejected": 1}
    assert svc.recording_session_id is None


def test_a_new_session_replaces_the_old_one():
    svc = LiveTimelineService(ReorderBuffer())
    svc.recording_started("S-1", "DUT-1")
    svc.recording_stopped("S-1", grace_s=60)
    svc.recording_started("S-2", "DUT-1")
    assert ingest(svc, session_id="S-1", dut_id="DUT-1")["accepted"] == 0   # old session closed
    assert ingest(svc, session_id="S-2", dut_id="DUT-1")["accepted"] == 1


def test_bytes_that_are_not_utf8_are_rejected_not_an_error():
    svc = recording(LiveTimelineService(ReorderBuffer(delay_ns=1)))
    assert svc.ingest(b'{"timestamp": "\xff\xfe"}\n') == {"accepted": 0, "rejected": 1}


def test_events_not_shown_pass_their_sessions_on_for_a_recount():
    svc = LiveTimelineService(ReorderBuffer(delay_ns=0))
    told: list[set[str]] = []
    svc.on_events_outside_recording = told.append
    svc.recording_started("S-abc", "DUT-123")
    lines = [
        event_dict("2026-01-01T00:00:00Z", session_id="S-abc", dut_id="DUT-123"),
        event_dict("2026-01-01T00:00:01Z", session_id="S-old", dut_id="DUT-123"),
        event_dict("2026-01-01T00:00:02Z", session_id="S-old", dut_id="DUT-123"),
        event_dict("2026-01-01T00:00:03Z", session_id="S-abc", dut_id="DUT-9"),
    ]
    body = "\n".join(json.dumps(line) for line in lines).encode()
    assert svc.ingest(body) == {"accepted": 1, "rejected": 3}
    # one call per batch, with every session whose events were not shown
    assert told == [{"S-old", "S-abc"}]

    # a batch where every event is shown tells nothing
    svc.ingest(json.dumps(lines[0]).encode())
    assert told == [{"S-old", "S-abc"}]


def test_a_failing_recount_hook_never_fails_the_ingest():
    svc = LiveTimelineService(ReorderBuffer(delay_ns=0))

    def broken(_session_ids: set[str]) -> None:
        raise RuntimeError("boom")

    svc.on_events_outside_recording = broken
    body = json.dumps(event_dict("2026-01-01T00:00:00Z", session_id="S-old")).encode()
    # nothing is recording: the event is not shown, and /ingest still answers
    assert svc.ingest(body) == {"accepted": 0, "rejected": 1}
