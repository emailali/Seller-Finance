"""Sign-in, sign-out, and the organization a session works in."""

import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import AfterValidator, BaseModel, Field, SecretStr

from app.audit import record
from app.database import set_context
from app.errors import AppError
from app.identity import IdentityProvider, IdentityUnavailable
from app.requests import RequestBody
from app.sessions import (
    COOKIE,
    CurrentSession,
    Role,
    Session,
    Sessions,
    clear_session_cookie,
    end_session,
    get_sessions,
    organization_to_open,
    set_session_cookie,
)
from app.sign_in_limits import SignInLimits, client_address

_EMAIL = re.compile(r"[^\s@<>]{1,64}@[^\s@<>]+\.[^\s@<>]+")


def _normal_email(value: str) -> str:
    value = value.strip().lower()
    if len(value) > 254 or not _EMAIL.fullmatch(value):
        raise ValueError("must be an email address")
    return value


Email = Annotated[str, AfterValidator(_normal_email)]


class Login(RequestBody):
    email: Email
    password: SecretStr = Field(min_length=1, max_length=256)


class ChosenOrganization(RequestBody):
    organization_id: UUID


class User(BaseModel):
    id: UUID


class Organization(BaseModel):
    id: UUID
    name: str
    role: Role


class Me(BaseModel):
    user: User
    organizations: list[Organization]
    active_organization_id: UUID | None
    csrf_token: str


def get_identity_provider(request: Request) -> IdentityProvider:
    provider: IdentityProvider | None = request.app.state.identity_provider
    if provider is None:
        raise AppError("Sign-in is not set up on this server.", 503)
    return provider


def identity_unavailable() -> AppError:
    return AppError("Sign-in is not available right now. Please try again in a moment.", 503)


def enter(request: Request, response: Response, sessions: Sessions, user_id: UUID) -> Me:
    """Signs a person in whose identity was just checked. The session that this browser had before ends."""
    previous = sessions.find(request.cookies.get(COOKIE))
    if previous is not None:
        with previous.transaction() as connection:
            end_session(connection, previous.id)
    token, session = sessions.start(user_id)
    if session.organization_id is not None:
        with session.database.tenant_transaction(session.user_id, session.organization_id) as connection:
            record(connection, session.organization_id, session.user_id, "auth.signed_in")
    me = describe(session)
    set_session_cookie(response, token, sessions.cookie_seconds())
    return me


def describe(session: Session) -> Me:
    with session.transaction() as connection:
        rows = connection.execute(
            """select organization.id, organization.name, member.role
               from app.organization_members as member
               join app.organizations as organization on organization.id = member.organization_id
               where member.user_id = %s and member.removed_at is null
               order by organization.name, organization.id""",
            [session.user_id],
        ).fetchall()
    organizations = [Organization(id=id_, name=name, role=role) for id_, name, role in rows]
    active = session.organization_id if any(item.id == session.organization_id for item in organizations) else None
    return Me(
        user=User(id=session.user_id),
        organizations=organizations,
        active_organization_id=active,
        csrf_token=session.csrf_token,
    )


router = APIRouter(prefix="/v1/auth", tags=["auth"])


@router.post("/login")
def login(
    body: Login,
    request: Request,
    response: Response,
    sessions: Annotated[Sessions, Depends(get_sessions)],
    provider: Annotated[IdentityProvider, Depends(get_identity_provider)],
) -> Me:
    limits: SignInLimits = request.app.state.sign_in_limits
    header: str | None = request.app.state.settings.client_ip_header
    address = client_address(request, header)
    attempt = limits.start(body.email, address)
    try:
        identity = provider.verify_password(body.email, body.password, address if header else None)
    except IdentityUnavailable:
        attempt.not_checked()
        raise identity_unavailable() from None
    if identity is None:
        raise AppError("The email or password is not correct.", 401)
    attempt.succeeded()
    return enter(request, response, sessions, identity.user_id)


@router.get("/me")
def me(session: CurrentSession) -> Me:
    return describe(session)


@router.post("/logout", status_code=204)
def logout(session: CurrentSession, response: Response) -> None:
    with session.transaction() as connection:
        end_session(connection, session.id)
    clear_session_cookie(response)


@router.post("/logout-everywhere", status_code=204)
def logout_everywhere(session: CurrentSession, response: Response) -> None:
    """Ends every session of this user, for example after a laptop was lost."""
    with session.transaction() as connection:
        connection.execute(
            "update app.sessions set revoked_at = now() where user_id = %s and revoked_at is null", [session.user_id]
        )
    clear_session_cookie(response)


@router.post("/organization")
def open_organization(
    request: Request, session: CurrentSession, sessions: Annotated[Sessions, Depends(get_sessions)]
) -> Me:
    """For someone who is signed in and has no organization left, because they were removed from their last one."""
    if session.role is None:
        with session.transaction() as connection:
            organization_id = organization_to_open(connection, session.user_id)
            if organization_id is not None:
                connection.execute(
                    "update app.sessions set organization_id = %s where id = %s", [organization_id, session.id]
                )
    return _describe_again(request, sessions)


@router.put("/organization")
def choose_organization(
    body: ChosenOrganization,
    request: Request,
    session: CurrentSession,
    sessions: Annotated[Sessions, Depends(get_sessions)],
) -> Me:
    with session.transaction() as connection:
        set_context(connection, session.user_id, body.organization_id)
        # The same answer for an organization that does not exist and for one the user is not in.
        if connection.execute("select app.member_role()").fetchone() == (None,):
            raise AppError("This organization was not found.", 404)
        connection.execute(
            "update app.sessions set organization_id = %s where id = %s", [body.organization_id, session.id]
        )
        record(connection, body.organization_id, session.user_id, "auth.organization_chosen")
    return _describe_again(request, sessions)


def _describe_again(request: Request, sessions: Sessions) -> Me:
    session = sessions.find(request.cookies.get(COOKIE))
    if session is None:
        raise AppError("Please sign in.", 401)
    return describe(session)
