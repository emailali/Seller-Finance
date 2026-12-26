"""Managing the members of an organization. Only an administrator creates one, with app/admin.py."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from psycopg.errors import CheckViolation
from pydantic import BaseModel

from app.audit import record
from app.auth import Email, get_identity_provider, identity_unavailable
from app.errors import AppError
from app.identity import IdentityProvider, IdentityUnavailable, PasswordLink
from app.mail import Mail, NotEmailed
from app.passwords import LinkLimits, send_invitation
from app.requests import RequestBody
from app.sessions import CurrentMember, CurrentOwner, Role


class NewMember(RequestBody):
    email: Email
    role: Role


class MemberOut(BaseModel):
    user_id: UUID
    email: str | None  # null if it cannot be read right now, or if the account was deleted
    role: Role
    added_at: datetime


class AddedMember(MemberOut):
    """`invitation` is null for someone who had an account already. They can sign in at once."""

    invitation: Literal["sent", "not_sent"] | None = None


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
    emails = provider.emails([user_id for user_id, _, _ in rows])
    return [
        MemberOut(user_id=user_id, email=emails.get(user_id), role=role, added_at=added_at)
        for user_id, role, added_at in rows
    ]


@router.post("/members", status_code=201)
def add_member(
    body: NewMember,
    request: Request,
    owner: CurrentOwner,
    provider: Annotated[IdentityProvider, Depends(get_identity_provider)],
) -> AddedMember:
    """Someone without an account gets one, and an email to choose a password. Someone who was removed can come back."""
    mail: Mail | None = request.app.state.mail
    link: PasswordLink | None = None
    try:
        identity = provider.find_user(body.email)
        if identity is None:
            if mail is None:
                raise AppError(
                    "No account has this email yet. Contact us to set one up, then add the person again.", 404
                )
            limits: LinkLimits = request.app.state.link_limits
            limits.count_invitation(owner.organization_id)
            link = provider.invite(body.email)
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
    added = AddedMember(user_id=user_id, email=body.email, role=body.role, added_at=row[0])
    if mail is not None and link is not None:
        try:
            send_invitation(mail, request.app.state.settings, body.email, link, name[0] if name else "")
            added.invitation = "sent"
        except NotEmailed:  # the person is a member, and can ask for a link on the sign-in page
            added.invitation = "not_sent"
    return added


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
