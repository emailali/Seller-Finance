"""The name and the members of an organization. One is created by app/admin.py, or at a first sign-in (sessions.py)."""

import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from psycopg.errors import CheckViolation
from pydantic import AfterValidator, BaseModel, Field

from app.audit import record
from app.auth import Email, get_identity_provider, identity_unavailable
from app.errors import AppError
from app.identity import IdentityProvider, IdentityUnavailable, PasswordLink
from app.mail import Mail, NotEmailed
from app.passwords import LinkLimits, send_invitation, send_notice
from app.requests import RequestBody, storable
from app.sessions import CurrentMember, CurrentOwner, Role
from app.settings import Settings


class NewMember(RequestBody):
    email: Email
    role: Role


class MemberOut(BaseModel):
    user_id: UUID
    email: str | None  # null if it cannot be read right now, or if the account was deleted
    role: Role
    added_at: datetime
    pending: bool = False  # they never opened a link to choose a password


class AddedMember(MemberOut):
    """What they got by email: "link" to choose a password, or "notice" for someone who has an account.

    Null if this server sends no emails.
    """

    invitation: Literal["link", "notice", "not_sent"] | None = None


def _one_line(value: str) -> str:
    value = " ".join(storable(value).split())
    if not value:
        raise ValueError("must not be empty")
    if re.search(r"[\x00-\x1f\x7f]", value):
        raise ValueError("has a character that cannot be saved")
    return value


class OrganizationName(RequestBody):
    name: Annotated[str, Field(max_length=120), AfterValidator(_one_line)]


router = APIRouter(prefix="/v1", tags=["organizations"])


@router.get("/members")
def list_members(
    member: CurrentMember, provider: Annotated[IdentityProvider, Depends(get_identity_provider)]
) -> list[MemberOut]:
    """The emails come from Supabase Auth each time and are never stored here."""
    with member.transaction() as connection:
        rows = connection.execute(
            """select user_id, role, created_at from app.organization_members
               where organization_id = %s and removed_at is null order by created_at, id""",
            [member.organization_id],
        ).fetchall()
    # After the transaction, so that a slow answer does not hold a database connection.
    accounts = provider.accounts([user_id for user_id, _, _ in rows])
    return [
        MemberOut(
            user_id=user_id,
            email=account.email if (account := accounts.get(user_id)) else None,
            role=role,
            added_at=added_at,
            pending=account is not None and account.pending,
        )
        for user_id, role, added_at in rows
    ]


@router.post("/members", status_code=201)
def add_member(
    body: NewMember,
    request: Request,
    owner: CurrentOwner,
    provider: Annotated[IdentityProvider, Depends(get_identity_provider)],
) -> AddedMember:
    """Someone without an account gets one. Someone who was removed can come back. Both are told by email."""
    mail: Mail | None = request.app.state.mail
    limits: LinkLimits = request.app.state.link_limits
    link: PasswordLink | None = None
    try:
        identity = provider.find_user(body.email)
        if identity is None:
            if mail is None:
                raise AppError(
                    "No account has this email yet. Contact us to set one up, then add the person again.", 404
                )
            limits.count_invitation(owner.organization_id)
            link = provider.invite(body.email)
        elif mail is not None and identity.pending:
            # Invited before, here or in the Supabase dashboard, and still without a password.
            limits.count_invitation(owner.organization_id)
            link = provider.password_link(body.email)
    except IdentityUnavailable:
        raise identity_unavailable() from None
    person = link or identity
    assert person
    user_id = person.user_id
    with owner.transaction() as connection:
        row = connection.execute(
            """insert into app.organization_members as member (organization_id, user_id, role) values (%s, %s, %s)
               on conflict (organization_id, user_id) do update set role = excluded.role, removed_at = null
               where member.removed_at is not null
               returning created_at""",
            [owner.organization_id, user_id, body.role],
        ).fetchone()
        if row is None:
            raise AppError("This person is already a member.", 409)
        record(
            connection,
            owner.organization_id,
            owner.user_id,
            "member.added",
            entity=("user", user_id),
            details={"role": body.role},
        )
        name = connection.execute(
            "select name from app.organizations where id = %s", [owner.organization_id]
        ).fetchone()
    added = AddedMember(user_id=user_id, email=body.email, role=body.role, added_at=row[0], pending=link is not None)
    if mail is None:
        return added
    settings: Settings = request.app.state.settings
    try:
        if link is not None:
            send_invitation(mail, settings, body.email, link, name[0] if name else "")
            added.invitation = "link"
        else:
            limits.count_invitation(owner.organization_id)
            send_notice(mail, settings, body.email, user_id, name[0] if name else "")
            added.invitation = "notice"
    except (NotEmailed, AppError):  # the person is a member, and can ask for a link on the sign-in page
        added.invitation = "not_sent"
    return added


@router.post("/members/{user_id}/invitation", status_code=204)
def invite_again(
    user_id: UUID,
    request: Request,
    owner: CurrentOwner,
    provider: Annotated[IdentityProvider, Depends(get_identity_provider)],
) -> None:
    """A new link for a member who has not used theirs. It goes to their own address and is never shown."""
    with owner.transaction() as connection:
        found = connection.execute(
            """select organization.name from app.organization_members as member
               join app.organizations as organization on organization.id = member.organization_id
               where member.organization_id = %s and member.user_id = %s and member.removed_at is null""",
            [owner.organization_id, user_id],
        ).fetchone()
    if found is None:
        raise AppError("This person is not a member.", 404)
    mail: Mail | None = request.app.state.mail
    if mail is None:
        raise AppError("Emails cannot be sent right now. Please contact us.", 503)
    account = provider.accounts([user_id]).get(user_id)
    if account is None:
        raise identity_unavailable()
    if not account.pending:
        raise AppError(
            'This person has used a link already. They can choose "Forgot your password?" on the sign-in page.', 409
        )
    limits: LinkLimits = request.app.state.link_limits
    limits.count_invitation(owner.organization_id)
    try:
        link = provider.password_link(account.email)
        if link is None:
            raise IdentityUnavailable
        send_invitation(mail, request.app.state.settings, account.email, link, found[0])
    except IdentityUnavailable:
        raise identity_unavailable() from None
    except NotEmailed as failure:
        raise AppError(f"The link was not sent: {failure.reason}. Please try again later.", 503) from None
    with owner.transaction() as connection:
        record(connection, owner.organization_id, owner.user_id, "member.invited_again", entity=("user", user_id))


@router.delete("/members/{user_id}", status_code=204)
def remove_member(user_id: UUID, owner: CurrentOwner) -> None:
    """Takes effect at once: the database ends the person's sessions in this organization in the same transaction."""
    try:
        with owner.transaction() as connection:
            # Recorded first, because an owner who removes themselves may not write afterwards.
            record(connection, owner.organization_id, owner.user_id, "member.removed", entity=("user", user_id))
            removed = connection.execute(
                """update app.organization_members set removed_at = now()
                   where organization_id = %s and user_id = %s and removed_at is null""",
                [owner.organization_id, user_id],
            )
            if removed.rowcount == 0:
                raise AppError("This person is not a member.", 404)
    except CheckViolation:
        raise AppError("An organization needs at least one owner. Add another owner first.", 409) from None


@router.put("/organization", status_code=204)
def rename_organization(body: OrganizationName, owner: CurrentOwner) -> None:
    """Members, invitations and exports show this name."""
    with owner.transaction() as connection:
        connection.execute("update app.organizations set name = %s where id = %s", [body.name, owner.organization_id])
        record(connection, owner.organization_id, owner.user_id, "organization.renamed")
