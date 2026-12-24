"""The seller accounts of an organization. Every upload belongs to one."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter
from psycopg.rows import class_row
from pydantic import AfterValidator, BaseModel, Field

from app.audit import record
from app.errors import AppError
from app.requests import RequestBody, not_blank, storable
from app.sessions import CurrentMember

MAX_ACCOUNTS = 20

Marketplace = Literal["amazon_ae", "noon"]


class NewMarketplaceAccount(RequestBody):
    marketplace: Marketplace
    display_name: Annotated[str, Field(max_length=120), AfterValidator(not_blank), AfterValidator(storable)]


class MarketplaceAccount(BaseModel):
    id: UUID
    marketplace: Marketplace
    display_name: str


router = APIRouter(prefix="/v1/marketplace-accounts", tags=["marketplace accounts"])


@router.get("")
def list_accounts(member: CurrentMember) -> list[MarketplaceAccount]:
    with member.transaction() as connection, connection.cursor(row_factory=class_row(MarketplaceAccount)) as cursor:
        return cursor.execute(
            """select id, marketplace, display_name from app.marketplace_accounts
               where organization_id = %s and archived_at is null order by marketplace, display_name""",
            [member.organization_id],
        ).fetchall()


@router.post("", status_code=201)
def add_account(body: NewMarketplaceAccount, member: CurrentMember) -> MarketplaceAccount:
    with member.transaction() as connection, connection.cursor(row_factory=class_row(MarketplaceAccount)) as cursor:
        # Two requests must not both see the last free place.
        connection.execute(
            "select pg_advisory_xact_lock(hashtextextended('accounts:' || %s, 0))", [str(member.organization_id)]
        )
        count = connection.execute(
            "select count(*) from app.marketplace_accounts where organization_id = %s", [member.organization_id]
        ).fetchone()
        if count and count[0] >= MAX_ACCOUNTS:
            raise AppError(f"An organization can have at most {MAX_ACCOUNTS} marketplace accounts.", 409)
        account = cursor.execute(
            """insert into app.marketplace_accounts (organization_id, marketplace, display_name) values (%s, %s, %s)
               on conflict (organization_id, marketplace, display_name) do nothing
               returning id, marketplace, display_name""",
            [member.organization_id, body.marketplace, body.display_name],
        ).fetchone()
        if account is None:
            raise AppError("There is already an account with this name.", 409)
        record(
            connection,
            member.organization_id,
            member.user_id,
            "marketplace_account.created",
            entity=("marketplace_account", account.id),
        )
    return account
