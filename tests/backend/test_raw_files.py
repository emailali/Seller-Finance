"""The two stores for raw files. Supabase's answers are copied from its own storage server, version 1.112."""

import io
import json
import logging
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from app.raw_files import (
    MAX_FILE_BYTES,
    LocalRawFiles,
    RawFileMissing,
    RawFilesUnavailable,
    SupabaseRawFiles,
    build_raw_file_store,
)
from app.settings import load_settings
from pydantic import SecretStr

KEY = "11111111-2222-4333-8444-555555555555/" + "a" * 32
SAFE = {"id": "raw-uploads", "public": False, "versioning_status": "DISABLED", "file_size_limit": MAX_FILE_BYTES}


def problem(code: str, status: int = 400) -> httpx2.Response:
    return httpx2.Response(status, json={"statusCode": "404", "error": "x", "message": "private text", "code": code})


def ok(body) -> httpx2.Response:
    return httpx2.Response(200, json=body)


class Supabase:
    """Answers from a list, and keeps what it was asked."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.asked: list[tuple[str, bytes, httpx2.Headers]] = []
        self.store = SupabaseRawFiles(
            "https://abc.supabase.co", SecretStr("sb_secret_x"), httpx2.MockTransport(self.answer)
        )

    def answer(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append((f"{request.method} {request.url.path}", request.read(), request.headers))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    @property
    def calls(self) -> list[str]:
        return [call for call, _, _ in self.asked]


def put(supabase: Supabase, content: bytes = b"hello") -> None:
    file = io.BytesIO(content)
    file.seek(3)  # where the reader before it stopped
    supabase.store.put(KEY, file, len(content))


BUCKET = "GET /storage/v1/bucket/raw-uploads"
SAVE = f"POST /storage/v1/object/raw-uploads/{KEY}"


def test_a_file_goes_to_the_private_bucket():
    supabase = Supabase(ok(SAFE), ok({"Key": "x"}))
    put(supabase)
    assert supabase.calls == [BUCKET, SAVE]
    _, body, headers = supabase.asked[1]
    assert body == b"hello"
    assert (headers["content-length"], headers["content-type"]) == ("5", "application/octet-stream")
    assert "transfer-encoding" not in headers
    assert headers["apikey"] == "sb_secret_x"
    assert "authorization" not in headers, "Supabase refuses the new keys there"


def test_the_bucket_is_made_private_and_without_versions():
    supabase = Supabase(problem("NoSuchBucket"), ok({"name": "raw-uploads"}), ok(SAFE), ok({}))
    put(supabase)
    assert supabase.calls == [BUCKET, "POST /storage/v1/bucket", BUCKET, SAVE]
    made = json.loads(supabase.asked[1][1])
    assert (made["public"], made["versioning_status"]) == (False, "DISABLED")
    assert made["file_size_limit"] == MAX_FILE_BYTES


def test_two_uploads_can_make_the_bucket_at_once():
    put(Supabase(problem("NoSuchBucket"), problem("BucketAlreadyExists"), ok(SAFE), ok({})))


@pytest.mark.parametrize(
    "bucket",
    [
        SAFE | {"public": True},
        {"id": "raw-uploads"},
        SAFE | {"versioning_status": "ENABLED"},
        SAFE | {"versioning_status": "SUSPENDED"},
        [],
    ],
)
def test_an_unsafe_bucket_gets_no_file(bucket):
    supabase = Supabase(ok(bucket))
    with pytest.raises(RawFilesUnavailable):
        put(supabase)
    assert supabase.calls == [BUCKET]


@pytest.mark.parametrize(
    "failure",
    [
        problem("EntityTooLarge"),
        problem("SlowDown", 429),
        httpx2.Response(502, text="<html>"),
        httpx2.Response(200, text="<html>"),
        httpx2.ReadTimeout("private text"),
    ],
)
def test_a_failed_save_says_so_and_logs_no_text(failure, caplog):
    with pytest.raises(RawFilesUnavailable):
        put(Supabase(ok(SAFE), failure))
    assert "Supabase Storage" in caplog.text
    assert "private text" not in caplog.text


@pytest.mark.parametrize("answer", [ok([{"name": KEY, "is_delete_marker": False}]), ok([]), problem("NoSuchBucket")])
def test_a_confirmed_deletion(answer):
    supabase = Supabase(answer)
    supabase.store.delete(KEY)
    call, body, _ = supabase.asked[0]
    assert call == "DELETE /storage/v1/object/raw-uploads"
    assert json.loads(body) == {"prefixes": [KEY]}


@pytest.mark.parametrize(
    "answer",
    [
        ok([{"name": KEY, "is_delete_marker": True}]),
        ok([{"name": KEY, "is_versioned": True}]),
        ok({"message": "queued"}),
        ok(["x"]),
        problem("AccessDenied", 403),
        problem("InternalError", 500),
        httpx2.ConnectError("down"),
    ],
)
def test_anything_else_is_not_a_deletion(answer):
    with pytest.raises(RawFilesUnavailable):
        Supabase(answer).store.delete(KEY)


def got(supabase: Supabase) -> bytes:
    target = io.BytesIO()
    supabase.store.get(KEY, target)
    return target.getvalue()


def test_a_file_comes_back_and_never_more_than_the_limit():
    supabase = Supabase(httpx2.Response(200, content=b"hello"))
    assert got(supabase) == b"hello"
    assert supabase.calls == [f"GET /storage/v1/object/raw-uploads/{KEY}"]
    assert len(got(Supabase(httpx2.Response(200, content=b"a" * (MAX_FILE_BYTES + 5000))))) == MAX_FILE_BYTES + 1


@pytest.mark.parametrize("code", ["NoSuchKey", "NoSuchBucket"])
def test_a_missing_file_is_told_apart_from_an_outage(code):
    with pytest.raises(RawFileMissing):
        got(Supabase(problem(code)))
    for failure in (problem("InternalError", 500), problem("AccessDenied", 403), httpx2.ReadTimeout("x")):
        with pytest.raises(RawFilesUnavailable):
            got(Supabase(failure))


def test_the_local_folder(tmp_path, caplog):
    store = LocalRawFiles(tmp_path)
    store.put(KEY, io.BytesIO(b"longer content"), 14)
    store.put(KEY, io.BytesIO(b"short"), 5)
    assert (tmp_path / KEY).read_bytes() == b"short"
    target = io.BytesIO()
    store.get(KEY, target)
    assert target.getvalue() == b"short"
    store.delete(KEY)
    store.delete(KEY)
    assert not (tmp_path / KEY).exists()
    with pytest.raises(RawFileMissing):
        store.get(KEY, target)
    for key in ("../outside", "/etc/passwd", KEY + "/x"):
        with pytest.raises(ValueError):
            store.put(key, io.BytesIO(b"x"), 1)
    (tmp_path / KEY).mkdir()
    with caplog.at_level(logging.ERROR), pytest.raises(RawFilesUnavailable):
        store.delete(KEY)


def test_the_local_list(tmp_path, caplog):
    store = LocalRawFiles(tmp_path / "raw")
    assert list(store.list()) == []
    store.put(KEY, io.BytesIO(b"x"), 1)
    (tmp_path / "raw" / KEY).with_name("notes.txt").write_text("x")
    ((key, changed_at),) = store.list()
    assert key == KEY
    assert abs(datetime.now(UTC) - changed_at) < timedelta(minutes=1)
    assert "did not make" in caplog.text and "notes" not in caplog.text


def page(*keys, cursor=None):
    entries = [{"id": "x", "name": key, "updated_at": "2026-12-24T11:46:58.609Z", "metadata": {}} for key in keys]
    more = {"hasNext": True, "nextCursor": cursor} if cursor else {"hasNext": False}
    return ok({"folders": [], "objects": entries} | more)


def test_the_supabase_list_goes_through_all_pages():
    supabase = Supabase(page(KEY, cursor="abc"), page(KEY[:-1] + "b", "by-hand.csv"))
    found = list(supabase.store.list())
    assert found == [(key, datetime(2026, 12, 24, 11, 46, 58, 609000, UTC)) for key in (KEY, KEY[:-1] + "b")]
    assert supabase.calls == ["POST /storage/v1/object/list-v2/raw-uploads"] * 2
    assert [json.loads(body) for _, body, _ in supabase.asked] == [{"limit": 1000}, {"limit": 1000, "cursor": "abc"}]


@pytest.mark.parametrize(
    "answer",
    [ok([]), ok({"objects": []}), ok({"objects": [{"name": KEY}], "hasNext": False}), problem("InternalError", 500)],
)
def test_a_list_that_cannot_be_read_is_not_an_empty_list(answer):
    with pytest.raises(RawFilesUnavailable):
        list(Supabase(answer).store.list())


def test_supabase_is_used_whenever_it_is_set(environment):
    environment(APP_ENV="development")
    assert isinstance(build_raw_file_store(load_settings(env_file=None)), LocalRawFiles)
    environment(APP_ENV="development", SUPABASE_URL="https://abc.supabase.co", SUPABASE_SECRET_KEY="sb_secret_x")
    assert isinstance(build_raw_file_store(load_settings(env_file=None)), SupabaseRawFiles)
