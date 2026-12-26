"""Links to set a password: for someone who forgot theirs, and for someone who was invited.

Supabase Auth makes and checks the token. The email goes out through Resend, like every other email of the service, so
Supabase needs no mail server of its own. The token is behind the # of the link, which a browser never sends to a
server, and opening the link uses nothing up. So a mail program that looks at links in advance does no harm.

An invitation sent from the Supabase dashboard ends in an access token instead. The same address takes it.
"""

import logging
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from psycopg_pool import PoolTimeout
from pydantic import AfterValidator, BaseModel, Field, SecretStr

from app.audit import record
from app.auth import Email, Me, enter, get_identity_provider, identity_unavailable
from app.database import Database, set_context
from app.errors import AppError
from app.identity import IdentityProvider, IdentityUnavailable, PasswordLink, PasswordRefused, PasswordSet
from app.limits import DAY_SECONDS, RecentCounts
from app.mail import LINKS_PER_DAY, Mail, NotEmailed
from app.requests import RequestBody, storable
from app.sessions import COOKIE, Sessions, clear_session_cookie, get_sessions
from app.settings import Settings
from app.sign_in_limits import client_address, network_of

logger = logging.getLogger(__name__)

PER_ADDRESS = 5
PER_EMAIL = 3
TRIES_PER_ADDRESS = 10
INVITATIONS_PER_ORGANIZATION = 10
WINDOW_SECONDS = 60 * 60
SHORTEST = 12
# Supabase stores passwords with bcrypt, which reads no more than this many bytes.
MOST_BYTES = 72


class LinkRequest(RequestBody):
    email: Email


class LinkRequested(BaseModel):
    """The same whether or not there is an account."""

    requested: Literal[True] = True


def _password_length(value: SecretStr) -> SecretStr:
    text = value.get_secret_value()
    storable(text)
    if len(text) < SHORTEST:
        raise ValueError(f"needs at least {SHORTEST} characters")
    if len(text.encode()) > MOST_BYTES:
        raise ValueError(f"is longer than {MOST_BYTES} characters")
    return value


class NewPassword(RequestBody):
    token: SecretStr = Field(min_length=20, max_length=4000)  # an access token of Supabase has about 900
    password: Annotated[SecretStr, AfterValidator(_password_length)]


class PasswordSaved(BaseModel):
    """The password is saved in any case. `me` is null if the person must sign in with it themselves."""

    me: Me | None
    other_devices_signed_out: bool


class LinkLimits:
    """In memory, like the sign-in limits."""

    def __init__(self) -> None:
        self._counts = RecentCounts()

    def count_request(self, address: str, email: str) -> None:
        self._counts.take(
            {("address", network_of(address)): PER_ADDRESS, ("email", email): PER_EMAIL},
            WINDOW_SECONDS,
            "Too many requests for a link. Please try again in an hour.",
        )

    def count_try(self, address: str) -> None:
        self._counts.take(
            {("try", network_of(address)): TRIES_PER_ADDRESS},
            WINDOW_SECONDS,
            "Too many tries. Please try again in an hour.",
        )

    def count_invitation(self, organization_id: object) -> None:
        self._counts.take(
            {("organization", str(organization_id)): INVITATIONS_PER_ORGANIZATION},
            WINDOW_SECONDS,
            "Too many invitations in one hour. Please try again later.",
        )
        self.count_email()

    def count_email(self) -> None:
        """Only what really goes out, so that nobody can use up the day with addresses that have no account."""
        self._counts.take(
            {("day", "all"): LINKS_PER_DAY}, DAY_SECONDS, "Too many emails today. Please try again tomorrow."
        )


def _address_of(link: PasswordLink, settings: Settings) -> str:
    return f"{settings.app_origin}/set-password#{link.token}"


def send_invitation(mail: Mail, settings: Settings, email: str, link: PasswordLink, organization: str) -> None:
    mail.send(
        f"Invitation {link.user_id}",
        to=email,
        subject="Your invitation to LedgerPulse",
        text=(
            f"You were added to the workspace {organization} on LedgerPulse.\n\n"
            f"Choose your password here:\n{_address_of(link, settings)}\n\n"
            "The link works once and only for a short time, usually one hour. If it no longer works, open\n"
            f'{settings.app_origin} and choose "Forgot your password?" to get a new one.\n\n'
            "If you did not expect this, you can ignore it."
        ),
    )


def send_notice(mail: Mail, settings: Settings, email: str, user_id: UUID, organization: str) -> None:
    """For someone who has an account. It may be one without a password, and nobody can tell from outside."""
    mail.send(
        f"Added {user_id}",
        to=email,
        subject="You were added to a workspace on LedgerPulse",
        text=(
            f"You were added to the workspace {organization} on LedgerPulse.\n\n"
            f"Sign in here with this email address:\n{settings.app_origin}\n\n"
            'If you never chose a password, choose "Forgot your password?" there to get a link.\n\n'
            "If you did not expect this, you can ignore it."
        ),
    )


def _send_link(provider: IdentityProvider, mail: Mail, limits: LinkLimits, settings: Settings, email: str) -> None:
    """Runs after the answer, so neither its result nor its time tells whether there is an account."""
    try:
        link = provider.password_link(email)
        if link is None:
            logger.warning("A password link was asked for an address without an account")
            return
        limits.count_email()
        mail.send(
            f"Password-link {link.user_id}",
            to=email,
            subject="Set a new LedgerPulse password",
            text=(
                f"Choose a new password here:\n{_address_of(link, settings)}\n\n"
                "The link works once and only for a short time, usually one hour. Your old password stays until you\n"
                "choose a new one.\n\n"
                "If you did not ask for this, you can ignore it. Nothing changes without the link."
            ),
        )
    except IdentityUnavailable:
        logger.error("A password link was not made, because the sign-in service did not answer")
    except AppError:
        logger.error("A password link was not sent, because today's share of emails is used up")
    except NotEmailed:
        pass  # logged by the mail module


def _say_it_changed(mail: Mail, limits: LinkLimits, changed: PasswordSet) -> None:
    try:
        limits.count_email()
        mail.send(
            f"Password-changed {changed.user_id}",
            to=changed.email,
            subject="Your LedgerPulse password was changed",
            text=(
                "Your password was changed, and every device was signed out.\n\n"
                "If this was not you, reply to this email at once and ask for a new link on the sign-in page."
            ),
            reply_to=mail.owner,
        )
    except (AppError, NotEmailed):
        logger.error("Nobody was told by email that the password of user %s changed", changed.user_id)


router = APIRouter(prefix="/v1/auth", tags=["auth"])


@router.post("/password-link", status_code=202)
def request_link(
    body: LinkRequest,
    request: Request,
    tasks: BackgroundTasks,
    provider: Annotated[IdentityProvider, Depends(get_identity_provider)],
) -> LinkRequested:
    limits: LinkLimits = request.app.state.link_limits
    settings: Settings = request.app.state.settings
    limits.count_request(client_address(request, settings.client_ip_header), body.email)
    mail: Mail | None = request.app.state.mail
    if mail is None:
        logger.error("Password links cannot be sent: RESEND_API_KEY and LEADS_TO are not set")
        raise AppError("Emails cannot be sent right now, so there is no link. Please contact us.", 503)
    tasks.add_task(_send_link, provider, mail, limits, settings, body.email)
    return LinkRequested()


@router.post("/password")
def set_password(
    body: NewPassword,
    request: Request,
    response: Response,
    tasks: BackgroundTasks,
    provider: Annotated[IdentityProvider, Depends(get_identity_provider)],
    sessions: Annotated[Sessions, Depends(get_sessions)],
) -> PasswordSaved:
    """Signs the person out everywhere, and then in again in this browser."""
    limits: LinkLimits = request.app.state.link_limits
    limits.count_try(client_address(request, request.app.state.settings.client_ip_header))
    try:
        changed = provider.set_password(body.token.get_secret_value(), body.password)
    except IdentityUnavailable:
        raise identity_unavailable() from None
    except PasswordRefused:
        raise AppError("This password is too easy to guess. Ask for a new link and choose another one.", 422) from None
    if changed is None:
        raise AppError("This link was used already or is too old. Ask for a new one.", 410)
    mail: Mail | None = request.app.state.mail
    if mail is not None:
        tasks.add_task(_say_it_changed, mail, limits, changed)
    # The link is used up and the password is saved, so from here on a failure must not look like one of the link.
    saved = PasswordSaved(me=None, other_devices_signed_out=_end_sessions(request.app.state.database, changed))
    try:
        saved.me = enter(request, response, sessions, changed.user_id)
    except (psycopg.Error, PoolTimeout) as error:
        logger.error("User %s was not signed in with the new password: %s", changed.user_id, type(error).__name__)
        if COOKIE in request.cookies:
            clear_session_cookie(response)
    return saved


def _end_sessions(database: Database, changed: PasswordSet) -> bool:
    try:
        with database.user_transaction(changed.user_id) as connection:
            connection.execute(
                "update app.sessions set revoked_at = now() where user_id = %s and revoked_at is null",
                [changed.user_id],
            )
            organizations = connection.execute(
                "select organization_id from app.organization_members where user_id = %s and removed_at is null",
                [changed.user_id],
            ).fetchall()
            for (organization_id,) in organizations:
                set_context(connection, changed.user_id, organization_id)
                record(connection, organization_id, changed.user_id, "auth.password_changed")
    except (psycopg.Error, PoolTimeout) as error:
        logger.error("The sessions of user %s were not ended: %s", changed.user_id, type(error).__name__)
        return False
    return True
