"""Sessions, roles and the CSRF token.

An endpoint asks for one of these and cannot forget a check:

- CurrentSession: signed in, with a valid CSRF token if the request can change something.
- CurrentMember:  also an active member of the chosen organization. A viewer can only read.
- CurrentOwner:   also an owner.
"""

import hashlib
import hmac
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, Request, Response
from psycopg import Connection
from pydantic import SecretStr

from app.audit import record
from app.database import Database, set_context
from app.errors import AppError
from app.request_guard import SAFE_METHODS

Role = Literal["owner", "accountant", "viewer"]

# Browsers accept the __Host- prefix only with Secure, Path=/ and no Domain, so no other subdomain can set this cookie.
COOKIE = "__Host-session"
CSRF_HEADER = "X-CSRF-Token"
MAX_TOKEN_LENGTH = 100

# It says nothing about the person. Their name and email are never stored (D15), and an owner can rename it.
STARTER_NAME = "My workspace"


def _keyed_hash(secret: SecretStr, purpose: str, value: str) -> str:
    return hmac.new(secret.get_secret_value().encode(), f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class Session:
    database: Database
    id: UUID
    user_id: UUID
    organization_id: UUID | None
    role: Role | None
    csrf_token: str

    @contextmanager
    def transaction(self) -> Iterator[Connection]:
        """Sees the user's own memberships, organizations and sessions."""
        with self.database.user_transaction(self.user_id) as connection:
            yield connection


@dataclass(frozen=True)
class Member:
    """An active member of the organization that the session is working in."""

    database: Database
    session_id: UUID
    user_id: UUID
    organization_id: UUID
    role: Role

    @contextmanager
    def transaction(self) -> Iterator[Connection]:
        """Sees this organization only. The database checks the membership and the role again."""
        with self.database.tenant_transaction(self.user_id, self.organization_id) as connection:
            yield connection


class Sessions:
    def __init__(self, database: Database, session_secret: SecretStr, csrf_secret: SecretStr, hours: int) -> None:
        self._database = database
        self._session_secret = session_secret
        self._csrf_secret = csrf_secret
        self._lifetime = timedelta(hours=hours)

    def _token_hash(self, token: str) -> str:
        return _keyed_hash(self._session_secret, "session", token)

    def _csrf_token(self, token: str) -> str:
        """Signed and bound to one session. Worked out from the cookie, so a page reload can ask for it again."""
        return _keyed_hash(self._csrf_secret, "csrf", token)

    def start(self, user_id: UUID) -> tuple[str, Session]:
        """Returns the raw cookie value, which exists only in this answer, and the new session."""
        token = secrets.token_urlsafe(32)
        with self._database.user_transaction(user_id) as connection:
            organization_id = organization_to_open(connection, user_id)
            connection.execute(
                """insert into app.sessions (user_id, organization_id, token_hash, csrf_token_hash, expires_at)
                   values (%s, %s, %s, %s, now() + %s)""",
                [
                    user_id,
                    organization_id,
                    self._token_hash(token),
                    hashlib.sha256(self._csrf_token(token).encode()).hexdigest(),
                    self._lifetime,
                ],
            )
        session = self.find(token)
        if session is None:
            raise RuntimeError("A new session could not be read back")
        return token, session

    def find(self, token: str | None) -> Session | None:
        """The live session for this cookie, with the role the user has right now."""
        if not token or len(token) > MAX_TOKEN_LENGTH:
            return None
        csrf_token = self._csrf_token(token)
        with self._database.session_transaction(self._token_hash(token)) as connection:
            row = connection.execute(
                """select id, user_id, organization_id, csrf_token_hash from app.sessions
                   where token_hash = current_setting('app.session_token_hash')
                     and revoked_at is null and expires_at > now()"""
            ).fetchone()
            if row is None:
                return None
            session_id, user_id, organization_id, csrf_token_hash = row
            # They differ only if CSRF_SECRET was changed. The person signs in again.
            if not hmac.compare_digest(hashlib.sha256(csrf_token.encode()).hexdigest(), csrf_token_hash):
                return None
            role = None
            if organization_id is not None:
                set_context(connection, user_id, organization_id)
                role = connection.execute("select app.member_role()").fetchone()[0]  # type: ignore[index]
        return Session(self._database, session_id, user_id, organization_id, role, csrf_token)

    def cookie_seconds(self) -> int:
        return int(self._lifetime.total_seconds())


def organization_to_open(connection: Connection, user_id: UUID) -> UUID | None:
    """The only organization of this person, or None if they have several and must choose.

    Someone without one gets an empty one of their own, in the same transaction, so nobody is signed in with nowhere to
    go. Only people with an account get here, and accounts are by invitation. Being added to an organization makes the
    person a member at once, so whoever was invited into one finds it here and gets no second one.
    """
    for is_last_look in (False, True):
        memberships = connection.execute(
            "select organization_id from app.organization_members where user_id = %s and removed_at is null limit 2",
            [user_id],
        ).fetchall()
        if memberships:
            return memberships[0][0] if len(memberships) == 1 else None
        if not is_last_look:
            # Two sign-ins at the same moment take turns, and the second one finds what the first one made.
            connection.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"starter:{user_id}"])
    row = connection.execute("select app.create_organization(%s)", [STARTER_NAME]).fetchone()
    organization_id: UUID = row[0]  # type: ignore[index]
    set_context(connection, user_id, organization_id)
    record(connection, organization_id, user_id, "organization.created", details={"by": "first_sign_in"})
    return organization_id


def end_session(connection: Connection, session_id: UUID) -> None:
    connection.execute("update app.sessions set revoked_at = now() where id = %s and revoked_at is null", [session_id])


def get_sessions(request: Request) -> Sessions:
    sessions: Sessions | None = request.app.state.sessions
    if sessions is None:
        raise AppError("Sign-in is not set up on this server.", 503)
    return sessions


def current_session(request: Request, sessions: Annotated[Sessions, Depends(get_sessions)]) -> Session:
    session = sessions.find(request.cookies.get(COOKIE))
    if session is None:
        raise AppError("Please sign in.", 401)
    if request.method not in SAFE_METHODS:
        given = request.headers.get(CSRF_HEADER, "")
        if not hmac.compare_digest(given.encode(), session.csrf_token.encode()):
            raise AppError("Your page is out of date. Reload it and try again.", 403)
    return session


CurrentSession = Annotated[Session, Depends(current_session)]


def current_member(request: Request, session: CurrentSession) -> Member:
    if session.organization_id is None:
        raise AppError("Choose an organization first.", 409)
    if session.role is None:
        raise AppError("You no longer have access to this organization.", 403)
    if session.role == "viewer" and request.method not in SAFE_METHODS:
        raise AppError("Your role can view this but not change it.", 403)
    return Member(session.database, session.id, session.user_id, session.organization_id, session.role)


CurrentMember = Annotated[Member, Depends(current_member)]


def current_owner(member: CurrentMember) -> Member:
    if member.role != "owner":
        raise AppError("Only an owner can do this.", 403)
    return member


CurrentOwner = Annotated[Member, Depends(current_owner)]


def set_session_cookie(response: Response, token: str, seconds: int) -> None:
    response.set_cookie(COOKIE, token, max_age=seconds, path="/", secure=True, httponly=True, samesite="lax")


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
