"""Payouts and what the bank received.

One deposit has one number on every report. It is worked out from the same statements as the Analytics page, and a
member says what arrived at the bank. Nothing is read from a bank. A confirmation belongs to the account and the
number, so it survives a rebuild of the statement, and it is taken back and never edited or deleted.
"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response
from psycopg import Cursor
from psycopg.rows import dict_row
from pydantic import AfterValidator, BaseModel, Field

from app.analytics import Range, Source, Sums, check_range, choose, fill, load_sources, payout_number
from app.audit import record
from app.balance import Balance, worst
from app.currencies import AskedCurrency, CurrencyCode, of_currency, shown_currency
from app.errors import AppError
from app.expenses import BusinessDate, not_negative
from app.lifecycle import MarketplaceFilter
from app.lines import SideState
from app.marketplace_accounts import Marketplace
from app.money import Money, MoneyInput, money_context, to_money
from app.requests import RequestBody, not_blank, storable
from app.sessions import CurrentMember
from app.vat import ZERO

MAX_PLANNED = 100

# statement: a saved statement. list: only on Noon's list of payouts. export: a row of a transactions export
Origin = Literal["statement", "list", "export"]
# Where the expected amount is from. worked_out: no report states a total, so it is the sum of the rows
ExpectedFrom = Literal["statement", "account_statement", "list", "worked_out", "export"]
PayoutState = Literal["confirmed", "differs", "waiting", "no_deposit_due"]


class Confirmation(BaseModel):
    bank_amount: Money
    received_on: date
    confirmed_at: datetime
    difference: Money  # to what is expected now, which a newer import can have changed


class TakenBack(BaseModel):
    bank_amount: Money
    received_on: date
    confirmed_at: datetime
    taken_back_at: datetime


class Payout(BaseModel):
    account_id: UUID
    account: str
    marketplace: Marketplace
    payout_ref: str
    origin: Origin
    upload_id: UUID
    period_start: date | None
    ended_on: date
    paid_on: date | None  # as the report states it
    net_payout: Money | None  # the sum of the rows. Null if no statement is saved
    stated: Money | None  # by the statement
    listed: Money | None  # by Noon's list of payouts
    expected: Money
    expected_from: ExpectedFrom
    report_check: Balance  # the rows against the stated and the listed total
    report_difference: Money | None
    held_rows: int
    held_amount: Money
    reserve_held: Money
    reserve_released: Money
    state: PayoutState
    confirmation: Confirmation | None
    taken_back: list[TakenBack]  # newest first


class PayoutTotals(BaseModel):
    """Payouts that only stand on Noon's list are apart, because another report can hold the same money."""

    expected: Money
    payouts: int
    confirmed: int
    received: Money | None  # null if nothing was confirmed
    difference: Money | None  # received, less what was expected for the same payouts
    waiting: int
    waiting_amount: Money
    listed_only: int
    listed_only_amount: Money
    reserve_held: Money
    reserve_released: Money


class Planned(BaseModel):
    """A row of a reserve or payout schedule. It repeats what statements say, so it is in no total."""

    account: str
    marketplace: Marketplace
    kind: Literal["reserve", "payout"]
    state: SideState
    status_text: str | None
    record_ref: str | None
    happened_on: date
    amount: Money | None


class Payouts(BaseModel):
    period: Range
    marketplace: MarketplaceFilter
    currency: str  # of every amount here
    totals: PayoutTotals
    payouts: list[Payout]  # newest first
    planned: list[Planned]
    planned_total: int
    latest_statement_on: date | None


Ref = Annotated[str, Field(min_length=1, max_length=64), AfterValidator(storable), AfterValidator(not_blank)]


class PayoutName(RequestBody):
    account_id: UUID
    payout_ref: Ref
    currency: CurrencyCode  # that the person saw


class NewConfirmation(PayoutName):
    bank_amount: Annotated[MoneyInput, AfterValidator(not_negative)]
    received_on: BusinessDate
    expected: MoneyInput  # what the person saw. If a newer import changed it, they look again first


type Key = tuple[UUID, str]


def _confirmations(
    cursor: Cursor[dict[str, Any]], organization_id: UUID, currency: str
) -> dict[Key, list[dict[str, Any]]]:
    found: defaultdict[Key, list[dict[str, Any]]] = defaultdict(list)
    for row in cursor.execute(
        """select marketplace_account_id, payout_ref, bank_amount, received_on, created_at, voided_at
           from app.payout_confirmations where organization_id = %s and currency = %s
           order by created_at desc, id""",
        [organization_id, currency],
    ):
        found[row["marketplace_account_id"], row["payout_ref"]].append(row)
    return found


def _stated_rows(cursor: Cursor[dict[str, Any]], organization_id: UUID) -> dict[UUID, list[dict[str, Any]]]:
    found: defaultdict[UUID, list[dict[str, Any]]] = defaultdict(list)
    for row in cursor.execute(
        """select p.id, p.statement_id, p.payout_ref, p.amount, p.paid_on from app.payouts p
           join app.statements s on s.organization_id = p.organization_id and s.id = p.statement_id
           where p.organization_id = %s and s.superseded_at is null order by p.payout_ref""",
        [organization_id],
    ):
        found[row["statement_id"]].append(row)
    return found


def _state(expected: Decimal, live: dict[str, Any] | None) -> PayoutState:
    if live is None:
        return "waiting" if expected > 0 else "no_deposit_due"
    return "confirmed" if live["bank_amount"] == expected else "differs"


def _payout(
    source: Source, ref: str, origin: Origin, expected: tuple[Decimal, ExpectedFrom], paid_on: date | None,
    said: Sequence[dict[str, Any]],
) -> Payout:  # fmt: skip
    amount, expected_from = expected
    live = next((row for row in said if row["voided_at"] is None), None)
    of_statement = origin == "statement"
    with money_context():
        confirmation = None if live is None else Confirmation(
            bank_amount=live["bank_amount"], received_on=live["received_on"],
            confirmed_at=live["created_at"].astimezone(UTC), difference=live["bank_amount"] - amount,
        )  # fmt: skip
    return Payout(
        account_id=source.account_id,
        account=source.account,
        marketplace=source.marketplace,
        payout_ref=ref,
        origin=origin,
        upload_id=source.upload_id,
        period_start=source.start,
        ended_on=source.end,
        paid_on=paid_on,
        net_payout=source.net if of_statement else None,
        stated=source.stated if of_statement else None,
        listed=source.listed_payout if of_statement else amount if origin == "list" else None,
        expected=amount,
        expected_from=expected_from,
        report_check=worst((source.checks.statement, source.checks.payout_summary)) if of_statement else "not_possible",
        report_difference=source.checks.difference if of_statement else None,
        held_rows=source.held_rows if of_statement else 0,
        held_amount=source.held if of_statement else ZERO,
        reserve_held=source.deductions["reserve_held"] if of_statement else ZERO,
        reserve_released=ZERO - source.deductions["reserve_released"] if of_statement else ZERO,
        state=_state(amount, live),
        confirmation=confirmation,
        taken_back=[
            TakenBack(
                bank_amount=row["bank_amount"], received_on=row["received_on"],
                confirmed_at=row["created_at"].astimezone(UTC), taken_back_at=row["voided_at"].astimezone(UTC),
            )
            for row in said
            if row["voided_at"]
        ],
    )  # fmt: skip


def _list(
    sources: Sequence[Source],
    everything: Sequence[Source],
    stated: dict[UUID, list[dict[str, Any]]],
    said: dict[Key, list[dict[str, Any]]],
) -> list[Payout]:
    """`sources` are filled. `everything` tells which payouts of a list have a statement, in any range."""
    listed_on = {
        (source.account_id, row["payout_ref"]): row["paid_on"]
        for source in everything
        if source.kind == "noon_payout_summary" and source.id
        for row in stated.get(source.id, [])
    }
    with_statement = {
        (source.account_id, payout_number(source.kind, source.ref))
        for source in everything
        if source.is_one_deposit and source.ref
    }
    found = []
    for source in sources:
        if not source.id or not source.ref:
            continue
        rows = stated.get(source.id, [])
        if source.is_one_deposit:
            key = (source.account_id, payout_number(source.kind, source.ref))
            origin: ExpectedFrom = (
                "account_statement"
                if source.is_stated_by_account
                else "statement"
                if source.stated is not None
                else "worked_out"
                if source.listed_payout is None
                else "list"
            )
            paid_on = next((row["paid_on"] for row in rows if row["paid_on"]), None) or listed_on.get(key)
            expected = (source.expected_at_bank, origin)
            found.append(_payout(source, key[1], "statement", expected, paid_on, said.get(key, [])))
        elif source.kind == "noon_payout_summary":
            for row in rows:
                key = (source.account_id, row["payout_ref"])
                if key not in with_statement:
                    found.append(
                        _payout(
                            source, key[1], "list", (to_money(row["amount"]), "list"), row["paid_on"], said.get(key, [])
                        )
                    )
        elif source.counts:
            for row in rows:
                key = (source.account_id, row["payout_ref"])
                # Exports print the money that leaves the balance with either sign
                expected = (to_money(abs(row["amount"])), "export")
                found.append(_payout(source, key[1], "export", expected, row["paid_on"], said.get(key, [])))
    return sorted(found, key=lambda one: (one.paid_on or one.ended_on, one.payout_ref), reverse=True)


def totals_of(payouts: Sequence[Payout], sums: Sums) -> PayoutTotals:
    own = [one for one in payouts if one.origin != "list"]
    listed = [one for one in payouts if one.origin == "list"]
    confirmed = [one.confirmation for one in own if one.confirmation]
    waiting = [one for one in own if one.state == "waiting"]
    with money_context():
        return PayoutTotals(
            expected=sum((one.expected for one in own), ZERO),
            payouts=len(own),
            confirmed=len(confirmed),
            received=sum((one.bank_amount for one in confirmed), ZERO) if confirmed else None,
            difference=sum((one.difference for one in confirmed), ZERO) if confirmed else None,
            waiting=len(waiting),
            waiting_amount=sum((one.expected for one in waiting), ZERO),
            listed_only=len(listed),
            listed_only_amount=sum((one.expected for one in listed), ZERO),
            reserve_held=sums.deductions["reserve_held"],
            reserve_released=ZERO - sums.deductions["reserve_released"],
        )


def payouts_of(
    cursor: Cursor[dict[str, Any]], organization_id: UUID, everything: Sequence[Source], filled: Sequence[Source]
) -> list[Payout]:
    """All `everything` is of one currency (see load_sources)."""
    currency = next((source.currency for source in everything if source.currency), "")
    said = _confirmations(cursor, organization_id, currency)
    return _list(filled, everything, _stated_rows(cursor, organization_id), said)


router = APIRouter(prefix="/v1/payouts", tags=["payouts"])


@router.get("")
def list_payouts(
    member: CurrentMember,
    from_date: Annotated[BusinessDate, Query(alias="from")],
    to_date: Annotated[BusinessDate, Query(alias="to")],
    marketplace: MarketplaceFilter = "all",
    currency: AskedCurrency = None,
) -> Payouts:
    """The payouts of the statements that end in the range, as on every other page."""
    check_range(from_date, to_date)
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        shown = shown_currency(cursor, member.organization_id, currency)
        everything = load_sources(cursor, member.organization_id, marketplace, shown)
        choose(everything)
        now = [source for source in everything if from_date <= source.end <= to_date]
        fill(cursor, member.organization_id, now)
        found = payouts_of(cursor, member.organization_id, everything, now)
        planned = cursor.execute(
            f"""select a.display_name as account, a.marketplace, r.kind, r.state, r.status_text,
                      coalesce(r.record_ref, r.statement_ref) as record_ref,
                      r.happened_on, r.amount, count(*) over () as total
               from app.side_records r join app.marketplace_accounts a
                 on a.organization_id = r.organization_id and a.id = r.marketplace_account_id
               where r.organization_id = %(organization)s and r.kind in ('reserve', 'payout')
                 and r.superseded_at is null and {of_currency("r")}
                 and (%(place)s = 'all' or a.marketplace = %(place)s)
                 and (r.state = 'pending' or r.happened_on between %(start)s and %(end)s)
               order by r.happened_on desc, r.id limit %(limit)s""",
            {
                "organization": member.organization_id,
                "place": marketplace,
                "currency": shown,
                "start": from_date,
                "end": to_date,
                "limit": MAX_PLANNED,
            },
        ).fetchall()
    return Payouts(
        period=Range(from_=from_date, to=to_date),
        marketplace=marketplace,
        currency=shown,
        totals=totals_of(found, Sums(now)),
        payouts=found,
        planned=[Planned(**{name: row[name] for name in Planned.model_fields}) for row in planned],
        planned_total=planned[0]["total"] if planned else 0,
        latest_statement_on=max((source.end for source in everything if source.counts), default=None),
    )


def _find(cursor: Cursor[dict[str, Any]], organization_id: UUID, name: PayoutName) -> tuple[Payout, UUID, UUID | None]:
    """The payout as it is now, with the ids of its statement and of the row that states it."""
    everything = load_sources(cursor, organization_id, "all", name.currency)
    choose(everything)
    mine = [source for source in everything if source.account_id == name.account_id and source.id]
    stated = _stated_rows(cursor, organization_id)
    near = [
        source for source in mine
        if (source.ref and source.is_one_deposit and payout_number(source.kind, source.ref) == name.payout_ref)
        or any(row["payout_ref"] == name.payout_ref for row in stated.get(source.id or UUID(int=0), []))
    ]  # fmt: skip
    fill(cursor, organization_id, near)
    found = _list(near, everything, stated, _confirmations(cursor, organization_id, name.currency))
    for payout in found:
        if payout.payout_ref == name.payout_ref:
            source = next(source for source in near if source.upload_id == payout.upload_id and _has(source, payout))
            assert source.id
            row = next((row for row in stated.get(source.id, []) if row["payout_ref"] == name.payout_ref), None)
            return payout, source.id, row["id"] if row else None
    raise AppError("This payout was not found. Reload the page.", 404)


def _has(source: Source, payout: Payout) -> bool:
    """One upload can hold several statements."""
    if payout.origin == "statement":
        return bool(source.ref) and payout_number(source.kind, source.ref or "") == payout.payout_ref
    return source.end == payout.ended_on and source.start == payout.period_start


def _lock(cursor: Cursor[dict[str, Any]], organization_id: UUID, name: PayoutName) -> None:
    """Two people who confirm the same payout wait for each other, so the second sees what the first one said."""
    cursor.execute(
        "select pg_advisory_xact_lock(hashtextextended(%s, 0))",
        [f"payout {organization_id} {name.account_id} {name.payout_ref} {name.currency}"],
    )


@router.post(
    "/confirm",
    status_code=201,
    responses={200: {"model": Payout, "description": "Already confirmed with the same amount and date"}},
)
def confirm_payout(body: NewConfirmation, member: CurrentMember, response: Response) -> Payout:
    """Saves what a member saw on their bank statement. An amount that differs is saved too, and shown as different."""
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        _lock(cursor, member.organization_id, body)
        today = cursor.execute("select app.uae_today() as today").fetchone()
        assert today
        if not date(2000, 1, 1) <= body.received_on <= today["today"]:
            raise AppError("The day of the deposit must not be in the future.", 422)
        payout, statement_id, payout_id = _find(cursor, member.organization_id, body)
        if live := payout.confirmation:
            if (live.bank_amount, live.received_on) == (body.bank_amount, body.received_on):
                response.status_code = 200
                return payout
            raise AppError("This payout is already confirmed. Take that back first, and then confirm it again.", 409)
        if payout.expected != body.expected:
            raise AppError("The amount of this payout changed. Reload the page and look at it again.", 409)
        saved = cursor.execute(
            """insert into app.payout_confirmations
                 (organization_id, marketplace_account_id, payout_ref, statement_id, payout_id, bank_amount,
                  received_on, confirmed_by, currency)
               values (%s, %s, %s, %s, %s, %s, %s, %s, %s) returning id""",
            [
                member.organization_id, body.account_id, body.payout_ref, statement_id, payout_id, body.bank_amount,
                body.received_on, member.user_id, body.currency,
            ],
        ).fetchone()  # fmt: skip
        assert saved
        record(
            connection, member.organization_id, member.user_id, "payout.confirmed",
            entity=("payout_confirmation", saved["id"]),
        )  # fmt: skip
        payout, _, _ = _find(cursor, member.organization_id, body)
    return payout


@router.post("/take-back", status_code=204)
def take_back(body: PayoutName, member: CurrentMember) -> None:
    """The earlier confirmation stays in the history. Taking back what is not confirmed changes nothing."""
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        _lock(cursor, member.organization_id, body)
        row = cursor.execute(
            """update app.payout_confirmations set voided_at = now(), voided_by = %s
               where organization_id = %s and marketplace_account_id = %s and payout_ref = %s and currency = %s
                 and voided_at is null
               returning id""",
            [member.user_id, member.organization_id, body.account_id, body.payout_ref, body.currency],
        ).fetchone()
        if row:
            record(
                connection, member.organization_id, member.user_id, "payout.confirmation_taken_back",
                entity=("payout_confirmation", row["id"]),
            )  # fmt: skip
