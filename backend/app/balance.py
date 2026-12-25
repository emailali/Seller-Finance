"""Test Family 1: did we account for every dirham that the marketplace reported?

`check` compares a statement with the totals that the marketplace states. `check_saved` runs inside Confirm, and stops
the save if the database does not hold exactly what the person was shown. The tolerance is zero. A passed check says
nothing about profit.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from psycopg import Connection

from app.money import money_context, to_money
from app.validation import Book

Balance = Literal["passed", "failed", "not_possible"]
ZERO = Decimal(0)


@dataclass(frozen=True)
class Totals:
    """A statement as it is saved, and the totals that others state for it. None if nobody states one."""

    converted: Decimal
    held: Decimal = ZERO
    stated: Decimal | None = None  # by the statement itself
    payout_summary: Decimal | None = None  # by the marketplace's list of payouts
    bank: Decimal | None = None  # as a member confirmed it


@dataclass(frozen=True)
class Checks:
    statement: Balance
    payout_summary: Balance
    bank: Balance
    difference: Decimal | None  # to the statement, or else to the payout summary

    @property
    def overall(self) -> Balance:
        return worst((self.statement, self.payout_summary, self.bank))


def worst(balances: Iterable[Balance]) -> Balance:
    """One failure is a failure. One comparison that passed is enough if nothing else could be compared."""
    found = set(balances)
    return "failed" if "failed" in found else "passed" if "passed" in found else "not_possible"


def _compare(ours: Decimal, theirs: Decimal | None) -> Balance:
    return "not_possible" if theirs is None else "passed" if ours == theirs else "failed"


def check(totals: Totals) -> Checks:
    """Held rows count here, so that holding a row never hides a gap and never makes one."""
    with money_context():
        read = totals.converted + totals.held
        stated = totals.payout_summary if totals.stated is None else totals.stated
        return Checks(
            statement=_compare(read, totals.stated),
            payout_summary=_compare(read, totals.payout_summary),
            bank="not_possible"
            if totals.bank is None
            else _compare(to_money(read if stated is None else stated), totals.bank),
            difference=None if stated is None else read - stated,
        )


class NotSavedAsShown(Exception):
    """A bug. Raising it rolls the whole save back."""


def check_saved(connection: Connection, organization_id: UUID, upload_id: UUID, book: Book) -> dict[str, str]:
    """Reads back what this transaction wrote."""

    def one(query: str) -> tuple[Any, ...]:
        row = connection.execute(query, [organization_id, upload_id]).fetchone()
        assert row
        return tuple(row)

    source = "join app.upload_files f on f.organization_id = t.organization_id and f.id = t.upload_file_id"
    where = "where t.organization_id = %s and f.upload_batch_id = %s"
    lines = connection.execute(
        f"select line_type, count(*), sum(amount_inc_vat) from app.statement_lines t {source} {where} group by 1",
        [organization_id, upload_id],
    ).fetchall()
    held = one(f"select count(*), coalesce(sum(amount), 0) from app.quarantined_lines t {source} {where}")
    orders = one(f"select count(*), coalesce(sum(amount_inc_vat), 0) from app.order_lines t {source} {where}")
    sides = one(
        f"""select count(*), coalesce(sum(amount), 0), coalesce(sum(vat_amount), 0)
            from app.side_records t {source} {where}"""
    )
    vat = one(
        f"""select count(*) from app.statement_lines t {source} {where}
              and amount_ex_vat + vat_amount is distinct from amount_inc_vat and amount_ex_vat is not null"""
    )
    shown = book.exact()
    outcomes = {
        "line_completeness": shown.rows_read == shown.converted + shown.ignored + shown.held[0],
        "lines_saved_as_shown": {kind: (count, total) for kind, count, total in lines} == shown.lines,
        "held_rows_saved_as_shown": held == shown.held,
        "orders_saved_as_shown": orders == shown.orders,
        "side_records_saved_as_shown": sides == shown.sides,
        "vat_arithmetic": vat == (0,),
    }
    if failed := [name for name, passed in outcomes.items() if not passed]:
        raise NotSavedAsShown(", ".join(failed))
    return dict.fromkeys(outcomes, "passed")
