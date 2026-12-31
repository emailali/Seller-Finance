"""File uploads through the real API and a real database. The store is a folder, or acts out an outage."""

import asyncio
import hashlib
import io
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from app import uploads
from app.raw_files import MAX_FILE_BYTES, LocalRawFiles, RawFilesUnavailable

PATH = "/v1/uploads"
CSV = b"order_ref,amount\nA-1,10.00\n"
XLSX = b"PK\x03\x04" + b"\0" * 40
BINARY = {"Content-Type": "application/octet-stream"}


def start(person) -> str:
    response = person.post(PATH)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def send(person, upload: str, content=CSV, file_type: str = "csv", **headers):
    return person.post(
        f"{PATH}/{upload}/files", params={"file_type": file_type}, content=content, headers=BINARY | headers
    )


def cancel(person, upload: str):
    return person.post(f"{PATH}/{upload}/cancel")


def get(person, upload: str) -> dict:
    response = person.get(f"{PATH}/{upload}")
    assert response.status_code == 200, response.text
    return response.json()


def refused(response, status: int, text: str = "") -> None:
    assert response.status_code == status, response.text
    assert list(response.json()) == ["detail"]
    assert text in response.json()["detail"]


def stored(raw_folder) -> list[bytes]:
    return sorted(path.read_bytes() for path in raw_folder.rglob("*") if path.is_file())


class Store(LocalRawFiles):
    """Can fail, or stop halfway through saving until it is told to go on."""

    def __init__(self, folder) -> None:
        super().__init__(folder)
        self.put_fails = self.delete_fails = False
        self.reached, self.go_on = threading.Event(), threading.Event()
        self.go_on.set()

    def put(self, key, file, size):
        super().put(key, file, size)  # a failure can come after the bytes were written
        self.reached.set()
        assert self.go_on.wait(10)
        if self.put_fails:
            raise RawFilesUnavailable

    def delete(self, key):
        if self.delete_fails:
            raise RawFilesUnavailable
        super().delete(key)


@pytest.fixture
def store(api, raw_folder) -> Store:
    api.state.raw_files = Store(raw_folder)
    return api.state.raw_files


# What works


def test_a_file_is_stored_and_described(owner_browser, raw_folder, owner):
    upload = start(owner_browser)
    response = send(owner_browser, upload)
    assert response.status_code == 201, response.text
    file = response.json()
    assert (file["file_type"], file["size_bytes"]) == ("csv", len(CSV))
    assert file["sha256"] == hashlib.sha256(CSV).hexdigest()
    assert file["raw_deleted_at"] is None
    assert get(owner_browser, upload) == {
        "id": upload,
        "state": "uploaded",
        "failure_code": None,
        "report_type": None,
        "currency": None,
        "currency_found": None,
        "currency_note": None,
        "currency_note_is_unread": False,
        "marketplace_account_id": None,
        "created_at": get(owner_browser, upload)["created_at"],
        "files": [file],
    }
    assert stored(raw_folder) == [CSV]
    hours = owner.execute(
        "select extract(epoch from raw_expires_at - created_at) / 3600 from app.upload_files where id = %s",
        [file["id"]],
    ).fetchone()[0]
    assert hours == 24


def test_the_stored_file_is_private_and_has_a_random_name(owner_browser, raw_folder):
    upload = start(owner_browser)
    file = send(owner_browser, upload).json()
    [path] = [path for path in raw_folder.rglob("*") if path.is_file()]
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    assert file["id"] not in str(path)
    assert file["sha256"] not in str(path)


def test_an_excel_file_and_a_utf_16_csv(owner_browser):
    upload = start(owner_browser)
    assert send(owner_browser, upload, XLSX, "xlsx").status_code == 201
    assert send(owner_browser, upload, "a,b\n1,2".encode("utf-16")).status_code == 201
    assert [file["file_type"] for file in get(owner_browser, upload)["files"]] == ["xlsx", "csv"]


def test_the_same_file_again_is_one_file_and_repairs_a_missing_one(owner_browser, raw_folder):
    upload = start(owner_browser)
    first = send(owner_browser, upload).json()
    [path] = [path for path in raw_folder.rglob("*") if path.is_file()]
    path.unlink()
    again = send(owner_browser, upload)
    assert (again.status_code, again.json()) == (200, first)
    assert stored(raw_folder) == [CSV]
    assert len(get(owner_browser, upload)["files"]) == 1


def test_the_list_shows_open_uploads_first_and_the_limits(owner_browser):
    old, new = start(owner_browser), start(owner_browser)
    cancel(owner_browser, new)
    body = owner_browser.get(PATH).json()
    assert [upload["id"] for upload in body["uploads"]] == [old, new]
    assert body["limits"] == {"max_file_bytes": 20 * 1024 * 1024, "max_files": 20, "file_types": ["csv", "xlsx"]}


# Size


def test_exactly_20_mb_is_accepted_and_one_byte_more_is_not(owner_browser, raw_folder):
    upload = start(owner_browser)
    biggest = b"a" * MAX_FILE_BYTES
    assert send(owner_browser, upload, biggest).status_code == 201
    refused(send(owner_browser, upload, biggest + b"b"), 413, "larger than 20 MB")
    assert [len(content) for content in stored(raw_folder)] == [MAX_FILE_BYTES]


def test_the_size_is_counted_while_the_file_arrives(owner_browser, raw_folder):
    """No Content-Length, and far more behind it than the limit."""
    upload = start(owner_browser)
    sent = 0

    def endless():
        nonlocal sent
        for _ in range(200):
            sent += 1
            yield b"a" * 1024 * 1024

    refused(send(owner_browser, upload, endless()), 413, "larger than 20 MB")
    assert stored(raw_folder) == []


def test_a_refusal_reads_a_little_further_and_not_for_ever(api, owner_browser, raw_folder):
    """Otherwise the connection breaks before the browser has read the reason."""
    upload = start(owner_browser)
    megabyte = b"a" * 1024 * 1024
    assert asgi_send(api, owner_browser, upload, [megabyte] * 25) == (413, 25)
    assert asgi_send(api, owner_browser, upload, [megabyte] * 25, {"content-length": str(25 * 1024**2)}) == (413, 25)
    assert asgi_send(api, owner_browser, upload, [megabyte] * 90) == (413, 51)
    cancel(owner_browser, upload)
    assert asgi_send(api, owner_browser, upload, [megabyte] * 25) == (409, 25)
    assert stored(raw_folder) == []


def test_the_answer_does_not_wait_when_the_file_has_ended(api, owner_browser):
    """The piece that goes over the limit is also the last one. asgi_send gives up after 10 seconds."""
    upload = start(owner_browser)
    too_large = b"a" * (MAX_FILE_BYTES + 1)
    assert asgi_send(api, owner_browser, upload, [too_large], then="last chunk")[0] == 413


def test_a_refused_sender_that_goes_silent_is_let_go(api, owner_browser, monkeypatch):
    monkeypatch.setattr(uploads, "DISCARD_SECONDS", 0.2)
    unknown = str(uuid.uuid4())
    assert asgi_send(api, owner_browser, unknown, [b"a"], then="silence")[0] == 404
    assert asgi_send(api, owner_browser, unknown, [b"a"], then="disconnect")[0] == 404


def test_a_wrong_content_length_does_not_help(api, owner_browser):
    upload = start(owner_browser)
    status, _ = asgi_send(api, owner_browser, upload, [b"a" * 1024 * 1024] * 22, {"content-length": "10"})
    assert status == 413


def test_an_empty_file(owner_browser):
    refused(send(owner_browser, start(owner_browser), b""), 422, "empty")


# Content


@pytest.mark.parametrize(
    ("content", "file_type", "text"),
    [
        (b"PK\x05\x06" + b"\0" * 18, "xlsx", "not an Excel"),
        (b"%PDF-1.7 ...", "csv", "not a CSV"),
        (b"\x1f\x8b\x08\x00", "csv", "not a CSV"),
        (b"MZ\x90", "csv", "not a CSV"),
        (b"a,b\n1,\0", "csv", "not a CSV"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest", "xlsx", "without a password"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest", "csv", "without a password"),
    ],
)
def test_content_that_does_not_match_the_type(owner_browser, raw_folder, content, file_type, text):
    upload = start(owner_browser)
    refused(send(owner_browser, upload, content, file_type), 422, text)
    assert stored(raw_folder) == []
    assert get(owner_browser, upload)["files"] == []


@pytest.mark.parametrize(("content", "said", "real"), [(CSV, "xlsx", "csv"), (XLSX, "csv", "xlsx")])
def test_a_table_with_the_wrong_ending_is_taken_for_what_it_is(owner_browser, content, said, real):
    response = send(owner_browser, start(owner_browser), content, said)
    assert (response.status_code, response.json()["file_type"]) == (201, real)


@pytest.mark.parametrize("file_type", ["xls", "zip", "CSV", "", "../csv"])
def test_other_types_are_refused(owner_browser, file_type):
    refused(send(owner_browser, start(owner_browser), file_type=file_type), 422, "File type must be one of")


def test_a_compressed_request_is_refused(owner_browser):
    refused(send(owner_browser, start(owner_browser), **{"Content-Encoding": "gzip"}), 415, "without compressing")


# How much and how fast


def test_twenty_files_in_one_upload(owner_browser):
    upload = start(owner_browser)
    for number in range(uploads.MAX_FILES):
        assert send(owner_browser, upload, CSV + str(number).encode()).status_code == 201
    refused(send(owner_browser, upload, CSV + b"one more"), 409, "at most 20 files")
    assert send(owner_browser, upload, CSV + b"3").status_code == 200, "a retry is not a new file"


def test_twenty_open_uploads(owner_browser):
    opened = [start(owner_browser) for _ in range(uploads.MAX_OPEN_UPLOADS)]
    refused(owner_browser.post(PATH), 409, "20 open uploads")
    cancel(owner_browser, opened[0])
    start(owner_browser)


def test_the_last_place_goes_to_one_of_several_requests(owner_browser):
    for _ in range(uploads.MAX_OPEN_UPLOADS - 1):
        start(owner_browser)
    with ThreadPoolExecutor(4) as pool:
        statuses = sorted(answer.status_code for answer in pool.map(owner_browser.post, [PATH] * 4))
    assert statuses == [201, 409, 409, 409]


def test_all_waiting_files_of_an_organization_count_together(owner_browser, monkeypatch):
    monkeypatch.setattr(uploads, "MAX_WAITING_BYTES", len(CSV) * 2)
    first, second = start(owner_browser), start(owner_browser)
    assert send(owner_browser, first).status_code == 201
    assert send(owner_browser, second).status_code == 201
    refused(send(owner_browser, second, b"x"), 409, "Too many files are waiting")
    cancel(owner_browser, first)
    assert send(owner_browser, second, b"x").status_code == 201


def test_only_two_files_at_once_for_one_organization(owner_browser, store):
    first, second, third = (start(owner_browser) for _ in range(3))
    store.go_on.clear()
    with ThreadPoolExecutor(2) as pool:
        one = pool.submit(send, owner_browser, first)
        assert store.reached.wait(5)
        store.reached.clear()
        two = pool.submit(send, owner_browser, second)
        assert store.reached.wait(5)
        refused(send(owner_browser, third), 429, "still uploading")
        store.go_on.set()
        assert (one.result().status_code, two.result().status_code) == (201, 201)
    assert send(owner_browser, third).status_code == 201, "the places are free again"


def test_places_are_shared_by_all_organizations():
    slots = uploads.UploadSlots()
    with slots.take(uuid.uuid4()), slots.take(uuid.uuid4()), slots.take(uuid.uuid4()), slots.take(uuid.uuid4()):
        with pytest.raises(uploads.AppError) as error, slots.take(uuid.uuid4()):
            pass
        assert error.value.status_code == 503
    with slots.take(uuid.uuid4()):
        pass


def asgi_send(api, person, upload: str, chunks, headers=None, *, then="end", pause: float = 0):
    """Sends chunk by chunk without an HTTP client between. Returns the status and how many chunks were read."""
    taken = 0
    sent = []
    cookie = "; ".join(f"{name}={value}" for name, value in person.cookies.items())
    fields = {
        "origin": person.headers["Origin"],
        "x-csrf-token": person.headers["X-CSRF-Token"],
        "content-type": "application/octet-stream",
        "cookie": cookie,
    } | (headers or {})

    async def receive():
        nonlocal taken
        if taken < len(chunks):
            taken += 1
            await asyncio.sleep(pause)
            more = then != "last chunk" or taken < len(chunks)
            return {"type": "http.request", "body": chunks[taken - 1], "more_body": more}
        if then in ("silence", "last chunk"):  # a real server waits here until the browser leaves
            await asyncio.sleep(60)
        return {"type": "http.disconnect"} if then == "disconnect" else {"type": "http.request", "body": b""}

    async def reply(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "https",
        "path": f"{PATH}/{upload}/files",
        "raw_path": f"{PATH}/{upload}/files".encode(),
        "root_path": "",
        "query_string": b"file_type=csv",
        "headers": [(name.encode(), value.encode()) for name, value in fields.items()],
        "client": ("127.0.0.1", 1),
        "server": ("testserver", 443),
    }
    asyncio.run(asyncio.wait_for(api(scope, receive, reply), 10))
    return sent[0]["status"], taken


def test_a_silent_sender_is_cut_off(api, owner_browser, raw_folder, monkeypatch):
    monkeypatch.setattr(uploads, "IDLE_SECONDS", 0.3)
    upload = start(owner_browser)
    assert asgi_send(api, owner_browser, upload, [b"a,b"], then="silence")[0] == 408
    assert stored(raw_folder) == []


def test_a_sender_that_drips_is_cut_off_too(api, owner_browser, monkeypatch):
    monkeypatch.setattr(uploads, "TOTAL_SECONDS", 0.5)
    upload = start(owner_browser)
    status, taken = asgi_send(api, owner_browser, upload, [b"a"] * 200, pause=0.05)
    assert status == 408
    assert taken < 30


def test_a_cut_off_file_is_not_stored(api, owner_browser, raw_folder, caplog):
    upload = start(owner_browser)
    assert asgi_send(api, owner_browser, upload, [b"a,b"], then="disconnect")[0] == 400
    assert stored(raw_folder) == []
    assert get(owner_browser, upload)["files"] == []
    assert "Unexpected" not in caplog.text
    assert send(owner_browser, upload).status_code == 201, "its place is free again"


# Cancel


def test_cancel_deletes_the_files_and_is_final(owner_browser, raw_folder, owner):
    upload = start(owner_browser)
    send(owner_browser, upload)
    send(owner_browser, upload, XLSX, "xlsx")
    response = cancel(owner_browser, upload)
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "cancelled"
    assert all(file["raw_deleted_at"] for file in response.json()["files"])
    assert stored(raw_folder) == []
    refused(send(owner_browser, upload), 409, "no longer takes files")
    assert cancel(owner_browser, upload).json() == response.json()
    events = owner.execute("select event_type from app.audit_events where entity_id = %s", [upload]).fetchall()
    assert events == [("upload.cancelled",)]


def test_a_deletion_that_is_not_confirmed_is_not_claimed(owner_browser, store, raw_folder):
    upload = start(owner_browser)
    send(owner_browser, upload)
    store.delete_fails = True
    body = cancel(owner_browser, upload).json()
    assert (body["state"], body["files"][0]["raw_deleted_at"]) == ("cancelled", None)
    assert stored(raw_folder) == [CSV]
    store.delete_fails = False
    assert cancel(owner_browser, upload).json()["files"][0]["raw_deleted_at"]
    assert stored(raw_folder) == []


def test_cancel_waits_for_a_file_that_is_being_stored(owner_browser, store, raw_folder):
    upload = start(owner_browser)
    store.go_on.clear()
    with ThreadPoolExecutor(2) as pool:
        sending = pool.submit(send, owner_browser, upload)
        assert store.reached.wait(5)
        cancelling = pool.submit(cancel, owner_browser, upload)
        with pytest.raises(TimeoutError):
            cancelling.result(0.4)
        store.go_on.set()
        assert sending.result().status_code == 201
        assert cancelling.result().json()["files"][0]["raw_deleted_at"]
    assert stored(raw_folder) == []


def test_a_file_is_not_stored_when_cancel_was_first(owner_browser, store, raw_folder, monkeypatch):
    """Cancel comes between the two steps of saving, when the file has a row and is not stored yet."""
    upload = start(owner_browser)
    register = uploads._register

    def register_then_cancel(*arguments):
        result = register(*arguments)
        assert cancel(owner_browser, upload).status_code == 200
        return result

    monkeypatch.setattr(uploads, "_register", register_then_cancel)
    refused(send(owner_browser, upload), 409, "no longer takes files")
    assert not store.reached.is_set()
    assert stored(raw_folder) == []


@pytest.mark.parametrize("state", ["failed"])
def test_an_ended_upload_cannot_be_cancelled(owner_browser, owner, state):
    upload = start(owner_browser)
    owner.execute("update app.upload_batches set state = %s where id = %s", [state, upload])
    refused(cancel(owner_browser, upload), 409, "can no longer be cancelled")
    refused(send(owner_browser, upload), 409, "no longer takes files")


# An outage of the store


def test_a_failed_save_leaves_nothing_behind(owner_browser, store, raw_folder):
    upload = start(owner_browser)
    store.put_fails = True
    refused(send(owner_browser, upload), 503, "could not be saved right now")
    assert stored(raw_folder) == []
    [file] = get(owner_browser, upload)["files"]
    assert file["raw_deleted_at"]
    store.put_fails = False
    assert send(owner_browser, upload).status_code == 201
    assert stored(raw_folder) == [CSV]


def test_a_file_that_may_exist_is_not_forgotten(owner_browser, store, raw_folder):
    upload = start(owner_browser)
    store.put_fails = store.delete_fails = True
    refused(send(owner_browser, upload), 503)
    [file] = get(owner_browser, upload)["files"]
    assert file["raw_deleted_at"] is None
    store.put_fails = store.delete_fails = False
    again = send(owner_browser, upload)
    assert (again.status_code, again.json()["id"]) == (200, file["id"])


def test_an_overdue_file_is_not_stored_again(owner_browser, owner):
    """Sending it again must not give a raw file more time."""
    upload = start(owner_browser)
    first = send(owner_browser, upload).json()
    owner.execute(
        """update app.upload_files
           set created_at = now() - interval '25 hours', raw_expires_at = now() - interval '1 hour'
           where id = %s""",
        [first["id"]],
    )
    again = send(owner_browser, upload)
    assert again.status_code == 201
    assert again.json()["id"] != first["id"]


# Who


def test_another_organization_cannot_tell_that_it_exists(owner_browser, browser, new_organization, raw_folder):
    upload = start(owner_browser)
    send(owner_browser, upload)
    stranger = browser()
    new_organization("Other shop", "stranger@example.com")
    stranger.sign_in("stranger@example.com")
    unknown = str(uuid.uuid4())
    for call in (
        lambda id_: stranger.get(f"{PATH}/{id_}"),
        lambda id_: send(stranger, id_, b"mine"),
        lambda id_: cancel(stranger, id_),
    ):
        refused(call(upload), 404)
        assert call(upload).json() == call(unknown).json()
    assert stranger.get(PATH).json()["uploads"] == []
    assert get(owner_browser, upload)["state"] == "uploaded"
    assert stored(raw_folder) == [CSV]


def test_roles(owner_browser, join):
    upload = start(owner_browser)
    accountant, viewer = join("accountant"), join("viewer")
    assert send(accountant, upload).status_code == 201
    assert len(get(viewer, upload)["files"]) == 1
    refused(viewer.post(PATH), 403, "view this but not change")
    refused(send(viewer, upload), 403, "view this but not change")
    refused(cancel(viewer, upload), 403, "view this but not change")


def test_the_file_address_still_needs_the_session_the_token_and_the_origin(owner_browser, browser):
    upload = start(owner_browser)
    refused(send(browser(), upload), 401)
    refused(send(owner_browser, upload, **{"X-CSRF-Token": "wrong"}), 403, "out of date")
    refused(send(owner_browser, upload, Origin="https://evil.example"), 403, "did not come from the app")
    for content_type in ("text/csv", "text/plain", "multipart/form-data; boundary=x", "application/json"):
        refused(send(owner_browser, upload, **{"Content-Type": content_type}), 415, "octet-stream")
    assert get(owner_browser, upload)["files"] == []


def test_no_other_address_takes_a_file(owner_browser):
    upload = start(owner_browser)
    for path in (PATH, f"{PATH}/{upload}/cancel", "/v1/expenses", f"{PATH}/{upload}/files/more"):
        refused(owner_browser.post(path, content=CSV, headers=BINARY), 415, "JSON")


def test_the_log_and_the_answers_hold_nothing_from_the_file(owner_browser, store, caplog):
    upload = start(owner_browser)
    store.put_fails = store.delete_fails = True
    caplog.set_level(0)
    secret = b"buyer,phone\nFatima Example,0501234567\n"
    answer = send(owner_browser, upload, secret)
    assert "Fatima" not in caplog.text + answer.text
    assert "0501234567" not in caplog.text + answer.text


def test_the_database_has_the_same_size_limit(owner_browser, owner):
    upload = start(owner_browser)
    file = send(owner_browser, upload).json()
    with pytest.raises(psycopg.errors.CheckViolation):
        owner.execute("update app.upload_files set size_bytes = %s where id = %s", [MAX_FILE_BYTES + 1, file["id"]])


# Inspect


def inspect(person, upload: str):
    return person.post(f"{PATH}/{upload}/inspect")


def excel_with(name: str) -> bytes:
    """Enough to be recognised as an Excel file with one unwanted part."""
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        archive.writestr(name, "x")
    return packed.getvalue()


def test_inspect_describes_every_file_and_moves_on(owner_browser, raw_folder):
    upload = start(owner_browser)
    first = send(owner_browser, upload).json()
    second = send(owner_browser, upload, "a;b;c\n1;2;3\n".encode("utf-16")).json()
    response = inspect(owner_browser, upload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["upload"] == get(owner_browser, upload)
    assert (body["upload"]["state"], body["upload"]["failure_code"]) == ("inspected", None)
    assert body["files"][0] == {
        "file_id": first["id"],
        "problem": None,
        "encoding": "utf-8",
        "delimiter": ",",
        "sheets": [
            {
                "name": None,
                "is_hidden": False,
                "rows": 2,
                "columns": 2,
                "header_row": 1,
                "headers": ["order_ref", "amount"],
                "looks_like": ["text", "amount"],
                "formula_cells": 0,
            }
        ],
    }
    assert (body["files"][1]["file_id"], body["files"][1]["encoding"]) == (second["id"], "utf-16")
    assert len(stored(raw_folder)) == 2, "the next step still needs them"
    assert inspect(owner_browser, upload).json() == body, "a retry after a lost answer"
    refused(send(owner_browser, upload, b"x,y"), 409, "no longer takes files")


def test_a_bad_file_is_set_aside_and_deleted(owner_browser, raw_folder, owner):
    upload = start(owner_browser)
    good = send(owner_browser, upload).json()
    bad = send(owner_browser, upload, excel_with("xl/vbaProject.bin"), "xlsx").json()
    body = inspect(owner_browser, upload).json()
    assert (body["upload"]["state"], body["upload"]["failure_code"]) == ("inspected", None)
    assert [file["refused_code"] for file in body["upload"]["files"]] == [None, "has_macros"]
    assert [bool(file["raw_deleted_at"]) for file in body["upload"]["files"]] == [False, True]
    assert len(stored(raw_folder)) == 1
    assert [file["problem"] and file["problem"]["code"] for file in body["files"]] == [None, "has_macros"]
    again = inspect(owner_browser, upload).json()
    assert [file["file_id"] for file in again["files"]] == [good["id"]], "the next steps never open the other one"
    events = owner.execute(
        "select event_type, details from app.audit_events where entity_id = %s order by id", [upload]
    ).fetchall()
    assert ("upload.file_refused", {"problem": "has_macros", "upload_file": bad["id"]}) in events


def test_a_bad_file_alone_ends_the_upload(owner_browser, raw_folder, owner):
    upload = start(owner_browser)
    bad = send(owner_browser, upload, excel_with("xl/vbaProject.bin"), "xlsx").json()
    body = inspect(owner_browser, upload).json()
    assert (body["upload"]["state"], body["upload"]["failure_code"]) == ("failed", "has_macros")
    assert all(file["raw_deleted_at"] for file in body["upload"]["files"])
    assert stored(raw_folder) == []
    (bad_file,) = body["files"]
    assert (bad_file["file_id"], bad_file["problem"]["code"], bad_file["sheets"]) == (bad["id"], "has_macros", [])
    assert "macros" in bad_file["problem"]["detail"]
    refused(inspect(owner_browser, upload), 409, "has ended")
    events = owner.execute("select event_type, details from app.audit_events where entity_id = %s", [upload]).fetchall()
    assert events == [("upload.refused", {"problem": "has_macros"})]


def test_there_must_be_a_file(owner_browser):
    refused(inspect(owner_browser, start(owner_browser)), 409, "Add one first")


def test_a_file_that_did_not_arrive_can_be_sent_again(owner_browser, raw_folder):
    upload = start(owner_browser)
    send(owner_browser, upload)
    [path] = [path for path in raw_folder.rglob("*") if path.is_file()]
    for damage in (lambda: path.write_bytes(b"something,else"), path.unlink):
        damage()
        refused(inspect(owner_browser, upload), 409, "Send it again")
        assert get(owner_browser, upload)["state"] == "uploaded"
        assert send(owner_browser, upload).status_code == 200
    assert inspect(owner_browser, upload).json()["upload"]["state"] == "inspected"


@pytest.mark.parametrize("fault", [RawFilesUnavailable, uploads.InspectionUnavailable])
def test_a_fault_on_our_side_leaves_the_upload_as_it_is(owner_browser, store, raw_folder, monkeypatch, fault):
    upload = start(owner_browser)
    send(owner_browser, upload)

    def fail(*_, **__):
        raise fault

    if fault is RawFilesUnavailable:
        monkeypatch.setattr(store, "get", fail)
    else:
        monkeypatch.setattr(uploads, "inspect_file", fail)
    refused(inspect(owner_browser, upload), 503, "cannot be checked right now")
    assert get(owner_browser, upload)["state"] == "uploaded"
    assert stored(raw_folder) == [CSV]
    monkeypatch.undo()
    assert inspect(owner_browser, upload).status_code == 200, "its place is free again"


@pytest.mark.parametrize("meanwhile", ["cancel", "add"])
def test_a_change_during_the_check(owner_browser, monkeypatch, meanwhile):
    upload = start(owner_browser)
    send(owner_browser, upload)
    real = uploads.inspect_file

    def change_then_inspect(*arguments, **options):
        done = cancel(owner_browser, upload) if meanwhile == "cancel" else send(owner_browser, upload, b"p,q")
        assert done.status_code in (200, 201)
        return real(*arguments, **options)

    monkeypatch.setattr(uploads, "inspect_file", change_then_inspect)
    if meanwhile == "cancel":
        refused(inspect(owner_browser, upload), 409, "has ended")
        assert get(owner_browser, upload)["state"] == "cancelled"
    else:
        refused(inspect(owner_browser, upload), 409, "changed while")
        monkeypatch.undo()
        assert len(inspect(owner_browser, upload).json()["files"]) == 2


def test_one_check_at_a_time(owner_browser, api, monkeypatch):
    monkeypatch.setattr(uploads, "INSPECTION_WAIT_SECONDS", 0.1)
    upload = start(owner_browser)
    send(owner_browser, upload)
    with api.state.inspection_places:
        refused(inspect(owner_browser, upload), 503, "being checked")
    assert inspect(owner_browser, upload).status_code == 200


def test_all_files_share_the_time_of_one(owner_browser, monkeypatch):
    upload = start(owner_browser)
    for number in range(3):
        send(owner_browser, upload, CSV + str(number).encode())
    monkeypatch.setattr(uploads, "MAX_SECONDS", 1)
    given = []

    def slow(_, __, seconds, **___):
        given.append(seconds)
        time.sleep(0.3)
        return uploads.Findings(problem=None)

    monkeypatch.setattr(uploads, "inspect_file", slow)
    inspect(owner_browser, upload)
    assert given == sorted(given, reverse=True)
    assert given[2] < 0.5


def test_an_overdue_file_is_not_opened(owner_browser, owner):
    upload = start(owner_browser)
    send(owner_browser, upload)
    owner.execute(
        """update app.upload_files
           set created_at = now() - interval '25 hours', raw_expires_at = now() - interval '1 hour'
           where upload_batch_id = %s""",
        [upload],
    )
    refused(inspect(owner_browser, upload), 409, "no files to check")


def test_who_may_inspect(owner_browser, join, browser, new_organization):
    upload = start(owner_browser)
    send(owner_browser, upload)
    refused(inspect(join("viewer"), upload), 403, "view this but not change")
    stranger = browser()
    new_organization("Other shop", "stranger@example.com")
    stranger.sign_in("stranger@example.com")
    assert inspect(stranger, upload).json() == inspect(stranger, str(uuid.uuid4())).json()
    refused(inspect(stranger, upload), 404)
    assert get(owner_browser, upload)["state"] == "uploaded"


def test_the_headers_are_not_stored(owner_browser, owner):
    """Without a header row, the first line of a file is data."""
    upload = start(owner_browser)
    send(owner_browser, upload, b"Fatima Example,0501234567\nOmar Example,0507654321\n")
    assert "Fatima Example" in inspect(owner_browser, upload).text
    for table in ("upload_batches", "upload_files", "audit_events"):
        assert "Fatima" not in str(owner.execute(f"select t::text from app.{table} t").fetchall())
