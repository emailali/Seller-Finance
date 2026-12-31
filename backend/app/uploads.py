"""Step 1 of the pipeline: receive statement files under limits. Nothing here reads what a file says.

The browser starts an upload, sends each file as the plain body of one request, and can cancel. The original file name
is never asked for, because it can hold a person's name.

The order of the steps is what keeps a raw file from being forgotten: a file has a row before it is stored, a row is
marked as deleted only after the store confirms it, and a file is stored only while its upload is locked and open.
"""

import asyncio
import hashlib
import logging
import tempfile
import threading
import time
from collections import Counter
from collections.abc import AsyncIterator, Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Annotated, Any, BinaryIO, Literal, get_args
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from psycopg import Connection, Cursor
from psycopg.errors import LockNotAvailable
from psycopg.rows import dict_row
from pydantic import AfterValidator, BaseModel
from starlette.requests import ClientDisconnect

from app.audit import record
from app.errors import AppError
from app.inspect_worker import MAX_SECONDS, encoding_of
from app.inspection import PROBLEMS, Findings, InspectionUnavailable, Problem, Sheet, inspect_file
from app.raw_files import MAX_FILE_BYTES, RawFileMissing, RawFileStore, RawFilesUnavailable
from app.reports import ReportType
from app.sessions import CurrentMember, Member

logger = logging.getLogger(__name__)

MAX_FILES = 20  # a month of one client: statements, orders, invoices, the bank and more
MAX_OPEN_UPLOADS = 20
MAX_WAITING_BYTES = 200 * 1024 * 1024  # all raw files of one organization together
SHOWN = 50

IDLE_SECONDS = 20.0
TOTAL_SECONDS = 300.0
DISCARD_BYTES = 30 * 1024 * 1024
DISCARD_SECONDS = 20.0
INSPECTIONS_AT_ONCE = 1  # each one can use 256 MB, and a small server has 512 MB
INSPECTION_WAIT_SECONDS = 5.0
MAX_AT_ONCE = 4  # each one holds a thread and a database connection while it is stored
MAX_AT_ONCE_PER_ORGANIZATION = 2

FileType = Literal["csv", "xlsx"]
State = Literal[
    "uploaded",
    "inspected",
    "identified",
    "mapped",
    "validated",
    "previewed",
    "confirmed",
    "processing",
    "processed",
    "failed",
    "cancelled",
    "expired",
    "reset",
]
FINAL_STATES = ["processed", "failed", "cancelled", "expired", "reset"]

UtcTime = Annotated[datetime, AfterValidator(lambda value: value.astimezone(UTC))]


class UploadFile(BaseModel):
    id: UUID
    file_type: FileType
    size_bytes: int
    sha256: str
    created_at: UtcTime
    raw_expires_at: UtcTime
    raw_deleted_at: UtcTime | None  # null means that the raw file may still exist
    refused_code: str | None  # why this file was set aside while the others went on


class Upload(BaseModel):
    id: UUID
    state: State
    failure_code: str | None
    marketplace_account_id: UUID | None = None  # known from Identify on
    report_type: ReportType | None  # known from Identify on
    currency: str | None = None  # of all its amounts. Null before Identify, and for a report without amounts
    currency_found: str | None = None  # what the files name. Another one than `currency` if a member corrected it
    currency_note: str | None = None  # what the files say, as printed. Only shown
    currency_note_is_unread: bool = False  # some of that names no currency
    created_at: UtcTime
    files: list[UploadFile]


class UploadLimits(BaseModel):
    max_file_bytes: int = MAX_FILE_BYTES
    max_files: int = MAX_FILES
    file_types: list[FileType] = ["csv", "xlsx"]


class UploadList(BaseModel):
    uploads: list[Upload]
    limits: UploadLimits


class FileProblem(BaseModel):
    code: Problem
    detail: str


class InspectedFile(BaseModel):
    file_id: UUID
    problem: FileProblem | None
    encoding: Literal["utf-8", "utf-16"] | None
    delimiter: Literal[",", ";", "\t", "|"] | None
    sheets: list[Sheet]


class Inspection(BaseModel):
    """`files` is shown once and never stored, because a file without a header has data where its header should be."""

    upload: Upload
    files: list[InspectedFile]


class UploadSlots:
    """How many files are being received right now. Kept in memory, and only touched from the event loop."""

    def __init__(self) -> None:
        self._taken: Counter[UUID] = Counter()

    @contextmanager
    def take(self, organization_id: UUID) -> Iterator[None]:
        if self._taken[organization_id] >= MAX_AT_ONCE_PER_ORGANIZATION:
            raise AppError("Other files are still uploading. Wait for them and try again.", 429, {"Retry-After": "5"})
        if self._taken.total() >= MAX_AT_ONCE:
            raise AppError("The service is busy. Please try again in a moment.", 503, {"Retry-After": "5"})
        self._taken[organization_id] += 1
        try:
            yield
        finally:
            self._taken[organization_id] -= 1
            if not self._taken[organization_id]:
                del self._taken[organization_id]


def get_raw_files(request: Request) -> RawFileStore:
    store: RawFileStore = request.app.state.raw_files
    return store


RawFiles = Annotated[RawFileStore, Depends(get_raw_files)]

router = APIRouter(prefix="/v1/uploads", tags=["uploads"])

_FILE_COLUMNS = "id, file_type, size_bytes, sha256, created_at, raw_expires_at, raw_deleted_at, refused_code"


def _uploads(cursor: Cursor[dict[str, Any]], organization_id: UUID, upload_id: UUID | None = None) -> list[Upload]:
    batches = cursor.execute(
        """select id, state, failure_code, marketplace_account_id, report_type, currency, currency_found, currency_note,
                  currency_note_is_unread, created_at from app.upload_batches
           where organization_id = %s and (%s::uuid is null or id = %s)
           order by state = any(%s), created_at desc, id limit %s""",
        [organization_id, upload_id, upload_id, FINAL_STATES, SHOWN],
    ).fetchall()
    files: dict[UUID, list[UploadFile]] = {batch["id"]: [] for batch in batches}
    for row in cursor.execute(
        f"""select upload_batch_id, {_FILE_COLUMNS} from app.upload_files
            where organization_id = %s and upload_batch_id = any(%s) order by created_at, id""",
        [organization_id, list(files)],
    ):
        files[row.pop("upload_batch_id")].append(UploadFile(**row))
    return [Upload(**batch, files=files[batch["id"]]) for batch in batches]


def read_upload(cursor: Cursor[dict[str, Any]], organization_id: UUID, upload_id: UUID) -> Upload:
    found = _uploads(cursor, organization_id, upload_id)
    if not found:
        raise not_found()
    return found[0]


def not_found() -> AppError:
    return AppError("This upload was not found.", 404)


def lock_upload(connection: Connection, organization_id: UUID, upload_id: UUID) -> str:
    """Returns the state, which stays as it is until the transaction ends."""
    connection.execute("set local lock_timeout = '10s'")
    try:
        row = connection.execute(
            "select state from app.upload_batches where organization_id = %s and id = %s for update",
            [organization_id, upload_id],
        ).fetchone()
    except LockNotAvailable:
        raise AppError("A file is still being saved to this upload. Try again in a moment.", 409) from None
    if row is None:
        raise not_found()
    return str(row[0])


def _require_open(state: str) -> None:
    if state != "uploaded":
        raise AppError("This upload no longer takes files. Start a new one.", 409)


def _lock_limits(connection: Connection, organization_id: UUID) -> None:
    """Two requests must not both see the last free place."""
    connection.execute("select pg_advisory_xact_lock(hashtextextended('uploads:' || %s, 0))", [str(organization_id)])


@router.get("")
def list_uploads(member: CurrentMember) -> UploadList:
    """Open ones first, then the newest, with the limits that the screen should mention."""
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return UploadList(uploads=_uploads(cursor, member.organization_id), limits=UploadLimits())


@router.get("/{upload_id}")
def get_upload(upload_id: UUID, member: CurrentMember) -> Upload:
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return read_upload(cursor, member.organization_id, upload_id)


@router.post("", status_code=201)
def start_upload(member: CurrentMember) -> Upload:
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        _lock_limits(connection, member.organization_id)
        waiting = cursor.execute(
            "select count(*) from app.upload_batches where organization_id = %s and state <> all(%s)",
            [member.organization_id, FINAL_STATES],
        ).fetchone()
        if waiting and waiting["count"] >= MAX_OPEN_UPLOADS:
            raise AppError(f"You already have {MAX_OPEN_UPLOADS} open uploads. Cancel one first.", 409)
        batch = cursor.execute(
            """insert into app.upload_batches (organization_id, created_by) values (%s, %s)
               returning id, state, failure_code, report_type, created_at""",
            [member.organization_id, member.user_id],
        ).fetchone()
    if batch is None:
        raise RuntimeError("An upload could not be created")
    return Upload(**batch, files=[])


@router.post(
    "/{upload_id}/files",
    status_code=201,
    responses={200: {"model": UploadFile, "description": "This upload already has the same file"}},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def add_file(
    upload_id: UUID, file_type: FileType, member: CurrentMember, store: RawFiles, request: Request, response: Response
) -> UploadFile:
    """The body is the file itself. Sending the same file again is safe, and finishes one that was cut off."""
    try:
        file, is_new = await _take_file(upload_id, file_type, member, store, request)
    except AppError as error:
        if error.status_code not in (400, 408):  # those senders are gone, or have had their time
            await _discard_rest(request)
        raise
    response.status_code = 201 if is_new else 200
    return file


async def _take_file(
    upload_id: UUID, file_type: FileType, member: Member, store: RawFileStore, request: Request
) -> tuple[UploadFile, bool]:
    if request.headers.get("content-encoding", "identity").lower() != "identity":
        raise AppError("Send the file as it is, without compressing the request.", 415)
    declared = request.headers.get("content-length", "")
    if declared.isdecimal() and int(declared) > MAX_FILE_BYTES:
        raise _too_large()

    slots: UploadSlots = request.app.state.upload_slots
    with slots.take(member.organization_id):
        await run_in_threadpool(_check_before_receiving, member, upload_id)
        # The file has no name on disk, so nothing is left behind if this process is killed.
        with tempfile.TemporaryFile() as received:
            size, sha256 = await _receive(request, received)
            file_type = _type_by_content(file_type, received)
            hours = request.app.state.settings.raw_file_max_age_hours
            return await run_in_threadpool(_save, member, upload_id, file_type, size, sha256, received, store, hours)


@router.post("/{upload_id}/cancel")
def cancel_upload(upload_id: UUID, member: CurrentMember, store: RawFiles) -> Upload:
    """Ends the upload and deletes its raw files. Calling it again retries a deletion that was not confirmed."""
    with member.transaction() as connection:
        state = lock_upload(connection, member.organization_id, upload_id)
        if state in ("confirmed", "processing", "processed", "failed", "expired", "reset"):
            raise AppError("This upload can no longer be cancelled.", 409)
        if state != "cancelled":
            connection.execute(
                "update app.upload_batches set state = 'cancelled' where organization_id = %s and id = %s",
                [member.organization_id, upload_id],
            )
            record(
                connection,
                member.organization_id,
                member.user_id,
                "upload.cancelled",
                entity=("upload_batch", upload_id),
            )
    delete_raw_files(member, upload_id, store)
    return get_upload(upload_id, member)


@router.post("/{upload_id}/inspect")
def inspect_upload(upload_id: UUID, member: CurrentMember, store: RawFiles, request: Request) -> Inspection:
    """Step 2: opens every file. An unusable one is set aside and its raw file deleted. If none is left, that ends the
    upload.

    Calling it again is safe, and gives the same answer while the upload is still at this step.
    """
    steps: tuple[State, ...] = ("uploaded", "inspected")
    files = files_to_open(member, upload_id, steps)
    findings = open_files(files, store, request)
    problems = {file_id: found.problem for file_id, found in findings.items() if found.problem}
    if len(problems) == len(files):
        refuse_upload(member, upload_id, files, steps, next(iter(problems.values())), store)
    else:
        with member.transaction() as connection:
            if lock_step(connection, member.organization_id, upload_id, files, steps) == "uploaded":
                move_on(connection, member, upload_id, "inspected")
            set_aside(connection, member, upload_id, problems)
        if problems:
            delete_raw_files(member, upload_id, store, only=list(problems))
    return Inspection(
        upload=get_upload(upload_id, member),
        files=[
            InspectedFile(
                file_id=file_id,
                problem=FileProblem(code=found.problem, detail=PROBLEMS[found.problem]) if found.problem else None,
                encoding=found.encoding,
                delimiter=found.delimiter,
                sheets=found.sheets,
            )
            for file_id, found in findings.items()
        ],
    )


# Id, type, SHA-256 and storage key
WaitingFile = tuple[UUID, str, str, str]


def _require_step(state: str, steps: tuple[State, ...]) -> None:
    """`steps` are the state that a step starts from and the one it leads to, so that a step can be repeated."""
    if state in FINAL_STATES:
        raise AppError("This upload has ended. Start a new one.", 409)
    if state not in steps:
        order = get_args(State)
        if order.index(state) < order.index(steps[0]):
            raise AppError("This upload is not ready for this step yet.", 409)
        raise AppError("This upload is already past this step.", 409)


def waiting_files(connection: Connection, organization_id: UUID, upload_id: UUID) -> list[WaitingFile]:
    return connection.execute(
        """select id, file_type, sha256, storage_key from app.upload_files
           where organization_id = %s and upload_batch_id = %s and raw_deleted_at is null and raw_expires_at > now()
             and refused_code is null
           order by created_at, id""",
        [organization_id, upload_id],
    ).fetchall()


def files_to_open(member: Member, upload_id: UUID, steps: tuple[State, ...]) -> list[WaitingFile]:
    with member.transaction() as connection:
        row = connection.execute(
            "select state from app.upload_batches where organization_id = %s and id = %s",
            [member.organization_id, upload_id],
        ).fetchone()
        if row is None:
            raise not_found()
        _require_step(row[0], steps)
        files = waiting_files(connection, member.organization_id, upload_id)
    if not files:
        raise AppError("This upload has no files to check. Add one first.", 409)
    return files


Visit = Callable[[UUID, str, Findings, BinaryIO, float, bool], None]
"""Gets the id, type, findings, content and remaining seconds of a file without a problem, and whether the limits may be
left out. The content is gone afterwards."""


def open_files(
    files: list[WaitingFile], store: RawFileStore, request: Request, visit: Visit | None = None
) -> dict[UUID, Findings]:
    places: threading.Semaphore = request.app.state.inspection_places
    if not places.acquire(timeout=INSPECTION_WAIT_SECONDS):
        raise AppError("Other files are being checked. Please try again in a moment.", 503, {"Retry-After": "10"})
    try:
        return _open_all(files, store, visit, allow_no_limits=request.app.state.settings.is_development)
    finally:
        places.release()


def lock_step(
    connection: Connection, organization_id: UUID, upload_id: UUID, files: list[WaitingFile], steps: tuple[State, ...]
) -> str:
    """Call this before saving what `files` showed. They were opened without a lock, so things may have changed."""
    state = lock_upload(connection, organization_id, upload_id)
    _require_step(state, steps)
    if waiting_files(connection, organization_id, upload_id) != files:
        raise AppError("The files changed while they were being checked. Try again.", 409)
    return state


def move_on(connection: Connection, member: Member, upload_id: UUID, state: State) -> None:
    connection.execute(
        "update app.upload_batches set state = %s where organization_id = %s and id = %s",
        [state, member.organization_id, upload_id],
    )
    record(connection, member.organization_id, member.user_id, f"upload.{state}", entity=("upload_batch", upload_id))


def set_aside(connection: Connection, member: Member, upload_id: UUID, problems: Mapping[UUID, str]) -> None:
    """Goes on without these files. Delete their raw files after the transaction."""
    for file_id, problem in problems.items():
        connection.execute(
            "update app.upload_files set refused_code = %s where organization_id = %s and id = %s",
            [problem, member.organization_id, file_id],
        )
        details = {"problem": problem, "upload_file": str(file_id)}
        entity = ("upload_batch", upload_id)
        record(
            connection, member.organization_id, member.user_id, "upload.file_refused", entity=entity, details=details
        )


def refuse_upload(
    member: Member,
    upload_id: UUID,
    files: list[WaitingFile],
    steps: tuple[State, ...],
    problem: str,
    store: RawFileStore,
) -> None:
    with member.transaction() as connection:
        lock_step(connection, member.organization_id, upload_id, files, steps)
        connection.execute(
            """update app.upload_batches set state = 'failed', failure_code = %s
               where organization_id = %s and id = %s""",
            [problem, member.organization_id, upload_id],
        )
        record(
            connection,
            member.organization_id,
            member.user_id,
            "upload.refused",
            entity=("upload_batch", upload_id),
            details={"problem": problem},
        )
    delete_raw_files(member, upload_id, store)


def _open_all(
    files: list[WaitingFile], store: RawFileStore, visit: Visit | None, *, allow_no_limits: bool
) -> dict[UUID, Findings]:
    """All files together get the time of one, because the browser is waiting."""
    deadline = time.monotonic() + MAX_SECONDS
    findings = {}
    for file_id, file_type, sha256, storage_key in files:
        with tempfile.TemporaryFile() as copy:
            try:
                store.get(storage_key, copy)
                copy.seek(0)
                if hashlib.file_digest(copy, "sha256").hexdigest() != sha256:
                    raise RawFileMissing
                left = max(deadline - time.monotonic(), 0.1)
                found = findings[file_id] = inspect_file(file_type, copy, left, allow_no_limits=allow_no_limits)
                if visit and not found.problem:
                    visit(file_id, file_type, found, copy, max(deadline - time.monotonic(), 0.1), allow_no_limits)
            except RawFileMissing:
                raise AppError("A file did not arrive completely. Send it again.", 409) from None
            except (RawFilesUnavailable, InspectionUnavailable):
                raise AppError("The files cannot be checked right now. Please try again in a moment.", 503) from None
    return findings


def delete_raw_files(
    member: Member, upload_id: UUID, store: RawFileStore, *, only: Collection[UUID] | None = None
) -> None:
    """For an upload that has ended, or `only` the files that were set aside. If the store cannot confirm it, cleanup.py
    tries again."""
    with member.transaction() as connection:
        files = connection.execute(
            """select id, storage_key from app.upload_files
               where organization_id = %s and upload_batch_id = %s and raw_deleted_at is null
                 and (%s::uuid[] is null or id = any(%s))""",
            [member.organization_id, upload_id, *[None if only is None else list(only)] * 2],
        ).fetchall()
    for file_id, storage_key in files:
        try:
            store.delete(storage_key)
        except RawFilesUnavailable:
            logger.error("The raw file of upload file %s may still exist", file_id)
            continue
        with member.transaction() as connection:
            _mark_deleted(connection, member.organization_id, file_id)


def _mark_deleted(connection: Connection, organization_id: UUID, file_id: UUID) -> None:
    connection.execute(
        """update app.upload_files set raw_deleted_at = now()
           where organization_id = %s and id = %s and raw_deleted_at is null""",
        [organization_id, file_id],
    )


def _too_large() -> AppError:
    return AppError(f"The file is larger than {MAX_FILE_BYTES // 1024**2} MB.", 413)


def _check_before_receiving(member: Member, upload_id: UUID) -> None:
    """Saves the person from sending 20 MB for nothing. _save checks again."""
    with member.transaction() as connection:
        row = connection.execute(
            "select state from app.upload_batches where organization_id = %s and id = %s",
            [member.organization_id, upload_id],
        ).fetchone()
    if row is None:
        raise not_found()
    _require_open(row[0])


async def _body(request: Request) -> AsyncIterator[bytes]:
    """The rest of the body. Unlike request.stream(), it can stop halfway and be continued by a second call."""
    while not getattr(request.state, "all_read", False):
        message = await request.receive()
        if message["type"] == "http.disconnect":
            request.state.all_read = True
            raise ClientDisconnect
        request.state.all_read = not message.get("more_body", False)
        yield message.get("body", b"")


async def _receive(request: Request, target: BinaryIO) -> tuple[int, str]:
    """Counts what really arrives, whatever Content-Length says."""
    digest = hashlib.sha256()
    size = 0
    clock = asyncio.get_running_loop().time
    deadline = clock() + TOTAL_SECONDS
    try:
        async with asyncio.timeout(IDLE_SECONDS) as timer:
            async for chunk in _body(request):
                size += len(chunk)
                if size > MAX_FILE_BYTES:
                    raise _too_large()
                digest.update(chunk)
                target.write(chunk)
                if chunk:
                    timer.reschedule(min(clock() + IDLE_SECONDS, deadline))
    except TimeoutError:
        raise AppError("The file arrived too slowly. Check your connection and try again.", 408) from None
    except ClientDisconnect:
        raise AppError("The file was cut off. Send it again.", 400) from None
    if size == 0:
        raise AppError("The file is empty.", 422)
    return size, digest.hexdigest()


async def _discard_rest(request: Request) -> None:
    """Reads a little further after a refusal. A server that answers and closes while the browser still sends breaks
    the connection, and the person would see "no answer" instead of the reason."""
    left = DISCARD_BYTES
    try:
        async with asyncio.timeout(DISCARD_SECONDS):
            async for chunk in _body(request):
                left -= len(chunk)
                if left <= 0:
                    return
    except (TimeoutError, ClientDisconnect):
        pass


_ZIP = b"PK\x03\x04"
_OLD_OFFICE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # .xls, and .xlsx with a password
_OTHER_FILES = (b"PK", b"%PDF", b"\x1f\x8b", b"Rar!", b"7z\xbc\xaf", b"\x89PNG", b"\xff\xd8\xff", b"MZ", b"\x7fELF")


def _type_by_content(file_type: FileType, file: BinaryIO) -> FileType:
    """A first look, so that an obviously wrong file is never stored. Inspect opens the file and is the real check.
    A table with the wrong ending in its name is taken for what it is."""
    file.seek(0)
    start = file.read(64 * 1024)
    if start.startswith(_OLD_OFFICE):
        raise AppError("This is an older Excel file or has a password. Save it as .xlsx without a password.", 422)
    if start.startswith(_ZIP):
        return "xlsx"
    if start.startswith(_OTHER_FILES) or (b"\0" in start and not encoding_of(start[:1024]).startswith("utf-16")):
        raise AppError(f"This is not {'an Excel (.xlsx)' if file_type == 'xlsx' else 'a CSV'} file.", 422)
    return "csv"


def _save(
    member: Member,
    upload_id: UUID,
    file_type: FileType,
    size: int,
    sha256: str,
    received: BinaryIO,
    store: RawFileStore,
    max_age_hours: int,
) -> tuple[UploadFile, bool]:
    row, storage_key, is_new = _register(member, upload_id, file_type, size, sha256, max_age_hours)

    # Cancel waits for this lock. So a file is never stored after its upload has ended.
    with member.transaction() as connection:
        _require_open(lock_upload(connection, member.organization_id, upload_id))
        still_there = connection.execute(
            """select from app.upload_files
               where organization_id = %s and id = %s and raw_deleted_at is null and raw_expires_at > now()""",
            [member.organization_id, row["id"]],
        ).fetchone()
        if still_there is None:
            raise AppError("This file could not be saved. Send it again.", 409)
        stored = _store_or_undo(connection, member.organization_id, row["id"], storage_key, received, size, store)
    if not stored:  # raised here, so that the transaction above keeps the mark
        raise AppError("The file could not be saved right now. Please try again in a moment.", 503)
    return UploadFile(**row), is_new


def _register(
    member: Member, upload_id: UUID, file_type: FileType, size: int, sha256: str, max_age_hours: int
) -> tuple[dict[str, Any], str, bool]:
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        _lock_limits(connection, member.organization_id)
        _require_open(lock_upload(connection, member.organization_id, upload_id))
        waiting = cursor.execute(
            f"""select upload_batch_id, storage_key, raw_expires_at <= now() as is_overdue, {_FILE_COLUMNS}
                from app.upload_files where organization_id = %s and raw_deleted_at is null""",
            [member.organization_id],
        ).fetchall()
        here = [file for file in waiting if file["upload_batch_id"] == upload_id]
        for file in here:
            if file["sha256"] == sha256 and not file["is_overdue"]:
                return _file_fields(file), file["storage_key"], False
        if len(here) >= MAX_FILES:
            raise AppError(f"An upload can hold at most {MAX_FILES} files.", 409)
        if sum(file["size_bytes"] for file in waiting) + size > MAX_WAITING_BYTES:
            raise AppError("Too many files are waiting. Finish or cancel an upload first.", 409)

        storage_key = f"{member.organization_id}/{uuid4().hex}"
        row = cursor.execute(
            f"""insert into app.upload_files
                  (organization_id, upload_batch_id, sha256, size_bytes, file_type, storage_key, raw_expires_at)
                values (%s, %s, %s, %s, %s, %s, now() + make_interval(hours => %s)) returning {_FILE_COLUMNS}""",
            [member.organization_id, upload_id, sha256, size, file_type, storage_key, max_age_hours],
        ).fetchone()
    if row is None:
        raise RuntimeError("An uploaded file could not be recorded")
    return row, storage_key, True


def _file_fields(row: dict[str, Any]) -> dict[str, Any]:
    return {name: row[name] for name in UploadFile.model_fields}


def _store_or_undo(
    connection: Connection,
    organization_id: UUID,
    file_id: UUID,
    storage_key: str,
    received: BinaryIO,
    size: int,
    store: RawFileStore,
) -> bool:
    try:
        store.put(storage_key, received, size)
        return True
    except RawFilesUnavailable:
        pass
    try:
        store.delete(storage_key)
    except RawFilesUnavailable:
        logger.error("The raw file of upload file %s may exist", file_id)  # sending it again repairs it
    else:
        _mark_deleted(connection, organization_id, file_id)
    return False
