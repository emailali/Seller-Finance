"""What a member should know or do before relying on the figures.

Every flag is worked out from saved data at the request, with the same rules as the figures that it is about, and none
is stored. A flag changes no figure.
"""

from collections.abc import Collection, Sequence
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal, get_args
from uuid import UUID

from fastapi import APIRouter, Query
from psycopg import Cursor
from psycopg.rows import dict_row
from pydantic import BaseModel

from app.analytics import Source, Sums, check_range, choose, fill, load_sources
from app.currencies import AskedCurrency, shown_currency
from app.engine import Status
from app.errors import AppError
from app.expenses import BusinessDate
from app.lifecycle import (
    MarketplaceFilter,
    OrdersOfRange,
    charged_of,
    orders_of_range,
    stage_of,
)
from app.money import Money, money_context
from app.payouts import Payout, payouts_of
from app.products import Catalog, load_catalog, missing_costs
from app.sessions import CurrentMember
from app.validation import TO_CHECK, ToCheck
from app.vat import ZERO

FlagKind = Literal[
    "statement_mismatch",
    "bank_mismatch",
    "quarantined_lines",
    "unmapped_lines",
    "decision_conflicts",
    "cannot_check",
    "vat_unknown",
    "needs_orders_export",
    "unverified_orders",
    "buyer_paid_unknown",
    "missing_cogs",
    "decided_by_hand",
    "unconfirmed_payout",
    "header_check",
    "live_checks",
]
FlagTarget = Literal["analytics", "orders", "unmatched_orders", "unverified_orders", "uploads", "payouts", "products"]
HEADER_CHECKS: tuple[ToCheck, ...] = ("noon_orders_layout", "amazon_side_layouts")  # their headers are a best guess
_ALWAYS = (date(2000, 1, 1), date(2100, 12, 31))


class Flag(BaseModel):
    kind: FlagKind
    check: ToCheck | None  # only of a header check
    status: Status
    count: int  # of statements, rows, lines, orders, products or checks
    other_count: int  # rows without a readable amount, amounts that a member typed, or orders without a product
    amount: Money | None
    names: list[str]  # statements or products that it is about, the first few
    target: FlagTarget | None  # null if nothing can be done about it in the app yet


NAMES = 3


def _flag(
    kind: FlagKind,
    status: Status,
    count: int,
    *,
    other: int = 0,
    amount: Decimal | None = None,
    names: Collection[str | None] = (),
    target: FlagTarget | None = None,
    check: ToCheck | None = None,
) -> Flag:
    shown = [name for name in dict.fromkeys(names) if name][:NAMES]
    return Flag(
        kind=kind, check=check, status=status, count=count, other_count=other, amount=amount, names=shown, target=target
    )


def statement_flags(sources: Sequence[Source]) -> list[Flag]:
    """What the statements and their checks tell."""
    sums = Sums(sources)
    counted = sums.counted
    failed = [s for s in counted if "failed" in (s.checks.statement, s.checks.payout_summary)]
    unchecked = [source for source in counted if source.checks.overall == "not_possible"]
    unknown = sum(source.unknown_lines for source in counted)
    manual = sum(source.manual_rows for source in counted)
    with money_context():
        by_hand = sum((source.manual for source in counted), ZERO)
        unmapped = -sum((source.deductions["unmapped"] for source in counted), ZERO)
        # Differences of two statements must not cancel each other out
        differences = [source.checks.difference for source in failed if source.checks.difference is not None]
        gap = sum((abs(difference) for difference in differences), ZERO) if differences else None
    flags = [
        _flag("statement_mismatch", "discrepancy", len(failed), amount=gap, names=[s.ref for s in failed],
              target="analytics"),
        _flag("quarantined_lines", "incomplete", sums.held_rows, other=sums.held_without_amount, amount=sums.held,
              names=[s.ref for s in sources if s.held_rows], target="uploads"),
        _flag("unmapped_lines", "incomplete", sum(s.unmapped_lines for s in counted), amount=unmapped,
              names=[s.ref for s in counted if s.unmapped_lines], target="analytics"),
        _flag("cannot_check", "incomplete", len(unchecked), names=[s.ref for s in unchecked], target="analytics"),
        _flag("vat_unknown", "incomplete", unknown, target="analytics"),
        _flag("decided_by_hand", "estimated", manual, other=sum(s.typed_rows for s in counted), amount=by_hand,
              target="analytics"),
    ]  # fmt: skip
    return [flag for flag in flags if flag.count]


def payout_flags(payouts: Sequence[Payout]) -> list[Flag]:
    """What the bank received, as members said. A payout that only stands on Noon's list is left out, because another
    report can hold the same money."""
    own = [payout for payout in payouts if payout.origin != "list"]
    differs = [payout for payout in own if payout.state == "differs"]
    waiting = [payout for payout in own if payout.state == "waiting"]
    with money_context():
        gap = sum((abs(one.confirmation.difference) for one in differs if one.confirmation), ZERO)
        amount = sum((payout.expected for payout in waiting), ZERO)
    flags = [
        _flag("bank_mismatch", "discrepancy", len(differs), amount=gap, names=[p.payout_ref for p in differs],
              target="payouts"),
        _flag("unconfirmed_payout", "incomplete", len(waiting), amount=amount, target="payouts"),
    ]  # fmt: skip
    return [flag for flag in flags if flag.count]


def order_flags(orders: OrdersOfRange, catalog: Catalog) -> list[Flag]:
    view = orders.view
    needs_export, unverified, blank = 0, 0, 0
    for item in orders.found:
        marketplace, _ = view.accounts[item.account_id]
        needs_export += "no_orders_export" in item.reasons
        stage, _ = stage_of(item, view.last_statement(item.account_id))
        unverified += stage == "unverified"
        charged = charged_of(item, marketplace)
        blank += marketplace == "noon" and charged is not None and charged.buyer_paid is None
    flags = [
        _flag("needs_orders_export", "incomplete", needs_export, target="unmatched_orders"),
        _flag("unverified_orders", "incomplete", unverified, target="unverified_orders"),
        _flag("buyer_paid_unknown", "incomplete", blank, target="orders"),
    ]
    found = [flag for flag in flags if flag.count]
    without_cost, unnamed = missing_costs(orders, catalog)
    if without_cost or unnamed:
        names = sorted(sku for _, sku in without_cost)
        found.append(
            _flag("missing_cogs", "incomplete", len(without_cost), other=unnamed, names=names, target="products")
        )
    return found


def check_flags(sources: Sequence[Source]) -> list[Flag]:
    """Facts about real exports that nobody has confirmed yet, if a saved report depends on them."""
    kinds = {source.kind for source in sources}
    open_checks = [code for code, reports, _ in TO_CHECK if kinds.intersection(reports)]
    flags = [
        _flag("header_check", "estimated", 1, check=code, target="uploads")
        for code in open_checks
        if code in HEADER_CHECKS
    ]
    others = sum(code not in HEADER_CHECKS for code in open_checks)
    return [*flags, _flag("live_checks", "estimated", others)] if others else flags


def _conflicts(cursor: Cursor[dict[str, Any]], organization_id: UUID, sources: Sequence[Source]) -> list[Flag]:
    row = cursor.execute(
        """select count(*) as rows from app.quarantined_lines
           where organization_id = %s and statement_id = any(%s) and reason = 'member_decision'
             and resolution is not null""",
        [organization_id, [source.id for source in sources if source.id and source.counts]],
    ).fetchone()
    rows = row["rows"] if row else 0
    return [_flag("decision_conflicts", "estimated", rows, target="analytics")] if rows else []


router = APIRouter(prefix="/v1/advisor", tags=["advisor"])


@router.get("/flags")
def list_flags(
    member: CurrentMember,
    marketplace: MarketplaceFilter = "all",
    currency: AskedCurrency = None,
    from_date: Annotated[BusinessDate | None, Query(alias="from")] = None,
    to_date: Annotated[BusinessDate | None, Query(alias="to")] = None,
) -> list[Flag]:
    """The most serious first. Without dates, about everything that is saved."""
    if (from_date is None) != (to_date is None):
        raise AppError("Send both dates, or none.", 422)
    start, end = (from_date, to_date) if from_date and to_date else _ALWAYS
    check_range(start, end)
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        shown = shown_currency(cursor, member.organization_id, currency)
        everything = load_sources(cursor, member.organization_id, marketplace, shown)
        choose(everything)
        now = [source for source in everything if start <= source.end <= end]
        fill(cursor, member.organization_id, now)
        orders = orders_of_range(cursor, member.organization_id, marketplace, shown, start, end)
        flags = [
            *statement_flags(now),
            *payout_flags(payouts_of(cursor, member.organization_id, everything, now)),
            *_conflicts(cursor, member.organization_id, now),
            *order_flags(orders, load_catalog(cursor, member.organization_id, shown)),
            *check_flags(now),
        ]
    order = get_args(FlagKind)
    return sorted(flags, key=lambda flag: order.index(flag.kind))
