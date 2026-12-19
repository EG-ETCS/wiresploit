"""Session export: folder names, the three files, checksums, atomic writes."""

import asyncio
import hashlib
import json
from types import SimpleNamespace

import pytest

from app.errors import NotFound, StorageUnavailable
from app.session import export
from app.session.export import SessionExporter, safe_name, session_folder_name
from tests.session_helpers import build, record_session, stored_event


def make(tmp_path, events=None, counted=True):
    client, _, _ = build()
    session = record_session(client, events, counted=counted)
    service = client.app.state.session_service
    return client, service, session, SessionExporter(service, tmp_path)


def run(coro):
    return asyncio.run(coro)


def test_folder_names_match_the_frontend():
    assert safe_name("Door: test/1?") == "Door_ test_1_"
    assert safe_name("  ...") == "session"
    assert safe_name(None) == "session"
    assert safe_name("a\x01b") == "a_b"
    assert safe_name("a\t\nb") == "a__b"  # control characters, as in the frontend
    assert safe_name("a  \u00a0\ufeff b. .") == "a b"
    assert len(safe_name("x" * 200)) == 60
    named = SimpleNamespace(name="Smart lock", session_id="S-1a2b")
    assert session_folder_name(named) == "Smart lock_S-1a2b"


def test_export_writes_details_events_and_checksums(tmp_path):
    events = [stored_event(n) for n in range(3)]
    _, _, session, exporter = make(tmp_path, events)
    folder = run(exporter.write(session["session_id"]))
    assert folder == exporter.folder_for(session["session_id"])
    assert sorted(p.name for p in folder.iterdir()) == [
        "SHA256SUMS",
        "events.ndjson",
        "session.json",
    ]
    lines = (folder / "events.ndjson").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3
    assert [json.loads(line)["psf"]["event_id"] for line in lines] == [
        f"e-pi-a-{n}" for n in range(3)
    ]
    details = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    assert details["session_id"] == session["session_id"]
    assert details["dut"]["name"] == "Smart lock"
    sums = (folder / "SHA256SUMS").read_text(encoding="utf-8")
    assert [line.split("  ")[1] for line in sums.splitlines()] == [
        "session.json",
        "events.ndjson",
    ]
    for line in sums.splitlines():
        digest, name = line.split("  ")
        assert digest == hashlib.sha256((folder / name).read_bytes()).hexdigest()
    assert not list(tmp_path.glob(".*"))


def test_export_pages_through_every_event(tmp_path, monkeypatch):
    monkeypatch.setattr(export, "EXPORT_PAGE_SIZE", 2)
    _, _, session, exporter = make(tmp_path, [stored_event(n) for n in range(5)])
    folder = run(exporter.write(session["session_id"]))
    assert len((folder / "events.ndjson").read_text(encoding="utf-8").splitlines()) == 5


def test_export_of_a_session_with_no_events(tmp_path):
    _, _, session, exporter = make(tmp_path, [])
    folder = run(exporter.write(session["session_id"]))
    assert (folder / "events.ndjson").stat().st_size == 0
    sums = (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert sums[1] == f"{hashlib.sha256(b'').hexdigest()}  events.ndjson"


def test_export_leaves_no_partial_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(export, "EXPORT_PAGE_SIZE", 2)
    _, service, session, exporter = make(tmp_path, [stored_event(n) for n in range(5)])
    real = service.read_events_page
    calls = []

    async def failing(session_id, request):
        calls.append(1)
        if len(calls) == 2:
            raise StorageUnavailable("Elasticsearch is down")
        return await real(session_id, request)

    monkeypatch.setattr(service, "read_events_page", failing)
    with pytest.raises(StorageUnavailable):
        run(exporter.write(session["session_id"]))
    assert list(tmp_path.iterdir()) == []
    assert exporter.folder_for(session["session_id"]) is None


def test_a_failed_export_keeps_the_earlier_folder(tmp_path, monkeypatch):
    _, service, session, exporter = make(tmp_path, [stored_event(0)])
    folder = run(exporter.write(session["session_id"]))
    before = (folder / "SHA256SUMS").read_bytes()

    async def failing(session_id, request):
        raise StorageUnavailable("down")

    monkeypatch.setattr(service, "read_events_page", failing)
    with pytest.raises(StorageUnavailable):
        run(exporter.write(session["session_id"]))
    assert (folder / "SHA256SUMS").read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == [folder.name]


def test_export_again_replaces_the_folder(tmp_path):
    _, service, session, exporter = make(tmp_path, [stored_event(n) for n in range(3)])
    session_id = session["session_id"]
    folder = run(exporter.write(session_id))
    service._events.events[session_id].append(
        dict(stored_event(3), session_id=session_id, dut_id=session["dut_id"])
    )
    again = run(exporter.write(session_id))
    assert again == folder
    assert len((folder / "events.ndjson").read_text(encoding="utf-8").splitlines()) == 4
    assert [p.name for p in tmp_path.iterdir()] == [folder.name]


def test_non_ascii_text_is_written_as_utf8_with_unix_newlines(tmp_path):
    event = stored_event(0)
    event["psf"]["note"] = "Tür ✓"
    _, _, session, exporter = make(tmp_path, [event])
    folder = run(exporter.write(session["session_id"]))
    raw = (folder / "events.ndjson").read_bytes()
    assert "Tür ✓".encode() in raw and raw.endswith(b"\n") and b"\r" not in raw


def test_unknown_session_is_not_found(tmp_path):
    _, _, _, exporter = make(tmp_path, [])
    with pytest.raises(NotFound):
        run(exporter.write("S-nope"))
    assert exporter.folder_for("S-nope") is None


def test_a_session_not_counted_yet_is_not_found(tmp_path):
    _, _, session, exporter = make(tmp_path, [stored_event(0)], counted=False)
    with pytest.raises(NotFound):
        run(exporter.write(session["session_id"]))


def test_a_cancel_during_the_swap_leaves_a_complete_folder(tmp_path, monkeypatch):
    import threading

    _, _, session, exporter = make(tmp_path, [stored_event(n) for n in range(3)])
    inside, release = threading.Event(), threading.Event()
    real = exporter._put_in_place

    def slow(partial, final):
        inside.set()
        release.wait(10)
        real(partial, final)

    monkeypatch.setattr(exporter, "_put_in_place", slow)

    async def scenario():
        task = asyncio.ensure_future(exporter.write(session["session_id"]))
        while not inside.is_set():
            await asyncio.sleep(0.01)
        task.cancel()
        await asyncio.sleep(0.05)
        assert exporter._lock.locked()  # held until the swap is done
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not exporter._lock.locked()

    run(scenario())
    folder = exporter.folder_for(session["session_id"])
    assert [p.name for p in tmp_path.iterdir()] == [folder.name]
    for line in (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ")
        assert digest == hashlib.sha256((folder / name).read_bytes()).hexdigest()
    assert len((folder / "events.ndjson").read_text(encoding="utf-8").splitlines()) == 3
