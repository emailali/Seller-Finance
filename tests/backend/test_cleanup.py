"""Raw files go when their upload ends and at the latest after 24 hours, whatever fails on the way."""

import os
import signal
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import httpx2
import pytest
from app import cleanup as cleaning
from app import importing, uploads
from app.cleanup import Cleanup
from app.raw_files import RawFilesUnavailable
from fastapi.testclient import TestClient
from test_importing import confirm, previewed
from test_uploads import CSV, Store, cancel, get, refused, send, start, stored


@pytest.fixture
def store(api, raw_folder, owner) -> Store:
    # Other tests leave uploads in the shared database, whose files are in folders that no longer exist.
    owner.execute("update app.upload_files set raw_deleted_at = now() where raw_deleted_at is null")
    api.state.raw_files = Store(raw_folder)
    return api.state.raw_files


@pytest.fixture
def cleanup(api, store) -> Cleanup:
    api.state.cleanup = Cleanup(api.state.database, store)
    return api.state.cleanup


def make_older(owner, upload, hours: float = 24, minutes: float = 1) -> None:
    age = timedelta(hours=hours, minutes=minutes)
    owner.execute(
        "update app.upload_batches set created_at = created_at - %s where id = %s and state <> 'expired'", [age, upload]
    )
    owner.execute(
        """update app.upload_files set created_at = created_at - %s, raw_expires_at = raw_expires_at - %s
           where upload_batch_id = %s""",
        [age, age, upload],
    )


def events(owner, upload) -> list[tuple]:
    return owner.execute(
        "select event_type, actor_id from app.audit_events where entity_id = %s order by created_at", [upload]
    ).fetchall()


def with_file(person) -> str:
    upload = start(person)
    assert send(person, upload).status_code == 201
    return upload


# The limit


def test_a_file_is_deleted_after_24_hours_and_not_before(owner_browser, cleanup, raw_folder, owner):
    upload = with_file(owner_browser)
    make_older(owner, upload, 23, 58)
    cleanup.run_once()
    assert (get(owner_browser, upload)["state"], len(stored(raw_folder))) == ("uploaded", 1)

    make_older(owner, upload, 0, 3)
    cleanup.run_once()
    ended = get(owner_browser, upload)
    assert (ended["state"], stored(raw_folder)) == ("expired", [])
    assert ended["files"][0]["raw_deleted_at"]
    assert events(owner, upload) == [("upload.expired", None)]
    refused(send(owner_browser, upload), 409, "no longer takes files")
    cleanup.run_once()
    assert get(owner_browser, upload) == ended, "a second run changes nothing"


def test_a_shorter_limit(api, owner_browser):
    settings = api.state.settings
    api.state.settings = settings.model_copy(update={"raw_file_max_age_hours": 2})
    file = send(owner_browser, start(owner_browser)).json()
    created, expires = (datetime.fromisoformat(file[name]) for name in ("created_at", "raw_expires_at"))
    assert expires - created == timedelta(hours=2)


def test_the_oldest_file_ends_the_whole_upload(owner_browser, cleanup, raw_folder, owner):
    upload = with_file(owner_browser)
    make_older(owner, upload)
    assert send(owner_browser, upload, CSV + b"x").status_code == 201
    cleanup.run_once()
    assert (get(owner_browser, upload)["state"], stored(raw_folder)) == ("expired", [])


def test_an_upload_without_files_ends_too(owner_browser, cleanup, owner):
    old, new = start(owner_browser), start(owner_browser)
    make_older(owner, old)
    cleanup.run_once()
    assert [get(owner_browser, upload)["state"] for upload in (old, new)] == ["expired", "uploaded"]


def test_an_upload_whose_only_file_was_not_stored(owner_browser, cleanup, store, owner):
    upload = start(owner_browser)
    store.put_fails = True
    assert send(owner_browser, upload).status_code == 503
    make_older(owner, upload)
    cleanup.run_once()
    assert get(owner_browser, upload)["state"] == "expired"


def test_a_new_file_in_an_old_upload_gets_its_own_time(owner_browser, cleanup, owner):
    upload = start(owner_browser)
    make_older(owner, upload)
    send(owner_browser, upload)
    cleanup.run_once()
    assert get(owner_browser, upload)["state"] == "uploaded"


def test_an_abandoned_preview(owner_browser, cleanup, raw_folder, owner):
    upload, shown = previewed(owner_browser)
    make_older(owner, upload)
    cleanup.run_once()
    assert (get(owner_browser, upload)["state"], stored(raw_folder)) == ("expired", [])
    refused(confirm(owner_browser, upload, shown["preview_fingerprint"]), 409, "has ended")
    assert owner.execute("select count(*) from app.statements where upload_batch_id = %s", [upload]).fetchone()[0] == 0


def test_every_organization_is_cleaned(owner_browser, browser, new_organization, cleanup, raw_folder, owner):
    new_organization("Other shop", "other@example.com")
    other = browser()
    other.sign_in("other@example.com")
    pairs = [(owner_browser, with_file(owner_browser)), (other, with_file(other))]
    for _, upload in pairs:
        make_older(owner, upload)
    cleanup.run_once()
    assert [get(person, upload)["state"] for person, upload in pairs] == ["expired", "expired"]
    assert stored(raw_folder) == []


# Failures


def test_a_store_that_is_down_is_asked_again(owner_browser, cleanup, store, raw_folder, owner, caplog):
    first, second = with_file(owner_browser), with_file(owner_browser)
    make_older(owner, first)
    store.delete_fails = True
    cancel(owner_browser, second)
    cleanup.run_once()
    for upload in (first, second):
        assert get(owner_browser, upload)["files"][0]["raw_deleted_at"] is None, "not claimed"
    assert len(stored(raw_folder)) == 2
    assert "may still exist" in caplog.text
    store.delete_fails = False
    cleanup.run_once()
    assert stored(raw_folder) == []
    assert all(get(owner_browser, upload)["files"][0]["raw_deleted_at"] for upload in (first, second))


@pytest.mark.parametrize("problem", [RawFilesUnavailable, ValueError])
def test_one_file_that_cannot_be_deleted_does_not_block_the_others(
    owner_browser, cleanup, store, raw_folder, owner, monkeypatch, problem
):
    upload = start(owner_browser)
    for number in range(4):
        send(owner_browser, upload, CSV + b"%d" % number)
    make_older(owner, upload)
    first = owner.execute(
        "select storage_key from app.upload_files where upload_batch_id = %s order by id limit 1", [upload]
    ).fetchone()[0]
    delete = store.delete

    def fails_once(key):
        if key == first:
            raise problem
        delete(key)

    monkeypatch.setattr(store, "delete", fails_once)
    cleanup.run_once()
    assert len(stored(raw_folder)) == 1
    assert sum(file["raw_deleted_at"] is None for file in get(owner_browser, upload)["files"]) == 1


class Killed(BaseException):
    """Stands for a process that ends at once. No `except Exception` can catch it."""


@pytest.mark.parametrize("step", ["cancel", "refuse", "save"])
def test_a_crash_between_the_end_and_the_deletion(owner_browser, cleanup, raw_folder, monkeypatch, step):
    def killed(*_):
        raise Killed

    monkeypatch.setattr(uploads, "delete_raw_files", killed)
    monkeypatch.setattr(importing, "delete_raw_files", killed)
    if step == "save":
        upload, shown = previewed(owner_browser)
        with pytest.raises(Killed):
            confirm(owner_browser, upload, shown["preview_fingerprint"])
    else:
        upload = start(owner_browser)
        send(owner_browser, upload, CSV if step == "cancel" else b'a,"b\n' + b"x" * 200)
        with pytest.raises(Killed):
            owner_browser.post(f"/v1/uploads/{upload}/{'cancel' if step == 'cancel' else 'inspect'}")
    state = {"cancel": "cancelled", "refuse": "failed", "save": "processed"}[step]
    assert (get(owner_browser, upload)["state"], len(stored(raw_folder))) == (state, 1)
    cleanup.run_once()  # at once, without waiting for the limit
    assert stored(raw_folder) == []
    assert get(owner_browser, upload)["files"][0]["raw_deleted_at"]


def test_a_crash_after_the_deletion(owner_browser, cleanup, store, raw_folder, owner, monkeypatch):
    upload = with_file(owner_browser)
    make_older(owner, upload)
    delete = store.delete

    def killed(key):
        delete(key)
        raise Killed

    monkeypatch.setattr(store, "delete", killed)
    with pytest.raises(Killed):
        cleanup.run_once()
    assert (stored(raw_folder), get(owner_browser, upload)["files"][0]["raw_deleted_at"]) == ([], None)
    monkeypatch.undo()
    cleanup.run_once()
    assert get(owner_browser, upload)["files"][0]["raw_deleted_at"]


def test_a_file_that_is_being_stored_is_left_for_the_next_run(owner_browser, cleanup, store, raw_folder, owner):
    """Otherwise the store could finish after the deletion, and the file would stay for ever."""
    upload = with_file(owner_browser)
    store.reached.clear()
    store.go_on.clear()
    sender = threading.Thread(target=send, args=(owner_browser, upload))
    sender.start()
    try:
        assert store.reached.wait(10)
        make_file_overdue = "update app.upload_files set created_at = created_at - interval '25 hours', "
        make_file_overdue += "raw_expires_at = raw_expires_at - interval '25 hours' where upload_batch_id = %s"
        owner.execute(make_file_overdue, [upload])
        cleanup.run_once()
        assert len(stored(raw_folder)) == 1
    finally:
        store.go_on.set()
        sender.join(10)
    assert get(owner_browser, upload)["state"] == "uploaded"
    cleanup.run_once()
    assert (get(owner_browser, upload)["state"], stored(raw_folder)) == ("expired", [])


def test_the_cleanup_during_a_confirmation(owner_browser, cleanup, raw_folder, owner, monkeypatch):
    """The upload becomes overdue while it is being saved. Saving wins, and the files go."""
    upload, shown = previewed(owner_browser)
    save = importing._save

    def slow(*arguments):
        cleanup.run_once()
        save(*arguments)

    monkeypatch.setattr(importing, "_save", slow)
    make_older(owner, upload, 23, 59)
    response = confirm(owner_browser, upload, shown["preview_fingerprint"])
    assert response.json()["upload"]["state"] == "processed"
    assert stored(raw_folder) == []


# Files that nobody knows


def test_unknown_files_are_deleted_after_an_hour(owner_browser, cleanup, store, raw_folder, owner, caplog):
    known = with_file(owner_browser)
    ended = with_file(owner_browser)
    late = owner.execute("select storage_key from app.upload_files where upload_batch_id = %s", [ended]).fetchone()[0]
    cancel(owner_browser, ended)
    folder = late.split("/")[0]
    unknown, fresh = f"{folder}/{'e' * 32}", f"{folder}/{'f' * 32}"
    for key in (late, unknown, fresh):  # the first arrived after its own deletion
        with (raw_folder / key).open("wb") as file:
            file.write(key.encode())
    two_hours_ago = time.time() - 7200
    for path in raw_folder.rglob("*"):
        if path.is_file() and path.name != "f" * 32:
            os.utime(path, (two_hours_ago, two_hours_ago))
    cleanup.run_once()
    assert stored(raw_folder) == sorted([CSV, fresh.encode()])
    assert get(owner_browser, known)["state"] == "uploaded"
    assert "belongs to no waiting upload" in caplog.text and folder not in caplog.text


def test_the_store_is_looked_at_once_an_hour(cleanup, store, monkeypatch):
    looks = []
    monkeypatch.setattr(store, "list", lambda: looks.append(1) or iter(()))
    cleanup.run_once()
    cleanup.run_once()
    assert len(looks) == 1
    cleanup._last_look -= cleaning.LOOK_AT_THE_STORE_SECONDS
    cleanup.run_once()
    assert len(looks) == 2


def test_an_unknown_file_that_stays_makes_the_run_unfinished(cleanup, store, raw_folder):
    for letter in "ab":
        path = raw_folder / "11111111-2222-4333-8444-555555555555" / (letter * 32)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        os.utime(path, (0, 0))
    store.delete_fails = True
    for _ in range(2):
        with pytest.raises(RawFilesUnavailable):
            cleanup.run_once()
    store.delete_fails = False
    cleanup.run_once()
    assert stored(raw_folder) == []


# Noticing that it does not work


def test_the_health_address(owner_browser, cleanup, store, owner, caplog, monkeypatch):
    def status() -> int:
        return owner_browser.get("/health/cleanup").status_code

    upload = with_file(owner_browser)
    make_older(owner, upload)
    store.delete_fails = True
    cleanup.run_once()
    assert status() == 200, "it still has an hour"
    make_older(owner, upload, 1, 0)
    cleanup.run_once()
    response = owner_browser.get("/health/cleanup")
    assert (response.status_code, response.json()) == (503, {"detail": "The deletion of raw files is late."})
    assert "more than an hour after its limit" in caplog.text
    store.delete_fails = False
    cleanup.run_once()
    assert status() == 200
    cleanup._last_finished -= cleaning.SILENT_FOR_SECONDS + 1
    assert status() == 503, "the thread died or hangs"


def test_the_thread_goes_on_after_an_error(api, store, monkeypatch, caplog):
    monkeypatch.setattr(cleaning, "AFTER_AN_ERROR_SECONDS", 0.01)
    runs = threading.Semaphore(0)

    def fails(self):
        runs.release()
        raise RuntimeError("private text")

    monkeypatch.setattr(Cleanup, "run_once", fails)
    cleanup = Cleanup(api.state.database, store)
    cleanup.start()
    assert all(runs.acquire(timeout=5) for _ in range(3))
    cleanup.stop()
    assert not cleanup._thread.is_alive()
    assert "RuntimeError" in caplog.text and "private text" not in caplog.text


def test_the_api_starts_and_stops_the_thread(api, monkeypatch):
    started = threading.Event()
    monkeypatch.setattr(Cleanup, "run_once", lambda self: started.set())
    api.state.cleanup = cleanup = Cleanup(api.state.database, api.state.raw_files)
    monkeypatch.setattr(api.state.database, "open", lambda: None)
    monkeypatch.setattr(api.state.database, "close", lambda: None)
    with TestClient(api):
        assert started.wait(5)
    assert not cleanup._thread.is_alive()


# The real thing: a killed process, and a new one that finds what it left


def test_a_killed_api_is_cleaned_up_by_the_next_one(environment, database_url, tmp_path, owner, owner_browser, store):
    environment(
        APP_ENV="development",
        DATABASE_URL=database_url,
        SESSION_SECRET="session-secret-for-tests-only-0123456789",
        CSRF_SECRET="csrf-secret-for-tests-only-0123456789abc",
        ALLOWED_ORIGINS="http://localhost:3000",
        TMPDIR=str(tmp_path),
    )
    folder = tmp_path / "seller-finance-raw-files"

    def run() -> tuple[subprocess.Popen, str]:
        with socket.create_server(("127.0.0.1", 0)) as free:
            port = free.getsockname()[1]
        command = [sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory", "--port", str(port)]
        process = subprocess.Popen(command, cwd=Path(__file__).parents[2] / "backend", stderr=subprocess.DEVNULL)
        address = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                if httpx2.get(address + "/health", trust_env=False).status_code == 200:
                    return process, address
            except httpx2.HTTPError:
                time.sleep(0.1)
        process.kill()
        raise AssertionError("The API did not start")

    process, address = run()
    try:
        with httpx2.Client(base_url=address, trust_env=False, headers=dict(owner_browser.headers)) as person:
            person.headers["Origin"] = "http://localhost:3000"
            person.headers["Cookie"] = "; ".join(f"{name}={value}" for name, value in owner_browser.cookies.items())
            upload = person.post("/v1/uploads").json()["id"]
            path = f"/v1/uploads/{upload}/files?file_type=csv"
            headers = {"Content-Type": "application/octet-stream"}
            assert person.post(path, content=CSV, headers=headers).status_code == 201
    finally:
        process.send_signal(signal.SIGKILL)
        process.wait(10)
    assert stored(folder) == [CSV]
    make_older(owner, upload)

    process, address = run()
    try:
        deadline = time.monotonic() + 20
        while stored(folder) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert stored(folder) == []
        assert httpx2.get(address + "/health/cleanup", trust_env=False).status_code == 200
    finally:
        process.terminate()
        assert process.wait(15) in (0, -signal.SIGTERM)
    assert get(owner_browser, upload)["state"] == "expired"
