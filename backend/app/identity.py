"""Who a person is. Supabase Auth answers that. This file is the only place that knows about it.

Emails and passwords pass through here. Neither is stored in the app schema or written to a log.
"""

import base64
import hmac
import json
import logging
import re
import secrets
from collections.abc import Collection, Iterator
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import dataclass, field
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
    """`pending` means that this person never opened a link that we or Supabase sent them, so they have no password."""

    user_id: UUID
    pending: bool = False


@dataclass(frozen=True)
class Account:
    email: str = field(repr=False)
    pending: bool = False


@dataclass(frozen=True)
class PasswordLink:
    """`token` works once and for a short time. Whoever has it can set the password, so it goes only into the email."""

    user_id: UUID
    token: str = field(repr=False)


@dataclass(frozen=True)
class PasswordSet:
    user_id: UUID
    email: str = field(repr=False)


class PasswordRefused(Exception):
    """The provider finds the password too weak."""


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

    def accounts(self, user_ids: Collection[UUID]) -> dict[UUID, Account]:
        """With current emails, to show and never to store. Leaves out what cannot be read in time. Does not raise."""
        ...

    def password_link(self, email: str) -> PasswordLink | None:
        """For an account that exists. None if there is none. Raises IdentityUnavailable."""
        ...

    def invite(self, email: str) -> PasswordLink:
        """Creates an account without a password. Raises IdentityUnavailable."""
        ...

    def set_password(self, token: str, password: SecretStr) -> PasswordSet | None:
        """Uses the token up. None if it is wrong, old or used. Raises PasswordRefused and IdentityUnavailable.

        `token` is one of a `PasswordLink`, or the access token that a link of the provider's own emails ends in.
        """
        ...


class DevelopmentIdentityProvider:
    """Accepts any email with one shared password. Settings refuse that password outside development.

    The same email always gets the same user id, and every email has an account.
    """

    _NAMESPACE = UUID("6f6b0c1e-52a4-4c55-9a53-3f1d1f4b7a10")

    def __init__(self, password: SecretStr) -> None:
        self._password = password
        self._emails: dict[UUID, str] = {}  # since the last start, because an id cannot be turned back into an email
        self._tokens: dict[str, str] = {}

    def verify_password(self, email: str, password: SecretStr, client_ip: str | None = None) -> Identity | None:
        correct = hmac.compare_digest(password.get_secret_value().encode(), self._password.get_secret_value().encode())
        return self.find_user(email) if correct else None

    def find_user(self, email: str) -> Identity:
        user_id = uuid5(self._NAMESPACE, email)
        self._emails[user_id] = email
        return Identity(user_id)

    def accounts(self, user_ids: Collection[UUID]) -> dict[UUID, Account]:
        return {user_id: Account(self._emails[user_id]) for user_id in user_ids if user_id in self._emails}

    def password_link(self, email: str) -> PasswordLink:
        token = secrets.token_hex(28)
        self._tokens[token] = email
        return PasswordLink(self.find_user(email).user_id, token)

    invite = password_link

    def set_password(self, token: str, password: SecretStr) -> PasswordSet | None:
        """The shared password stays the one that works."""
        email = self._tokens.pop(token, None)
        return PasswordSet(self.find_user(email).user_id, email) if email else None


# Supabase tells these apart. The person who signs in is told the same for all of them.
_REFUSED = {"invalid_credentials", "email_not_confirmed", "user_banned"}
_USED_UP = {"otp_expired", "user_not_found", "user_banned"}
_OVER = {"bad_jwt", "session_not_found", "session_expired", "no_authorization", "user_not_found", "user_banned"}
_ACCESS_TOKEN = re.compile(r"[\w-]+\.[\w-]+\.[\w-]+", re.ASCII)
_ERROR_CODE = re.compile(r"[a-z0-9_]{1,60}")
_PAGE_SIZE = 100
_MAX_PAGES = 20
_ACCOUNTS_SECONDS = 4.0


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
                        return Identity(UUID(user["id"]), pending=_is_pending(user))
            if not users:
                return None
        logger.error("Too many Supabase users match one search")
        raise IdentityUnavailable

    def accounts(self, user_ids: Collection[UUID]) -> dict[UUID, Account]:
        searches = {user_id: self._workers.submit(self._account, user_id) for user_id in user_ids}
        done, late = wait(searches.values(), timeout=_ACCOUNTS_SECONDS)
        for search in late:
            search.cancel()
        found = {user_id: search.result() for user_id, search in searches.items() if search in done}
        return {user_id: account for user_id, account in found.items() if account}

    def password_link(self, email: str) -> PasswordLink | None:
        response = self._send("POST", "/admin/generate_link", json={"type": "recovery", "email": email})
        if response.status_code == 404 and _error_code(response) == "user_not_found":
            return None
        return self._link(response)

    def invite(self, email: str) -> PasswordLink:
        # This sends no email. Supabase only creates the account and the token.
        return self._link(self._send("POST", "/admin/generate_link", json={"type": "invite", "email": email}))

    def _link(self, response: httpx2.Response) -> PasswordLink:
        with _expecting_a_user(response):
            body = response.json()
            return PasswordLink(UUID(body["id"]), str(body["hashed_token"]))

    def set_password(self, token: str, password: SecretStr) -> PasswordSet | None:
        is_access_token = _ACCESS_TOKEN.fullmatch(token) is not None
        found = self._from_access_token(token) if is_access_token else self._from_link_token(token)
        if found is None:
            return None
        response = self._send("PUT", f"/admin/users/{found.user_id}", json={"password": password.get_secret_value()})
        if response.status_code == 422 and _error_code(response) in {"weak_password", "validation_failed"}:
            raise PasswordRefused
        with _expecting_a_user(response):
            UUID(response.json()["id"])
        if is_access_token:
            self._end_access(token, found.user_id)
        return found

    def _from_link_token(self, token: str) -> PasswordSet | None:
        # "email" stands for both kinds of token. The answer also holds a session of Supabase, which is dropped.
        response = self._send("POST", "/verify", json={"type": "email", "token_hash": token})
        if response.status_code in (400, 403, 404) and _error_code(response) in _USED_UP:
            return None
        with _expecting_a_user(response):
            return _changed(response.json()["user"])

    def _from_access_token(self, token: str) -> PasswordSet | None:
        """The links in Supabase's own emails are used up when they are opened, and lead to us with an access token."""
        response = self._send("GET", "/user", headers={"Authorization": f"Bearer {token}"})
        if response.status_code in (401, 403, 404) and _error_code(response) in _OVER:
            return None
        with _expecting_a_user(response):
            found = _changed(response.json())
            if not _came_from_a_link(token):
                logger.error("An access token that did not come from a link was offered for a password")
                return None
            return found

    def _end_access(self, token: str, user_id: UUID) -> None:
        """So that the same link cannot set a second password within its hour."""
        try:
            response = self._send(
                "POST", "/logout", params={"scope": "global"}, headers={"Authorization": f"Bearer {token}"}
            )
        except IdentityUnavailable:
            logger.error("The link of user %s may still work until it expires", user_id)
            return
        if response.status_code != 204 and _error_code(response) not in _OVER:
            logger.error("The link of user %s may still work: %s", user_id, _error_code(response))

    def _account(self, user_id: UUID) -> Account | None:
        try:
            response = self._send("GET", f"/admin/users/{user_id}")
            if response.status_code == 404:
                return None  # the account was deleted
            with _expecting_a_user(response):
                user = response.json()
                return Account(str(user["email"]), pending=_is_pending(user)) if user["email"] else None
        except IdentityUnavailable:
            return None

    def _send(self, method: str, path: str, **options: Any) -> httpx2.Response:
        try:
            return self._client.request(method, path, **options)
        except httpx2.HTTPError as error:
            # Only the type: the message can hold the address, and the address can hold an email.
            logger.error("Supabase Auth did not answer: %s", type(error).__name__)
            raise IdentityUnavailable from None


def _changed(user: dict[str, Any]) -> PasswordSet:
    return PasswordSet(UUID(user["id"]), str(user["email"]))


def _is_pending(user: dict[str, Any]) -> bool:
    return not user.get("email_confirmed_at")


def _came_from_a_link(token: str) -> bool:
    """Read only after Supabase accepted the token. One from a sign-in with a password must not change that password."""
    claims = token.split(".")[1]
    methods = json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))["amr"]
    return bool(methods) and all(one["method"] in {"otp", "recovery", "invite", "magiclink"} for one in methods)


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
