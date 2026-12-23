"""Managing the members of an organization. Only an administrator creates one, with app/admin.py."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from psycopg.errors import CheckViolation
from pydantic import BaseModel

from app.audit import record
from app.auth import Email, get_identity_provider, identity_unavailable
from app.errors import AppError
from app.identity import IdentityProvider, IdentityUnavailable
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
    body: NewMember, owner: CurrentOwner, provider: Annotated[IdentityProvider, Depends(get_identity_provider)]
) -> MemberOut:
    """Adds someone who has an account. Someone who was removed can come back."""
    try:
        identity = provider.find_user(body.email)
    except IdentityUnavailable:
        raise identity_unavailable() from None
    if identity is None:
        raise AppError("No account has this email yet. Contact us to set one up, then add the person again.", 404)
    user_id = identity.user_id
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
    return MemberOut(user_id=user_id, email=body.email, role=body.role, added_at=row[0])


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
