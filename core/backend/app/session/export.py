"""Write a stored session to a folder: session.json, events.ndjson, SHA256SUMS.

Module: session export
Purpose: These folders can end up as evidence, so a folder is written whole or
    not at all: the files go to a hidden ".partial" folder first, which is
    renamed into place once every file and checksum is written. A failed
    export leaves the earlier folder (if any) untouched and no partial folder.
Owner: Full Stack team

The folder name follows the web application's old rule (sessionFolder.js):
"<safe name>_<safe session id>". One difference: that code cuts a name to 60
UTF-16 code units, this cuts it to 60 characters (code points). They differ
only for names with characters outside the Basic Multilingual Plane, such as
emoji, where this keeps more of the name.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
from pathlib import Path

from app.errors import NotFound
from app.models.session import PageRequest, StoredSession
from app.session.service import SessionService, decode_cursor

# How many events are read from storage at a time.
EXPORT_PAGE_SIZE = 5000
MAX_NAME_LENGTH = 60

log = logging.getLogger(__name__)

_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# JavaScript's \s also matches U+FEFF, which Python's does not. (Python's also
# matches \x1c-\x1f, but the rule above has already replaced those.)
_WHITESPACE = re.compile(r"[\s\ufeff]+")


def safe_name(text: str | None) -> str:
    """Make text safe as a folder name on Windows, macOS and Linux.

    Args:
        text: The name; None is allowed.

    Returns:
        The name with reserved characters replaced by "_", runs of whitespace
        made one space, trailing dots and spaces removed, cut to 60
        characters; "session" if nothing is left.
    """
    cleaned = _UNSAFE.sub("_", "" if text is None else str(text))
    cleaned = _WHITESPACE.sub(" ", cleaned).strip()
    cleaned = cleaned.rstrip(". ")
    return cleaned[:MAX_NAME_LENGTH] or "session"


def session_folder_name(session: StoredSession) -> str:
    """The folder a session is saved in: its name, then its ID, so two
    sessions with the same name never share a folder."""
    return f"{safe_name(session.name)}_{safe_name(session.session_id)}"


class SessionExporter:
    """Writes stored sessions into export_dir, one folder per session."""

    def __init__(self, service: SessionService, export_dir: Path):
        self._service = service
        self._dir = Path(export_dir)
        # One export at a time: two writes of one session would share a
        # partial folder.
        self._lock = asyncio.Lock()

    @property
    def export_dir(self) -> Path:
        """The folder that holds one folder per exported session."""
        return self._dir

    @contextlib.asynccontextmanager
    async def reading(self):
        """Hold off exports while the caller reads a session's folder, so a
        re-export cannot replace the folder part way through."""
        async with self._lock:
            yield

    def folder_for(self, session_id: str) -> Path | None:
        """The folder a session was exported to, or None if there is none."""
        suffix = "_" + safe_name(session_id)
        try:
            found = sorted(
                p
                for p in self._dir.iterdir()
                if p.is_dir()
                and p.name.endswith(suffix)
                and not p.name.endswith((".partial", ".old"))
            )
        except FileNotFoundError:
            return None
        return found[0] if found else None

    async def write(self, session_id: str) -> Path:
        """Write a session's folder, replacing an earlier one.

        Args:
            session_id: A stopped session whose events are counted.

        Returns:
            The folder.

        Raises:
            NotFound: If the session is unknown or not stored yet.
            StorageUnavailable: If its events cannot be read.
            OSError: If the files cannot be written.
        """
        async with self._lock:
            sessions = await self._service.read_stored_sessions()
            session = next((s for s in sessions if s.session_id == session_id), None)
            if session is None:
                raise NotFound(f"Session {session_id} is not stored")
            name = session_folder_name(session)
            final = self._dir / name
            partial = self._dir / f".{name}.partial"
            await asyncio.to_thread(self._start_partial, partial)
            try:
                lines = await self._write_files(session, partial)
                await self._check_still_stored(session, lines)
                await self._swap(partial, final)
            except BaseException:
                # Safe here: _swap returns only when its thread is finished.
                await asyncio.to_thread(shutil.rmtree, partial, True)
                raise
            return final

    async def _check_still_stored(self, session: StoredSession, lines: int) -> None:
        """Refuse to publish a folder whose session was deleted while it was
        being written: the events may have been read only in part."""
        session_id = session.session_id
        if self._service.is_deleting(session_id):
            raise NotFound(f"Session {session_id} is being deleted")
        stored = await self._service.read_stored_sessions()
        if not any(s.session_id == session_id for s in stored):
            raise NotFound(f"Session {session_id} is not stored")
        if session.event_count is not None and lines != session.event_count:
            log.warning(
                "Export of session %s wrote %d events; the session counts %d",
                session_id,
                lines,
                session.event_count,
            )

    async def _swap(self, partial: Path, final: Path) -> None:
        """Put the partial folder in place; a cancel waits for it to finish.

        The swap runs in a thread that cannot be stopped, so the task waits
        for it (the lock stays held) and only then passes the cancel on.
        """
        swap = asyncio.ensure_future(
            asyncio.to_thread(self._put_in_place, partial, final)
        )
        cancelled = False
        while not swap.done():
            try:
                await asyncio.shield(swap)
            except asyncio.CancelledError:
                cancelled = True
        if cancelled:
            # The swap is done; the partial folder is gone or kept as it was.
            swap.exception()
            raise asyncio.CancelledError
        swap.result()

    def _start_partial(self, partial: Path) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(partial, ignore_errors=True)  # left by a crash
        partial.mkdir()

    async def _write_files(self, session: StoredSession, partial: Path) -> int:
        details = (session.model_dump_json(indent=2) + "\n").encode("utf-8")
        sums = {
            "session.json": await asyncio.to_thread(
                _write_bytes, partial / "session.json", details
            )
        }
        digest = hashlib.sha256()
        written = 0
        out = await asyncio.to_thread(open, partial / "events.ndjson", "wb")
        try:
            cursor = None
            while True:
                page = await self._service.read_events_page(
                    session.session_id,
                    PageRequest(
                        size=EXPORT_PAGE_SIZE,
                        after=decode_cursor(cursor) if cursor else None,
                    ),
                )
                lines = "".join(
                    json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
                    for event in page.events
                ).encode("utf-8")
                digest.update(lines)
                written += len(page.events)
                await asyncio.to_thread(out.write, lines)
                if page.next is None:
                    break
                if page.next == cursor:
                    raise RuntimeError("The events page did not move on")
                cursor = page.next
            await asyncio.to_thread(_sync, out)
        finally:
            await asyncio.to_thread(out.close)
        sums["events.ndjson"] = digest.hexdigest()
        text = "".join(f"{hexdigest}  {file}\n" for file, hexdigest in sums.items())
        await asyncio.to_thread(
            _write_bytes, partial / "SHA256SUMS", text.encode("utf-8")
        )
        return written

    def _put_in_place(self, partial: Path, final: Path) -> None:
        # os.replace cannot put a folder onto a full one, so the old one is
        # moved aside first and put back if the rename fails.
        aside = self._dir / f".{final.name}.old"
        shutil.rmtree(aside, ignore_errors=True)
        had_old = final.exists()
        if had_old:
            os.replace(final, aside)
        try:
            os.replace(partial, final)
        except BaseException:
            if had_old:
                os.replace(aside, final)
            raise
        shutil.rmtree(aside, ignore_errors=True)


def _sync(out) -> None:
    out.flush()
    os.fsync(out.fileno())


def _write_bytes(path: Path, data: bytes) -> str:
    """Write a file, flushed to disk; return the SHA-256 of what was written."""
    with open(path, "wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    return hashlib.sha256(data).hexdigest()
