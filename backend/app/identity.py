"""Who a person is. Supabase Auth answers that. This file is the only place that knows about it.

Emails and passwords pass through here. Neither is stored in the app schema or written to a log.
"""

import hmac
import logging
import re
from collections.abc import Collection, Iterator
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID, uuid5

import httpx2
from pydantic import SecretStr

from app.settings import Settings

logger = logging.getLogger(__name__)
# At INFO these two log every address they call, and a search by email has the email in it.
for _name in ("httpx2", "httpcore2"):
    logging.getLogger(_name).setLevel(logging.WARNING)


@dataclass(frozen=True)
class Identity:
    user_id: UUID


class IdentityUnavailable(Exception):
    """The provider did not give a usable answer. This is not the same as a wrong password."""


class IdentityProvider(Protocol):
    def verify_password(self, email: str, password: SecretStr, client_ip: str | None = None) -> Identity | None:
        """Returns None for an unknown email, a wrong password and a blocked account alike.

        Raises IdentityUnavailable if the provider cannot answer.
        """
        ...

    def find_user(self, email: str) -> Identity | None:
        """The account with exactly this email, or None. Raises IdentityUnavailable."""
        ...

    def emails(self, user_ids: Collection[UUID]) -> dict[UUID, str]:
        """Current emails, to show and never to store. Leaves out what cannot be read in time. Does not raise."""
        ...


class DevelopmentIdentityProvider:
    """Accepts any email with one shared password. Settings refuse that password outside development.

    The same email always gets the same user id, and every email has an account.
    """

    _NAMESPACE = UUID("6f6b0c1e-52a4-4c55-9a53-3f1d1f4b7a10")

    def __init__(self, password: SecretStr) -> None:
        self._password = password
        self._emails: dict[UUID, str] = {}  # since the last start, because an id cannot be turned back into an email

    def verify_password(self, email: str, password: SecretStr, client_ip: str | None = None) -> Identity | None:
        correct = hmac.compare_digest(password.get_secret_value().encode(), self._password.get_secret_value().encode())
        return self.find_user(email) if correct else None

    def find_user(self, email: str) -> Identity:
        user_id = uuid5(self._NAMESPACE, email)
        self._emails[user_id] = email
        return Identity(user_id)

    def emails(self, user_ids: Collection[UUID]) -> dict[UUID, str]:
        return {user_id: self._emails[user_id] for user_id in user_ids if user_id in self._emails}


# Supabase tells these apart. The person who signs in is told the same for all of them.
_REFUSED = {"invalid_credentials", "email_not_confirmed", "user_banned"}
_ERROR_CODE = re.compile(r"[a-z0-9_]{1,60}")
_PAGE_SIZE = 100
_MAX_PAGES = 20
_EMAILS_SECONDS = 4.0


class SupabaseIdentityProvider:
    """Talks to Supabase Auth with the secret key, from this server only.

    A sign-in there also returns tokens. They are dropped, because our own session is the only one the app uses.
    """

    def __init__(self, url: str, secret_key: SecretStr, transport: httpx2.BaseTransport | None = None) -> None:
        self._client = httpx2.Client(
            base_url=f"{url}/auth/v1",
            headers={"apikey": secret_key.get_secret_value(), "User-Agent": "seller-finance-api"},
            timeout=httpx2.Timeout(8, connect=3),
            transport=transport,
        )
        self._workers = ThreadPoolExecutor(max_workers=8, thread_name_prefix="supabase")

    def close(self) -> None:
        self._workers.shutdown(cancel_futures=True)
        self._client.close()

    def verify_password(self, email: str, password: SecretStr, client_ip: str | None = None) -> Identity | None:
        # Without the person's own address, Supabase counts every sign-in against the address of this server.
        headers = {"Sb-Forwarded-For": client_ip} if client_ip else {}
        response = self._send(
            "POST",
            "/token",
            params={"grant_type": "password"},
            json={"email": email, "password": password.get_secret_value()},
            headers=headers,
        )
        if response.status_code == 400 and _error_code(response) in _REFUSED:
            return None
        with _expecting_a_user(response):
            return Identity(UUID(response.json()["user"]["id"]))

    def find_user(self, email: str) -> Identity | None:
        # Supabase has no search by exact email. `filter` matches part of an email or a name, and may be ignored, so the
        # comparison here is the one that counts.
        for page in range(1, _MAX_PAGES + 1):
            params: dict[str, str | int] = {"filter": email, "page": page, "per_page": _PAGE_SIZE}
            response = self._send("GET", "/admin/users", params=params)
            with _expecting_a_user(response):
                users = response.json()["users"]
                for user in users:
                    if (user.get("email") or "").lower() == email.lower():
                        return Identity(UUID(user["id"]))
            if not users:
                return None
        logger.error("Too many Supabase users match one search")
        raise IdentityUnavailable

    def emails(self, user_ids: Collection[UUID]) -> dict[UUID, str]:
        searches = {user_id: self._workers.submit(self._email, user_id) for user_id in user_ids}
        done, late = wait(searches.values(), timeout=_EMAILS_SECONDS)
        for search in late:
            search.cancel()
        found = {user_id: search.result() for user_id, search in searches.items() if search in done}
        return {user_id: email for user_id, email in found.items() if email}

    def _email(self, user_id: UUID) -> str | None:
        try:
            response = self._send("GET", f"/admin/users/{user_id}")
            if response.status_code == 404:
                return None  # the account was deleted
            with _expecting_a_user(response):
                return str(response.json()["email"])
        except IdentityUnavailable:
            return None

    def _send(self, method: str, path: str, **options: Any) -> httpx2.Response:
        try:
            return self._client.request(method, path, **options)
        except httpx2.HTTPError as error:
            # Only the type: the message can hold the address, and the address can hold an email.
            logger.error("Supabase Auth did not answer: %s", type(error).__name__)
            raise IdentityUnavailable from None


def _error_code(response: httpx2.Response) -> str:
    code = response.headers.get("x-sb-error-code", "")
    if not code:
        try:
            code = str(response.json().get("error_code"))
        except (ValueError, AttributeError):
            code = ""
    return code if _ERROR_CODE.fullmatch(code) else "no_code"


@contextmanager
def _expecting_a_user(response: httpx2.Response) -> Iterator[None]:
    """Turns any answer that is not the expected one into IdentityUnavailable. Logs the code and never the body."""
    if response.status_code != 200:
        logger.error("Supabase Auth answered %s %s", response.status_code, _error_code(response))
        raise IdentityUnavailable
    try:
        yield
    except (ValueError, KeyError, TypeError, AttributeError):
        logger.error("Supabase Auth gave an answer that could not be read")
        raise IdentityUnavailable from None


def build_identity_provider(settings: Settings) -> IdentityProvider | None:
    """None is only possible in development. Sign-in then answers 503."""
    if settings.supabase_url and settings.supabase_secret_key:
        return SupabaseIdentityProvider(settings.supabase_url, settings.supabase_secret_key)
    if settings.dev_login_password:
        return DevelopmentIdentityProvider(settings.dev_login_password)
    return None
