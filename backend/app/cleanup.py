"""Deletes raw files that must not wait any longer, for every organization.

It runs in a thread of the API, once at the start and then every few minutes. It works for no user, so row-level
security shows it no data: it can only call the five functions of migration 15. Every step can be repeated, so a crash
at any point is made good by the next run.
"""

import logging
import threading
import time
from datetime import UTC, datetime, timedelta
from itertools import batched
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from psycopg import Cursor
from pydantic import BaseModel

from app.database import Database
from app.errors import AppError, ErrorBody
from app.raw_files import RawFileStore, RawFilesUnavailable

logger = logging.getLogger(__name__)

EVERY_SECONDS = 5 * 60
AFTER_AN_ERROR_SECONDS = 60
LOOK_AT_THE_STORE_SECONDS = 60 * 60
# A file is recorded before it is stored, so an unknown one is always a leftover. The hour is a second safeguard.
UNKNOWN_FOR = timedelta(hours=1)
SILENT_FOR_SECONDS = 60 * 60
_AT_ONCE = 500


class Cleanup:
    def __init__(self, database: Database, store: RawFileStore) -> None:
        self._database = database
        self._store = store
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_finished = time.monotonic()
        self._last_look: float | None = None
        self._files_are_late = False

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="raw-file-cleanup", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)

    @property
    def is_late(self) -> bool:
        """Also true if the thread died or hangs."""
        return self._files_are_late or time.monotonic() - self._last_finished > SILENT_FOR_SECONDS

    def _run(self) -> None:
        wait = 0
        while not self._stop.wait(wait):
            wait = EVERY_SECONDS
            try:
                self.run_once()
            except Exception as error:  # whatever happened, the next run must come
                logger.error("The raw-file cleanup stopped halfway: %s", type(error).__name__)
                wait = AFTER_AN_ERROR_SECONDS

    def run_once(self) -> None:
        """Files that the store cannot delete now are tried again in the next run."""
        with self._database.cleanup_transaction() as connection:
            while (_one(connection.execute("select app.expire_overdue_uploads()"))) and not self._stop.is_set():
                pass
        self._delete_files_of_ended_uploads()
        now = time.monotonic()
        if self._last_look is None or now - self._last_look >= LOOK_AT_THE_STORE_SECONDS:
            self._delete_unknown_files()
            self._last_look = now
        with self._database.cleanup_transaction() as connection:
            self._files_are_late = bool(_one(connection.execute("select app.raw_files_are_late()")))
        if self._files_are_late:
            logger.error("At least one raw file is still stored more than an hour after its limit")
        self._last_finished = time.monotonic()

    def _delete_files_of_ended_uploads(self) -> None:
        after: UUID | None = None
        while True:
            with self._database.cleanup_transaction() as connection:
                files = connection.execute("select * from app.raw_files_to_delete(%s)", [after]).fetchall()
            if not files:
                return
            for file_id, storage_key in files:
                if self._stop.is_set():
                    return
                after = file_id
                try:
                    self._store.delete(storage_key)
                except (RawFilesUnavailable, ValueError):  # one odd key must not keep the files after it
                    logger.error("The raw file of upload file %s may still exist", file_id)
                    continue
                with self._database.cleanup_transaction() as connection:
                    connection.execute("select app.raw_file_is_deleted(%s)", [file_id])

    def _delete_unknown_files(self) -> None:
        """Such as one that arrived after its deletion, or that a restored database backup has forgotten."""
        limit = datetime.now(UTC) - UNKNOWN_FOR
        all_gone = True
        old = (key for key, changed_at in self._store.list() if changed_at < limit)
        for keys in batched(old, _AT_ONCE):
            with self._database.cleanup_transaction() as connection:
                rows = connection.execute("select app.unexpected_raw_files(%s)", [list(keys)]).fetchall()
            for (key,) in rows:
                if self._stop.is_set():
                    return
                logger.error("A stored raw file belongs to no waiting upload, so it is deleted")
                try:
                    self._store.delete(key)
                except RawFilesUnavailable:
                    all_gone = False
        if not all_gone:
            raise RawFilesUnavailable  # the run counts as unfinished, so /health/cleanup reports it if this goes on


def _one(cursor: Cursor[tuple[Any, ...]]) -> Any:
    row = cursor.fetchone()
    return row[0] if row else None


router = APIRouter(tags=["health"])


class CleanupHealth(BaseModel):
    status: Literal["ok"] = "ok"


@router.get("/health/cleanup", responses={503: {"model": ErrorBody}})
async def cleanup_health(request: Request) -> CleanupHealth:
    """For an uptime monitor, which can send an alert. Public, so it gives no numbers. Reads memory only."""
    cleanup: Cleanup | None = request.app.state.cleanup
    if cleanup is None or cleanup.is_late:
        raise AppError("The deletion of raw files is late.", 503)
    return CleanupHealth()
