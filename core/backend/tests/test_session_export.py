"""Session export: folder names, the three files, checksums, atomic writes."""

import asyncio
import contextlib
import hashlib
import json
from datetime import timedelta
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


def count_and_export(service):
    """One sync turn's count step and export step."""
    service._count_after = timedelta(0)
    run(service._export(run(service.count_stopped_sessions())))


def test_a_counted_session_is_exported(tmp_path):
    _, service, session, exporter = make(tmp_path, [stored_event(0)], counted=False)
    service.exporter = exporter
    count_and_export(service)
    assert exporter.folder_for(session["session_id"]).is_dir()


def test_a_recounted_session_is_exported_again(tmp_path):
    _, service, session, exporter = make(tmp_path, [stored_event(n) for n in range(3)])
    service.exporter = exporter
    session_id = session["session_id"]
    service._events.events[session_id].append(
        dict(stored_event(3), session_id=session_id, dut_id=session["dut_id"])
    )
    service._events.counts[session_id] = 4
    run(service._export(run(service.recount_sessions())))
    folder = exporter.folder_for(session_id)
    assert len((folder / "events.ndjson").read_text(encoding="utf-8").splitlines()) == 4


def test_export_failure_does_not_stop_sync(tmp_path, caplog):
    _, service, session, _ = make(tmp_path, [stored_event(0)], counted=False)
    calls = []

    class Failing:
        async def write(self, session_id):
            calls.append(session_id)
            raise OSError("disk full")

    service.exporter = Failing()
    service._count_after = timedelta(0)

    async def one_turn():
        task = asyncio.create_task(service.run_sync(0))
        await asyncio.sleep(0.05)
        task.cancel()

    with caplog.at_level("WARNING"):
        run(one_turn())
    assert calls == [session["session_id"]]
    assert caplog.text.count("session sync paused") == 1
    assert "disk full" in caplog.text


def test_a_session_being_deleted_is_not_exported(tmp_path):
    _, service, session, exporter = make(tmp_path, [stored_event(0)])
    service._deleting.add(session["session_id"])
    run(service._export([session["session_id"]]))
    assert exporter.folder_for(session["session_id"]) is None


def test_deleting_a_session_keeps_its_export(tmp_path):
    client, _, session, exporter = make(tmp_path, [stored_event(0)])
    folder = run(exporter.write(session["session_id"]))
    assert client.delete(f"/sessions/{session['session_id']}").status_code == 200
    assert folder.is_dir()


def test_export_dir_setting(monkeypatch):
    from pathlib import Path

    from app.config import load_settings

    monkeypatch.setenv("WIRESPLOIT_DATA_DIR", "/x")
    monkeypatch.delenv("WIRESPLOIT_EXPORT_DIR", raising=False)
    assert load_settings().export_dir == Path("/x/sessions")
    monkeypatch.setenv("WIRESPLOIT_EXPORT_DIR", "/y")
    assert load_settings().export_dir == Path("/y")


def test_sync_results_are_not_exported(tmp_path):
    _, service, _, _ = make(tmp_path, [stored_event(0)])
    written = []
    marker = object()  # stands for a NodeResult: hashable, not a session ID

    class Recording:
        async def write(self, session_id):
            written.append(session_id)

    async def fake_sync():
        return [marker]

    service.exporter = Recording()
    service.sync = fake_sync

    async def one_turn():
        task = asyncio.create_task(service.run_sync(0))
        await asyncio.sleep(0.05)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    run(one_turn())
    assert marker not in written


# --- Routes (Task 13) ---------------------------------------------------------


def make_routes(tmp_path, events=None, counted=True):
    client, service, session, exporter = make(tmp_path, events, counted)
    service.exporter = exporter
    return client, session, exporter


def test_export_route_returns_a_zip_and_writes_the_folder(tmp_path):
    import io
    import zipfile

    client, session, exporter = make_routes(tmp_path, [stored_event(0)])
    assert exporter.folder_for(session["session_id"]) is None
    response = client.get(f"/sessions/{session['session_id']}/export")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    name = exporter.folder_for(session["session_id"]).name
    disposition = response.headers["content-disposition"]
    assert disposition.startswith(f'attachment; filename="{name}.zip"')
    assert "filename*=UTF-8''Lock%20run%201_" in disposition
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert sorted(archive.namelist()) == [
            f"{name}/SHA256SUMS",
            f"{name}/events.ndjson",
            f"{name}/session.json",
        ]
        assert len(archive.read(f"{name}/events.ndjson").splitlines()) == 1


def test_export_route_ascii_filename_for_odd_names(tmp_path):
    client, session, exporter = make_routes(tmp_path, [])
    run(exporter.write(session["session_id"]))
    folder = exporter.folder_for(session["session_id"])
    folder.rename(folder.with_name('caf\u00e9"x_' + session["session_id"]))
    response = client.get(f"/sessions/{session['session_id']}/export")
    disposition = response.headers["content-disposition"]
    assert 'filename="caf_' in disposition
    assert "filename*=UTF-8''caf%C3%A9%22x_" in disposition


def test_export_route_unknown_session_is_404(tmp_path):
    client, _, _ = make_routes(tmp_path)
    assert client.get("/sessions/S-nope/export").status_code == 404


def test_export_route_open_session_is_409(tmp_path):
    client, session, _ = make_routes(tmp_path, [], counted=False)
    response = client.get(f"/sessions/{session['session_id']}/export")
    assert response.status_code == 409
    assert f"Session {session['session_id']} is not stored yet" in response.text


def test_export_folder_route(tmp_path):
    client, _, _ = make_routes(tmp_path)
    assert client.get("/sessions/export-folder").json() == {"folder": str(tmp_path)}


def test_export_routes_without_an_exporter_are_503(tmp_path):
    client, _, session, _ = make(tmp_path)
    assert client.get("/sessions/export-folder").status_code == 503
    assert client.get(f"/sessions/{session['session_id']}/export").status_code == 503


# --- Review fixes -------------------------------------------------------------


def test_a_session_name_with_a_leading_dot_is_found_and_downloaded(tmp_path):
    client, session, exporter = make_routes(tmp_path, [stored_event(0)])
    service = client.app.state.session_service
    session_id = session["session_id"]
    record = run(service._repository.get(session_id))
    run(service._repository.save(record.model_copy(update={"name": ".retest"})))
    folder = run(exporter.write(session_id))
    assert folder.name == f".retest_{session_id}"
    assert exporter.folder_for(session_id) == folder
    assert client.get(f"/sessions/{session_id}/export").status_code == 200
    assert not list(tmp_path.glob(".*.partial"))


def test_folder_for_ignores_partial_and_aside_folders(tmp_path):
    _, _, session, exporter = make(tmp_path, [])
    session_id = session["session_id"]
    (tmp_path / f".x_{session_id}.partial").mkdir()
    (tmp_path / f".x_{session_id}.old").mkdir()
    assert exporter.folder_for(session_id) is None


def test_a_delete_during_the_export_leaves_no_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(export, "EXPORT_PAGE_SIZE", 2)
    _, service, session, exporter = make(tmp_path, [stored_event(n) for n in range(5)])
    session_id = session["session_id"]
    real = service.read_events_page
    calls = []

    async def deleting(sid, request):
        calls.append(1)
        if len(calls) == 2:
            service._deleting.add(sid)
        return await real(sid, request)

    monkeypatch.setattr(service, "read_events_page", deleting)
    with pytest.raises(NotFound):
        run(exporter.write(session_id))
    assert list(tmp_path.iterdir()) == []


def test_a_count_mismatch_is_logged_not_fatal(tmp_path, caplog):
    _, service, session, exporter = make(tmp_path, [stored_event(0)])
    session_id = session["session_id"]
    record = run(service._repository.get(session_id))
    run(service._repository.save(record.model_copy(update={"event_count": 7})))
    with caplog.at_level("WARNING"):
        folder = run(exporter.write(session_id))
    assert folder.is_dir()
    assert "wrote 1 events; the session counts 7" in caplog.text
