"""Off-platform expenses: list, create, update, delete, restore and reverse.

The database writes the history and refuses anything that breaks a rule, whatever this file does. The checks here come
first so that the person gets a readable answer.
"""

import hashlib
import json
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Query, Response
from psycopg import Cursor
from psycopg.rows import dict_row
from pydantic import AfterValidator, BaseModel, BeforeValidator, Field

from app.currencies import AskedCurrency, CurrencyCode, shown_currency
from app.errors import AppError
from app.money import Money, MoneyInput, format_money
from app.requests import RequestBody, not_blank, storable
from app.sessions import CurrentMember

IDEMPOTENCY_HEADER = "Idempotency-Key"

Category = Literal[
    "Rent",
    "Salaries",
    "Marketing",
    "Packaging",
    "Shipping outside marketplace",
    "Utilities",
    "Software",
    "Professional services",
    "Other",
]
IdempotencyKey = Annotated[
    str, Header(alias=IDEMPOTENCY_HEADER, min_length=8, max_length=200, pattern=r"^[A-Za-z0-9_.:-]+$")
]
Treatment = Literal["operating", "excluded_inventory"]

_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _iso_date(value: object) -> object:
    # Without this, Pydantic would also read a number as a date, counting from 1970.
    if not isinstance(value, str) or not _ISO_DATE.fullmatch(value):
        raise ValueError("must be a date such as 2026-12-31")
    return value


BusinessDate = Annotated[date, BeforeValidator(_iso_date)]


def _above_zero(value: Decimal) -> Decimal:
    if value <= 0:
        raise ValueError("must be above zero. Use Reverse to cancel an entry")
    return value


def not_negative(value: Decimal) -> Decimal:
    if value < 0:
        raise ValueError("must not be negative")
    return value


class ExpenseFields(RequestBody):
    """What a person can enter. `date` is a UAE business date, and a future one means scheduled."""

    amount: Annotated[MoneyInput, AfterValidator(_above_zero)]
    description: Annotated[str, Field(max_length=200), AfterValidator(storable), AfterValidator(not_blank)]
    date: BusinessDate
    category: Category
    note: Annotated[str, Field(max_length=500), AfterValidator(storable)] = ""
    vat_amount: Annotated[MoneyInput, AfterValidator(not_negative)] | None = None


class NewExpense(ExpenseFields):
    currency: CurrencyCode  # no default either
    treatment: Treatment  # no default, so it is never guessed


class ChangedExpense(ExpenseFields):
    """`treatment`, `vat_amount`, `note` and `currency` keep their saved value when they are left out."""

    version: int = Field(strict=True, ge=1, le=2**31 - 2)
    treatment: Treatment | None = None
    currency: CurrencyCode | None = None


class Reversal(RequestBody):
    """`date` is today in the UAE when it is left out. The reversal of a scheduled entry always takes its date."""

    date: BusinessDate | None = None


class Expense(BaseModel):
    id: UUID
    amount: Money
    currency: str
    vat_amount: Money | None
    description: str
    date: date
    category: Category
    note: str
    treatment: Treatment
    reversal_of: UUID | None
    is_scheduled: bool
    version: int
    created_at: datetime
    is_sample: Literal[False] = False


class ExpenseTotals(BaseModel):
    """Actual totals follow the dates that were asked for. Upcoming totals never do, and are in no actual total."""

    actual_operating_total: Money
    actual_excluded_inventory_total: Money
    upcoming_operating_total: Money
    upcoming_excluded_inventory_total: Money


class ExpenseList(BaseModel):
    currency: str  # of every entry and total here
    expenses: list[Expense]
    totals: ExpenseTotals


_COLUMNS = """id, amount, currency, vat_amount, description, expense_date as date, category, note, treatment, reversal_of,
              expense_date > app.uae_today() as is_scheduled, version, created_at"""


def _expense(row: dict[str, Any]) -> Expense:
    fields = {name: row[name] for name in row if name in Expense.model_fields}
    return Expense(**fields | {"created_at": row["created_at"].astimezone(UTC)})


def _check_vat(amount: Decimal, vat_amount: Decimal | None) -> None:
    if vat_amount is not None and vat_amount > amount:
        raise AppError("The VAT amount must not be more than the amount.", 422)


def hash_of(content: dict[str, str | None]) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def _create_hash(body: NewExpense) -> str:
    """The same for the same meaning, so "100" and "100.00" match."""
    content = {
        "operation": "expense.create",
        "amount": format_money(body.amount),
        "currency": body.currency,
        "vat_amount": None if body.vat_amount is None else format_money(body.vat_amount),
        "description": body.description,
        "date": body.date.isoformat(),
        "category": body.category,
        "note": body.note,
        "treatment": body.treatment,
    }
    return hash_of(content)


router = APIRouter(prefix="/v1/expenses", tags=["expenses"])


@router.get("")
def list_expenses(
    member: CurrentMember,
    from_date: Annotated[BusinessDate | None, Query(alias="from")] = None,
    to_date: Annotated[BusinessDate | None, Query(alias="to")] = None,
    currency: AskedCurrency = None,
) -> ExpenseList:
    """Every live entry in one currency, newest first. `from` and `to` are inclusive and narrow the actual totals, not the list."""
    if from_date and to_date and from_date > to_date:
        raise AppError("The first date must not be after the last date.", 422)
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        # The totals come from the same statement as the rows, so a save in between cannot make them disagree.
        # They are worked out before any future LIMIT, so they stay right when the list is paged.
        shown = shown_currency(cursor, member.organization_id, currency)
        rows = cursor.execute(
            """select id, amount, currency, vat_amount, description, expense_date as date, category, note, treatment,
                      reversal_of, is_scheduled, version, created_at,
                      sum(amount) filter (where treatment = 'operating' and is_actual)
                        over () as actual_operating_total,
                      sum(amount) filter (where treatment = 'excluded_inventory' and is_actual)
                        over () as actual_excluded_inventory_total,
                      sum(amount) filter (where treatment = 'operating' and is_scheduled)
                        over () as upcoming_operating_total,
                      sum(amount) filter (where treatment = 'excluded_inventory' and is_scheduled)
                        over () as upcoming_excluded_inventory_total
               from app.live_expenses
               cross join lateral (
                 select not is_scheduled
                        and expense_date >= coalesce(%s, '-infinity'::date)
                        and expense_date <= coalesce(%s, 'infinity'::date) as is_actual
               ) as asked
               where organization_id = %s and currency = %s
               order by created_at desc, id""",
            [from_date, to_date, member.organization_id, shown],
        ).fetchall()
    first = rows[0] if rows else {}
    totals = ExpenseTotals(**{name: first.get(name) or Decimal(0) for name in ExpenseTotals.model_fields})
    return ExpenseList(
        currency=shown,
        expenses=[_expense(row) for row in rows],
        totals=totals,
    )


@router.post("", status_code=201, responses={200: {"model": Expense, "description": "Already saved by this key"}})
def create_expense(
    body: NewExpense,
    member: CurrentMember,
    response: Response,
    idempotency_key: IdempotencyKey,
) -> Expense:
    """Use one key for each entry the person makes, and send it again on every retry."""
    _check_vat(body.amount, body.vat_amount)
    request_hash = _create_hash(body)
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        # A second request with the same key waits here until the first one is saved, and then inserts nothing.
        row = cursor.execute(
            f"""insert into app.expenses
                  (organization_id, amount, vat_amount, description, expense_date, category, note, treatment,
                   currency, idempotency_key, request_hash)
                values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                on conflict (organization_id, idempotency_key) do nothing
                returning {_COLUMNS}""",
            [
                member.organization_id,
                body.amount,
                body.vat_amount,
                body.description,
                body.date,
                body.category,
                body.note,
                body.treatment,
                body.currency,
                idempotency_key,
                request_hash,
            ],
        ).fetchone()
        if row is not None:
            return _expense(row)

        saved = _saved_by_key(cursor, member.organization_id, idempotency_key, request_hash)
    if saved is None:
        raise RuntimeError("An idempotency key is taken but its expense cannot be read")
    response.status_code = 200
    return saved


@router.put("/{expense_id}")
def update_expense(expense_id: UUID, body: ChangedExpense, member: CurrentMember) -> Expense:
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        saved = _lock(cursor, member.organization_id, expense_id)
        if saved["deleted_at"] is not None:
            raise _not_found()
        if saved["reversal_of"] is not None:
            raise AppError("This entry reverses another one, so it cannot be edited.", 409)
        if _has_live_reversal(cursor, member.organization_id, expense_id):
            raise AppError("This entry has been reversed, so it cannot be edited. Delete the reversal first.", 409)
        if saved["version"] != body.version:
            raise AppError("Someone else changed this entry. Reload the list and try again.", 409)

        given = body.model_fields_set
        treatment = body.treatment or saved["treatment"]
        vat_amount = body.vat_amount if "vat_amount" in given else saved["vat_amount"]
        note = body.note if "note" in given else saved["note"]
        _check_vat(body.amount, vat_amount)
        row = cursor.execute(
            f"""update app.expenses
                set version = version + 1, amount = %s, vat_amount = %s, description = %s, expense_date = %s,
                    category = %s, note = %s, treatment = %s, currency = %s
                where organization_id = %s and id = %s and version = %s
                returning {_COLUMNS}""",
            [
                body.amount,
                vat_amount,
                body.description,
                body.date,
                body.category,
                note,
                treatment,
                body.currency or saved["currency"],
                member.organization_id,
                expense_id,
                body.version,
            ],
        ).fetchone()
    if row is None:
        raise RuntimeError("A locked expense could not be updated")
    return _expense(row)


@router.delete("/{expense_id}", status_code=204)
def delete_expense(expense_id: UUID, member: CurrentMember) -> None:
    """Hides the entry and keeps it. Deleting it again changes nothing, so a retry after a lost reply is safe."""
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        saved = _lock(cursor, member.organization_id, expense_id)
        if saved["deleted_at"] is not None:
            return
        if _has_live_reversal(cursor, member.organization_id, expense_id):
            raise AppError("This entry has been reversed, so it cannot be deleted. Delete the reversal first.", 409)
        # The database sets deleted_by, and the exact time.
        cursor.execute(
            """update app.expenses set version = version + 1, deleted_at = now()
               where organization_id = %s and id = %s""",
            [member.organization_id, expense_id],
        )


@router.post("/{expense_id}/restore")
def restore_expense(expense_id: UUID, member: CurrentMember) -> Expense:
    """Brings back a deleted entry as it was. An entry that is not deleted is returned unchanged."""
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        saved = _lock(cursor, member.organization_id, expense_id)
        if saved["deleted_at"] is not None:
            if saved["reversal_of"] is not None:
                _check_reversal_still_fits(cursor, member.organization_id, saved)
            cursor.execute(
                """update app.expenses set version = version + 1, deleted_at = null
                   where organization_id = %s and id = %s""",
                [member.organization_id, expense_id],
            )
            saved = _lock(cursor, member.organization_id, expense_id)
    return _expense(saved)


@router.post(
    "/{expense_id}/reverse",
    status_code=201,
    responses={200: {"model": Expense, "description": "Already saved by this key"}},
)
def reverse_expense(
    expense_id: UUID,
    member: CurrentMember,
    response: Response,
    idempotency_key: IdempotencyKey,
    body: Reversal | None = None,
) -> Expense:
    """Adds an entry that cancels this one. Use one key for each reversal, and send it again on every retry."""
    asked_date = body.date if body else None
    request_hash = hash_of(
        {
            "operation": "expense.reverse",
            "reversal_of": str(expense_id),
            "date": asked_date.isoformat() if asked_date else None,
        }
    )
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        original = _lock(cursor, member.organization_id, expense_id)
        # Before the other checks, because after a first success this entry is already reversed.
        saved = _saved_by_key(cursor, member.organization_id, idempotency_key, request_hash)
        if saved is not None:
            response.status_code = 200
            return saved
        if original["deleted_at"] is not None:
            raise _not_found()
        if original["reversal_of"] is not None:
            raise AppError("This entry reverses another one, so it cannot be reversed. Delete it instead.", 409)
        if _has_live_reversal(cursor, member.organization_id, expense_id):
            raise AppError("This entry has already been reversed.", 409)

        reversal_date = original["date"] if original["is_scheduled"] else asked_date or original["today"]
        if not _reversal_date_fits(reversal_date, original):
            raise AppError("The date of the reversal must be from the date of the entry up to today.", 422)
        row = cursor.execute(
            f"""insert into app.expenses
                  (organization_id, amount, vat_amount, description, expense_date, category, treatment, currency, reversal_of,
                   idempotency_key, request_hash)
                select organization_id, -amount, -vat_amount, description, %s, category, treatment, currency, id, %s, %s
                from app.expenses
                where organization_id = %s and id = %s
                on conflict (organization_id, idempotency_key) do nothing
                returning {_COLUMNS}""",
            [reversal_date, idempotency_key, request_hash, member.organization_id, expense_id],
        ).fetchone()
    if row is None:
        # The lock on the entry rules out a second reversal, so the key was taken by a different request just now.
        raise _other_details()
    return _expense(row)


def _not_found() -> AppError:
    # The same answer for a deleted entry, an unknown one and one of another organization.
    return AppError("This entry was not found. It may have been deleted.", 404)


def _other_details() -> AppError:
    return AppError("This entry was already saved with different details. Reload the list before you try again.", 409)


def _saved_by_key(
    cursor: Cursor[dict[str, Any]], organization_id: UUID, idempotency_key: str, request_hash: str
) -> Expense | None:
    """The entry that an earlier request with this key saved, as it is now."""
    saved = cursor.execute(
        f"""select {_COLUMNS}, request_hash, deleted_at from app.expenses
            where organization_id = %s and idempotency_key = %s""",
        [organization_id, idempotency_key],
    ).fetchone()
    if saved is None:
        return None
    if saved["request_hash"] != request_hash:
        raise _other_details()
    if saved["deleted_at"] is not None:
        raise AppError("This entry was already saved and has since been deleted.", 409)
    return _expense(saved)


def _lock(cursor: Cursor[dict[str, Any]], organization_id: UUID, expense_id: UUID) -> dict[str, Any]:
    """Locks an entry, deleted or not, so that nobody can change or reverse it until this transaction ends.

    To lock a reversal and its original, lock the reversal first. The database does the same, so nothing deadlocks.
    """
    saved = cursor.execute(
        f"""select {_COLUMNS}, deleted_at, app.uae_today() as today from app.expenses
            where organization_id = %s and id = %s
            for update""",
        [organization_id, expense_id],
    ).fetchone()
    if saved is None:
        raise _not_found()
    return saved


def _has_live_reversal(cursor: Cursor[dict[str, Any]], organization_id: UUID, expense_id: UUID) -> bool:
    """Ask this after `_lock` and not in the same statement, or it misses a reversal saved while the lock waited."""
    found = cursor.execute(
        "select from app.expenses where organization_id = %s and reversal_of = %s and deleted_at is null",
        [organization_id, expense_id],
    ).fetchone()
    return found is not None


def _reversal_date_fits(reversal_date: date, original: dict[str, Any]) -> bool:
    """A scheduled entry and its reversal share a date, so both stay out of the actuals until then."""
    if original["is_scheduled"]:
        return bool(reversal_date == original["date"])
    return bool(original["date"] <= reversal_date <= original["today"])


def _check_reversal_still_fits(cursor: Cursor[dict[str, Any]], organization_id: UUID, reversal: dict[str, Any]) -> None:
    """The original was unlocked while its reversal was deleted, so anything may have happened to it."""
    original = _lock(cursor, organization_id, reversal["reversal_of"])
    if original["deleted_at"] is not None:
        raise AppError("The entry that this one reverses is deleted. Restore that entry first.", 409)
    if _has_live_reversal(cursor, organization_id, original["id"]):
        raise AppError("The original entry already has another reversal.", 409)
    cancels = (
        reversal["amount"] == -original["amount"]
        and reversal["currency"] == original["currency"]
        and (reversal["vat_amount"] is None) == (original["vat_amount"] is None)
        and (reversal["vat_amount"] or 0) == -(original["vat_amount"] or 0)
        and reversal["category"] == original["category"]
        and reversal["treatment"] == original["treatment"]
        and _reversal_date_fits(reversal["date"], original)
    )
    if not cancels:
        raise AppError("The original entry has changed since, so this reversal no longer fits. Reverse it again.", 409)
