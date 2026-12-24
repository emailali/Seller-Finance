"""Where uploaded files wait until they have been read. Never the database, and never a public address.

A raw file can hold buyer data. Nothing here logs a file's content, and `delete` returns only when the store has
confirmed that the file is gone.
"""

import logging
import os
import re
import tempfile
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, BinaryIO, Protocol

import httpx2
from pydantic import SecretStr

from app.settings import Settings

logger = logging.getLogger(__name__)

BUCKET = "raw-uploads"
MAX_FILE_BYTES = 20 * 1024 * 1024
_CHUNK = 256 * 1024
_KEY = re.compile(r"[0-9a-f-]{36}/[0-9a-f]{32}")
_ERROR_CODE = re.compile(r"[A-Za-z0-9_]{1,60}")


class RawFilesUnavailable(Exception):
    """The store did not confirm. After `put` or `delete`, assume that the file may exist."""


class RawFileMissing(Exception):
    """The store has no such file."""


class RawFileStore(Protocol):
    def put(self, key: str, file: BinaryIO, size: int) -> None:
        """Saves the file from its start, and replaces one with the same key. Raises RawFilesUnavailable."""
        ...

    def get(self, key: str, target: BinaryIO) -> None:
        """Writes the file to `target`, and at most one byte over the limit. The caller compares the SHA-256.

        Raises RawFileMissing or RawFilesUnavailable.
        """
        ...

    def delete(self, key: str) -> None:
        """Returns once the file is gone, also when it was never there. Raises RawFilesUnavailable."""
        ...

    def list(self) -> Iterator[tuple[str, datetime]]:
        """The key of every stored file, and when it was last written. Raises RawFilesUnavailable."""
        ...


def _chunks(file: BinaryIO) -> Iterator[bytes]:
    file.seek(0)
    while chunk := file.read(_CHUNK):
        yield chunk


def _copy(chunks: Iterable[bytes], target: BinaryIO) -> None:
    left = MAX_FILE_BYTES + 1
    for chunk in chunks:
        target.write(chunk[:left])
        left -= len(chunk)
        if left <= 0:
            return


def _is_ours(key: str) -> bool:
    """Something that a person put there by hand is reported and left alone."""
    if _KEY.fullmatch(key):
        return True
    logger.warning("The raw-file store holds a file that this app did not make")
    return False


class LocalRawFiles:
    """A private folder on this computer, for development and tests."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def _path(self, key: str) -> Path:
        if not _KEY.fullmatch(key):
            raise ValueError("Not a raw file key")
        return self._folder / key

    def put(self, key: str, file: BinaryIO, size: int) -> None:
        path = self._path(key)
        try:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as saved:
                for chunk in _chunks(file):
                    saved.write(chunk)
        except OSError as error:
            logger.error("A raw file could not be saved: %s", type(error).__name__)
            raise RawFilesUnavailable from None

    def get(self, key: str, target: BinaryIO) -> None:
        try:
            with open(self._path(key), "rb") as saved:
                _copy(iter(lambda: saved.read(_CHUNK), b""), target)
        except FileNotFoundError:
            raise RawFileMissing from None
        except OSError as error:
            logger.error("A raw file could not be read: %s", type(error).__name__)
            raise RawFilesUnavailable from None

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink(missing_ok=True)
        except OSError as error:
            logger.error("A raw file could not be deleted: %s", type(error).__name__)
            raise RawFilesUnavailable from None

    def list(self) -> Iterator[tuple[str, datetime]]:
        for path in sorted(self._folder.glob("*/*")):
            key = path.relative_to(self._folder).as_posix()
            if _is_ours(key):
                try:
                    yield key, datetime.fromtimestamp(path.stat().st_mtime, UTC)
                except FileNotFoundError:
                    continue


class SupabaseRawFiles:
    """A private bucket in Supabase Storage, reached with the secret key from this server only.

    The bucket is made on first use. It is looked at again before every upload, because the dashboard can make a bucket
    public, or turn on versioning, which keeps a copy of every deleted file.
    """

    def __init__(self, url: str, secret_key: SecretStr, transport: httpx2.BaseTransport | None = None) -> None:
        self._client = httpx2.Client(
            base_url=f"{url}/storage/v1",
            headers={"apikey": secret_key.get_secret_value(), "User-Agent": "seller-finance-api"},
            timeout=httpx2.Timeout(30, connect=3),
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def put(self, key: str, file: BinaryIO, size: int) -> None:
        self._require_safe_bucket()
        response = self._send(
            "POST",
            f"/object/{BUCKET}/{key}",
            content=_chunks(file),
            headers={"Content-Type": "application/octet-stream", "Content-Length": str(size), "x-upsert": "true"},
        )
        _expect_ok(response)

    def get(self, key: str, target: BinaryIO) -> None:
        try:
            with self._client.stream("GET", f"/object/{BUCKET}/{key}") as response:
                if response.status_code == 200:
                    _copy(response.iter_bytes(_CHUNK), target)
                    return
                response.read()
        except httpx2.HTTPError as error:
            logger.error("Supabase Storage did not answer: %s", type(error).__name__)
            raise RawFilesUnavailable from None
        if _error_code(response) in ("NoSuchKey", "NoSuchBucket"):
            raise RawFileMissing
        _expect_ok(response)

    def delete(self, key: str) -> None:
        response = self._send("DELETE", f"/object/{BUCKET}", json={"prefixes": [key]})
        if _error_code(response) == "NoSuchBucket":
            return
        removed = _expect_ok(response)
        # An empty list means that there was no such file. A hidden or kept version is not a deletion.
        if not isinstance(removed, list) or any(
            not isinstance(item, dict) or item.get("is_delete_marker") or item.get("is_versioned") for item in removed
        ):
            logger.error("Supabase Storage did not confirm a deletion")
            raise RawFilesUnavailable

    def list(self) -> Iterator[tuple[str, datetime]]:
        """A bucket that does not exist yet has an empty list."""
        cursor: dict[str, str] = {}
        while True:
            page = _expect_ok(self._send("POST", f"/object/list-v2/{BUCKET}", json={"limit": 1000} | cursor))
            try:
                found = [(str(item["name"]), datetime.fromisoformat(item["updated_at"])) for item in page["objects"]]
                cursor = {"cursor": str(page["nextCursor"])} if page["hasNext"] else {}
            except (KeyError, TypeError, ValueError):
                logger.error("Supabase Storage sent a list that cannot be read")
                raise RawFilesUnavailable from None
            yield from ((key, changed_at) for key, changed_at in found if _is_ours(key))
            if not cursor:
                return

    def _require_safe_bucket(self) -> None:
        response = self._send("GET", f"/bucket/{BUCKET}")
        if _error_code(response) == "NoSuchBucket":
            settings = {"public": False, "versioning_status": "DISABLED", "file_size_limit": MAX_FILE_BYTES}
            created = self._send("POST", "/bucket", json={"id": BUCKET, "name": BUCKET} | settings)
            if _error_code(created) != "BucketAlreadyExists":  # another upload was first
                _expect_ok(created)
            response = self._send("GET", f"/bucket/{BUCKET}")
        bucket = _expect_ok(response)
        if not isinstance(bucket, dict) or bucket.get("public") is not False:
            logger.error("The bucket %s is not private, so nothing is uploaded to it", BUCKET)
            raise RawFilesUnavailable
        if bucket.get("versioning_status", "DISABLED") != "DISABLED":
            logger.error("The bucket %s keeps versions of deleted files, so nothing is uploaded to it", BUCKET)
            raise RawFilesUnavailable

    def _send(self, method: str, path: str, **options: Any) -> httpx2.Response:
        try:
            return self._client.request(method, path, **options)
        except httpx2.HTTPError as error:
            logger.error("Supabase Storage did not answer: %s", type(error).__name__)
            raise RawFilesUnavailable from None


def _error_code(response: httpx2.Response) -> str | None:
    """None for a success. Storage answers most problems with status 400 and names them in the body."""
    if response.status_code == 200:
        return None
    try:
        code = str(response.json().get("code"))
    except (ValueError, AttributeError):
        code = ""
    return code if _ERROR_CODE.fullmatch(code) else "no_code"


def _expect_ok(response: httpx2.Response) -> Any:
    code = _error_code(response)
    if code is None:
        try:
            return response.json()
        except ValueError:
            code = "not_json"
    logger.error("Supabase Storage answered %s %s", response.status_code, code)
    raise RawFilesUnavailable


def build_raw_file_store(settings: Settings) -> RawFileStore:
    if settings.supabase_url and settings.supabase_secret_key:
        return SupabaseRawFiles(settings.supabase_url, settings.supabase_secret_key)
    return LocalRawFiles(Path(tempfile.gettempdir()) / "seller-finance-raw-files")  # only possible in development
