"""The figures of the Analytics page, worked out from saved statements on every request.

A statement counts, as a whole, in the range that its period ends in. So every figure can be compared with a total that
the marketplace states, and a row without a date is still in the right place. Held rows are in no sales, fee or payout
figure. They are counted and added up next to them.
"""

import calendar
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal, get_args
from uuid import UUID

from fastapi import APIRouter, Query
from psycopg import Cursor
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from app.balance import Balance, Checks, Totals, check, worst
from app.cells import UAE, key
from app.currencies import AskedCurrency, of_currency, shown_currency
from app.engine import Evidence, Figure, SavedLine, Status, status_of
from app.errors import AppError
from app.expenses import BusinessDate
from app.lines import LineType
from app.marketplace_accounts import Marketplace
from app.money import Money, money_context, to_money
from app.reports import COST_LISTS, ORDER_REPORTS, SIDE_REPORTS, ReportType
from app.sessions import CurrentMember
from app.vat import STANDARD_RATE

ZERO = Decimal(0)
MAX_POINTS = 100  # with more end dates than this, the trend is by month
MAX_STATEMENTS = 200

DeductionKey = Literal[
    "commission",
    "fulfilment",
    "storage",
    "advertising",
    "other_fees",
    "vat_on_fees",
    "vat_withheld",
    "refunds",
    "rebates",
    "penalties",
    "adjustments",
    "shipping_credits",
    "reimbursements",
    "reserve_held",
    "reserve_released",
    "unmapped",
]
Meaning = Literal[DeductionKey, "sale", "vat_on_sales"]
Classification = Literal[Meaning, "left_out"]  # what a member can say that a held row is
FEES: tuple[DeductionKey, ...] = ("commission", "fulfilment", "storage", "advertising", "other_fees")
DEDUCTIONS: tuple[DeductionKey, ...] = get_args(DeductionKey)
LINE_TYPE_OF: dict[str, LineType] = {  # of those that can have VAT in them
    **dict.fromkeys(("sale", "rebates", "shipping_credits"), "sale"),
    "refunds": "refund",
    **dict.fromkeys(FEES, "fee"),
}


def line_type_of(marketplace: Marketplace, what: Classification) -> LineType | None:
    """How a row that a member explained counts: where the same row of a report would land. None if nowhere."""
    if what == "left_out":
        return None
    if what in ("vat_on_sales", "vat_withheld", "vat_on_fees"):
        return "vat"
    if what == "shipping_credits" and marketplace == "noon":
        return "adjustment"  # Noon pays it to the seller, and it is no part of a price
    if what in ("reserve_held", "reserve_released", "unmapped"):
        return what
    return LINE_TYPE_OF.get(what, "adjustment")


# Reports of one account that can describe the same money, the most detailed one first. Only one counts for a period.
_SAME_MONEY: tuple[ReportType, ...] = (
    "amazon_ae_settlement_v2",
    "noon_statement_detail",
    "noon_statement_report",
    "noon_transactions",
    "settlement_overview",
)

Percent = Annotated[str, Field(pattern=r"^-?\d+\.\d$", examples=["12.5"])]
NotCounted = Literal["same_money", "payout_list", "orders", "side_list", "no_statement"]


class Range(BaseModel):
    """Inclusive."""

    from_: date = Field(serialization_alias="from")
    to: date


class Amount(BaseModel):
    amount: Money
    previous: Money | None  # null if no statement ended in the earlier range
    change_percent: Percent | None
    status: Status


class Rate(BaseModel):
    percent: Percent | None  # null if there is nothing to divide by
    previous: Percent | None
    status: Status


class InvoicedVat(BaseModel):
    """VAT on fees as the tax invoices state it. Only what was uploaded, and no proof of what was paid to anyone."""

    state: Literal["no_invoice", "matches", "within_range", "differs"]
    invoices: int
    vat: Money | None  # null without an invoice
    difference: Money | None  # to the VAT on fees that the statements show. Null if that is not known in full


class Vat(BaseModel):
    """Only what the reports show. They do not tell what was paid to the tax authority."""

    on_sales: Money
    on_fees: Money
    sales_without_vat_facts: Money  # sales and refunds whose VAT is not known
    fees_without_vat_facts: Money
    lines_without_vat_facts: int
    # What the two could be at most and at least, if each unknown amount has no VAT in it or the standard rate
    on_sales_lowest: Money
    on_sales_highest: Money
    on_fees_lowest: Money
    on_fees_highest: Money
    invoiced: InvoicedVat
    withheld: Money  # VAT on sales that the marketplace kept. It says nothing about what it paid on
    status: Status


class Bank(BaseModel):
    """Only what a member confirmed. Nothing is read from a bank."""

    confirmed_statements: int
    statements: int
    amount: Money | None  # null if nothing was confirmed
    difference: Money | None  # to the payouts that the reports state for the same statements


class Held(BaseModel):
    rows: int
    rows_read: int  # converted and held
    percent: Percent | None
    previous: Percent | None
    amount: Money  # of held rows that could change a payout. In no other figure
    rows_without_amount: int
    status: Status


class ByHand(BaseModel):
    """What members decided about held rows. It is part of the figures above."""

    rows: int
    amount: Money  # what these rows add to the net payout
    typed_rows: int  # manual adjustments, whose amount a member typed because the report's could not be read
    typed_amount: Money  # in no check against a stated total
    rebuilt_statements: int  # read again from the same file, in place of an earlier import


class Figures(BaseModel):
    gross_sales: Amount  # products as printed, before discounts, refunds and fees, and without shipping
    net_payout: Amount  # everything on the statements, without held rows
    fee_drag: Rate  # fees as a share of gross sales. Refunds, adjustments and reserves are not in it
    vat: Vat
    held: Held
    by_hand: ByHand
    bank: Bank


class Point(BaseModel):
    from_: date = Field(serialization_alias="from")
    to: date
    statements: int
    gross_sales: Money
    net_payout: Money
    held_amount: Money
    held_rows: int
    converted_rows: int
    fee_drag_percent: Percent | None
    held_percent: Percent | None
    vat_on_sales: Money
    vat_on_fees: Money
    lines_without_vat_facts: int
    balance: Balance


class Deduction(BaseModel):
    key: DeductionKey
    amount: Money  # above zero lowers the payout
    percent_of_sales: Percent | None


class StatementRow(BaseModel):
    id: UUID | None  # null for rows that belong to no statement
    upload_id: UUID
    statement_ref: str | None
    marketplace: Marketplace
    account: str
    report_type: ReportType
    period_start: date | None
    ended_on: date
    is_counted: bool
    not_counted: NotCounted | None
    gross_sales: Money
    net_payout: Money
    stated_payout: Money | None
    difference: Money | None
    held_amount: Money
    held_rows: int
    converted_rows: int  # with the rows that a member decided
    manual_rows: int
    manual_amount: Money
    typed_amount: Money
    is_rebuilt: bool
    balance: Balance
    payout_list: Balance
    bank: Balance
    bank_amount: Money | None  # null if no member confirmed one
    deductions: dict[DeductionKey, Money]


class Health(BaseModel):
    """There is no connection to Amazon or Noon. This is about the files that were saved."""

    state: Literal["empty", "discrepancy", "held_rows", "cannot_check", "matched"]
    statements: int
    balances: dict[Balance, int]
    held_rows: int
    uploads_waiting: int
    last_saved_at: datetime | None


class Analytics(BaseModel):
    period: Range
    previous_period: Range
    marketplace: Literal["all", "amazon_ae", "noon"]
    currency: str  # of every amount here. Reports in another currency are not in it
    health: Health
    figures: Figures
    points: list[Point]  # one for each day on which a statement ends, or for each month
    points_are_months: bool
    deductions: list[Deduction]
    vat_on_sales_in_payout: Money  # gross sales + this - all deductions = net payout
    statements: list[StatementRow]  # newest first
    statements_total: int
    latest_statement_on: date | None  # in any range


@dataclass
class Source:
    """One statement, or the rows of an upload that belong to none."""

    id: UUID | None
    upload_id: UUID
    ref: str | None
    marketplace: Marketplace
    account_id: UUID
    account: str
    kind: ReportType
    start: date | None
    end: date
    currency: str | None = None  # two sources of different currencies are never added up
    stated: Decimal | None = None
    is_stated_by_account: bool = False  # the total is on the statement of account, and not on the statement itself
    not_counted: NotCounted | None = None
    gross: Decimal = ZERO
    net: Decimal = ZERO
    deductions: dict[DeductionKey, Decimal] = field(default_factory=lambda: dict.fromkeys(DEDUCTIONS, ZERO))
    vat_on_sales: Decimal = ZERO
    vat_on_fees: Decimal = ZERO
    vat_on_sales_lines: Decimal = ZERO  # printed on lines of their own, so not in the sales
    unknown_sales: Decimal = ZERO
    unknown_fees: Decimal = ZERO
    unknown_lines: int = 0
    unknown_sales_vat: tuple[Decimal, Decimal] = (ZERO, ZERO)  # at least and at most
    unknown_fees_vat: tuple[Decimal, Decimal] = (ZERO, ZERO)
    vat_is_estimated: bool = False
    converted_rows: int = 0
    held_rows: int = 0
    held: Decimal = ZERO
    held_without_amount: int = 0
    manual_rows: int = 0
    manual: Decimal = ZERO
    typed_rows: int = 0
    typed: Decimal = ZERO
    typed_over: Decimal = ZERO  # what the report had in rows whose amount a member corrected
    unmapped_lines: int = 0
    is_rebuilt: bool = False
    parts: list[SavedLine] = field(default_factory=list)  # the same money, for the contribution
    listed_payout: Decimal | None = None
    bank: Decimal | None = None
    checks: Checks = field(default_factory=lambda: check(Totals(ZERO)))

    @property
    def counts(self) -> bool:
        return self.not_counted is None

    @property
    def is_one_deposit(self) -> bool:
        """A transactions export covers any days, and lists each payout in a row of its own."""
        return self.counts and self.kind != "noon_transactions"

    @property
    def expected_at_bank(self) -> Decimal:
        """The same as in `check`. A bank knows no part of a fils."""
        stated = self.listed_payout if self.stated is None else self.stated
        with money_context():
            return to_money(self.net - self.typed + self.typed_over + self.held if stated is None else stated)

    def add(self, line_type: str, name: str | None, amount: Decimal, vat: Decimal | None, derived: bool) -> None:
        """A sum of lines of one kind and name."""
        self._put(meaning(self.marketplace, line_type, name, amount), amount)
        if line_type in ("sale", "refund"):
            self.vat_on_sales += vat or ZERO
        elif line_type == "fee":
            self.vat_on_fees -= vat or ZERO
        self.vat_is_estimated |= derived

    def _put(self, what: Meaning, amount: Decimal) -> None:
        self.net += amount
        if what == "sale":
            self.gross += amount
        elif what == "vat_on_sales":
            self.vat_on_sales += amount
            self.vat_on_sales_lines += amount
        else:
            self.deductions[what] -= amount
            if what == "vat_on_fees":
                self.vat_on_fees -= amount

    def add_decided(self, what: Classification, kind: str, rows: int, amount: Decimal, vat: Decimal) -> None:
        """Held rows that a member explained. Their VAT is never known. `vat` is as in add_unknown_vat."""
        self.converted_rows += rows
        self.manual_rows += rows
        if what == "left_out":
            return
        self.manual += amount
        self.unmapped_lines += rows if what == "unmapped" else 0
        if kind == "adjustment":
            self.typed_rows += rows
            self.typed += amount
        self._put(what, amount)
        if part := decided_part(self.marketplace, what, amount, vat):
            self.add_unknown_vat(part.line_type, amount, rows, vat)
            self.parts.append(part)

    def add_unknown_vat(self, line_type: str, amount: Decimal, lines: int, vat: Decimal = ZERO) -> None:
        """`vat` is what would be in it at the standard rate. All lines of one call have the same sign."""
        if line_type in ("sale", "refund"):
            self.unknown_sales += amount
            self.unknown_sales_vat = _widen(self.unknown_sales_vat, vat)
        elif line_type == "fee":
            self.unknown_fees -= amount
            self.unknown_fees_vat = _widen(self.unknown_fees_vat, -vat)
        else:
            return
        self.unknown_lines += lines


def _widen(bounds: tuple[Decimal, Decimal], vat: Decimal) -> tuple[Decimal, Decimal]:
    return bounds[0] + min(vat, ZERO), bounds[1] + max(vat, ZERO)


def decided_part(
    marketplace: Marketplace, what: Classification, amount: Decimal, possible_vat: Decimal
) -> SavedLine | None:
    """A decision of a member, for the contribution. Nobody knows the VAT in it."""
    line_type = line_type_of(marketplace, what)
    if line_type is None:
        return None
    if line_type == "vat":
        on: Literal["sales", "fees"] = "fees" if what == "vat_on_fees" else "sales"
        return SavedLine(marketplace, line_type, amount, ZERO, vat_is_on=on)
    return SavedLine(marketplace, line_type, amount, possible_vat=possible_vat)


def read_part(marketplace: Marketplace, row: dict[str, Any]) -> SavedLine:
    """A sum of alike lines from the database, for the contribution. `fill` shows the columns."""
    net = ZERO if row["line_type"] == "vat" else None if row["is_open"] else row["net"]
    return SavedLine(marketplace, row["line_type"], row["amount"], net, row["derived"], row["possible_vat"])


def meaning(marketplace: str, line_type: str, name: str | None, amount: Decimal) -> Meaning:
    """Where a saved line belongs in the figures."""
    words = key(name)
    if line_type == "vat":
        if words.startswith("marketplacefacilitator"):
            return "vat_withheld"
        # Amazon prints the VAT on sales, and Noon the VAT on its fees
        return "vat_on_sales" if marketplace == "amazon_ae" else "vat_on_fees"
    if line_type == "sale" and amount < 0 and marketplace == "amazon_ae":
        return "rebates"  # Amazon prints a discount under the name of the price that it lowers
    return _deduction(line_type, words) or "sale"


# Amazon's and Noon's names for what they pay for lost and damaged stock, and for corrections of it
_FOR_LOST_STOCK = {key(name) for name in ("WAREHOUSE_DAMAGE", "WAREHOUSE_LOST", "Lost/Found inventory fee")} | {
    key(name)
    for name in ("Damaged inventory fee", "Lost RTV fee", "Recon Adjustment fee", "Forced dispute fee adjustment")
}


def _deduction(line_type: str, words: str) -> DeductionKey | None:
    """None for the sale of a product. An amount that raises the payout is a deduction below zero."""
    if line_type == "sale":
        if words in ("shipping", "shippingcredit", "giftwrap"):
            return "shipping_credits"
        return "rebates" if words == "promotion" else None
    if line_type == "refund":
        return "refunds"
    if line_type == "adjustment":
        if words == "shippingcredit":
            return "shipping_credits"
        if "reimburs" in words or words in _FOR_LOST_STOCK:
            return "reimbursements"
        return "penalties" if "penalt" in words else "adjustments"
    if line_type == "unmapped":
        return "unmapped"
    if line_type == "reserve_held":
        return "reserve_held"
    if line_type == "reserve_released":
        return "reserve_released"
    if "commission" in words or "referral" in words:
        return "commission"
    if "storage" in words:
        return "storage"
    if "advertising" in words or words == "transactiontotalamount":  # Amazon's name for its advertising bill
        return "advertising"
    if any(word in words for word in ("fulfil", "fba", "shipping", "outbound", "weighthandling")):
        return "fulfilment"
    return "other_fees"


# Without the database


def previous_range(start: date, end: date) -> tuple[date, date]:
    """The month before for a month or its first days, and otherwise the same number of days just before."""
    if start.day == 1 and (start.year, start.month) == (end.year, end.month):
        last = start - timedelta(days=1)
        is_whole = end.day == calendar.monthrange(end.year, end.month)[1]
        return last.replace(day=1), last if is_whole else last.replace(day=min(end.day, last.day))
    return start - (end - start) - timedelta(days=1), start - timedelta(days=1)


def choose(sources: Iterable[Source]) -> None:
    """Marks the statements that must not count, because another report has the same money. Two reports of one kind
    never do: each statement has a number of its own, and a newer import of a number replaces the older one."""
    chosen: defaultdict[UUID, list[Source]] = defaultdict(list)
    order = {kind: place for place, kind in enumerate(_SAME_MONEY)}
    for source in sources:
        if source.kind == "noon_payout_summary":
            source.not_counted = "payout_list"
        elif source.id is None:
            if source.kind in ORDER_REPORTS:
                source.not_counted = "orders"
            else:
                source.not_counted = "side_list" if source.kind in SIDE_REPORTS + COST_LISTS else "no_statement"
    for source in sorted((s for s in sources if s.counts and s.kind in order), key=lambda s: order[s.kind]):
        same_days = (
            other
            for other in chosen[source.account_id]
            if other.kind != source.kind and other.start and source.start
            if other.start <= source.end and source.start <= other.end
        )
        if any(same_days):
            source.not_counted = "same_money"
        else:
            chosen[source.account_id].append(source)


def percent(part: Decimal, whole: Decimal) -> str | None:
    """One decimal, rounded half away from zero. None if there is nothing to divide by."""
    if whole <= 0:
        return None
    with money_context():
        rounded = (part / whole * 100).quantize(Decimal("0.1"))
        return str(rounded if rounded else abs(rounded))


@dataclass
class Sums:
    """Several statements together. Of those that do not count, only the numbers of rows are in here."""

    sources: Sequence[Source]

    def __post_init__(self) -> None:
        self.counted = [source for source in self.sources if source.counts]
        read = [source for source in self.sources if source.not_counted != "same_money"]  # its rows are in here once
        self.held_rows = sum(source.held_rows for source in read)
        self.converted_rows = sum(source.converted_rows for source in read)
        self.held_without_amount = sum(source.held_without_amount for source in read)
        self.balance = worst(source.checks.overall for source in self.counted)
        self.deductions = {name: self.total(lambda s, n=name: s.deductions[n]) for name in DEDUCTIONS}
        with money_context():
            self.fees = sum((self.deductions[name] for name in FEES), ZERO)
        self.gross, self.net = self.total(lambda s: s.gross), self.total(lambda s: s.net)
        with money_context():  # not of orders and lists of payouts, because their amounts are no part of a payout
            self.held = sum((s.held for s in self.sources if s.counts or s.not_counted == "no_statement"), ZERO)

    def total(self, amount: Any) -> Decimal:
        with money_context():
            return sum((amount(source) for source in self.counted), ZERO)

    @property
    def held_percent(self) -> str | None:
        return percent(Decimal(self.held_rows), Decimal(self.held_rows + self.converted_rows))

    def status(self, *, is_known: bool = True, is_estimated: bool = False) -> Status:
        figure = Figure(ZERO, ZERO if is_known else Decimal(1), is_estimated)
        evidence = Evidence(self.held_rows, [source.checks.overall for source in self.counted])
        return status_of(figure, len(self.counted), evidence)


def _amount(now: Decimal, before: Decimal, there_was_one: bool, status: Status) -> Amount:
    with money_context():
        change = percent(now - before, abs(before)) if there_was_one else None
    return Amount(amount=now, previous=before if there_was_one else None, change_percent=change, status=status)


def by_end(sources: Sequence[Source]) -> tuple[list[tuple[date, date, list[Source]]], bool]:
    """One group for each day on which a statement ends, or for each month if there are many."""
    by_month = len({source.end for source in sources}) > MAX_POINTS
    groups: defaultdict[tuple[date, date], list[Source]] = defaultdict(list)
    for source in sources:
        end = source.end
        last = end.replace(day=calendar.monthrange(end.year, end.month)[1])
        groups[(end.replace(day=1), last) if by_month else (end, end)].append(source)
    return [(*days, groups[days]) for days in sorted(groups)], by_month


def _points(sources: Sequence[Source]) -> tuple[list[Point], bool]:
    groups, by_month = by_end(sources)
    points = []
    for first, last, members in groups:
        sums = Sums(members)
        points.append(
            Point(
                from_=first,
                to=last,
                statements=len(sums.counted),
                gross_sales=sums.gross,
                net_payout=sums.net,
                held_amount=sums.held,
                held_rows=sums.held_rows,
                converted_rows=sums.converted_rows,
                fee_drag_percent=percent(sums.fees, sums.gross),
                held_percent=sums.held_percent,
                vat_on_sales=sums.total(lambda s: s.vat_on_sales),
                vat_on_fees=sums.total(lambda s: s.vat_on_fees),
                lines_without_vat_facts=sum(source.unknown_lines for source in sums.counted),
                balance=sums.balance,
            )
        )
    return points, by_month


def _health(sums: Sums, waiting: int, last_saved: datetime | None) -> Health:
    balances: dict[Balance, int] = {"passed": 0, "failed": 0, "not_possible": 0}
    for source in sums.counted:
        balances[source.checks.overall] += 1
    state: Literal["empty", "discrepancy", "held_rows", "cannot_check", "matched"] = (
        "empty"
        if not sums.sources
        else "discrepancy"
        if balances["failed"]
        else "held_rows"
        if sums.held_rows
        else "cannot_check"
        if balances["not_possible"] or not sums.counted
        else "matched"
    )
    return Health(
        state=state,
        statements=len(sums.counted),
        balances=balances,
        held_rows=sums.held_rows,
        uploads_waiting=waiting,
        last_saved_at=last_saved,
    )


def _bank(sums: Sums) -> Bank:
    confirmed = [source for source in sums.counted if source.bank is not None]
    with money_context():
        received = sum((source.bank or ZERO for source in confirmed), ZERO)
        expected = sum((source.expected_at_bank for source in confirmed), ZERO)
        return Bank(
            confirmed_statements=len(confirmed),
            statements=sum(source.is_one_deposit for source in sums.counted),
            amount=received if confirmed else None,
            difference=received - expected if confirmed else None,
        )


def _row(source: Source) -> StatementRow:
    checks = source.checks
    return StatementRow(
        id=source.id,
        upload_id=source.upload_id,
        statement_ref=source.ref,
        marketplace=source.marketplace,
        account=source.account,
        report_type=source.kind,
        period_start=source.start,
        ended_on=source.end,
        is_counted=source.counts,
        not_counted=source.not_counted,
        gross_sales=source.gross,
        net_payout=source.net,
        stated_payout=source.listed_payout if source.stated is None else source.stated,
        difference=checks.difference,
        held_amount=source.held,
        held_rows=source.held_rows,
        converted_rows=source.converted_rows,
        manual_rows=source.manual_rows,
        manual_amount=source.manual,
        typed_amount=source.typed,
        is_rebuilt=source.is_rebuilt,
        balance=checks.statement,
        payout_list=checks.payout_summary,
        bank=checks.bank,
        bank_amount=source.bank,
        deductions={name: amount for name, amount in source.deductions.items() if amount},
    )


# From the database


def load_sources(
    cursor: Cursor[dict[str, Any]], organization_id: UUID, marketplace: str, currency: str
) -> list[Source]:
    """Every live statement in one currency, because one outside the range can still have the same money as one inside
    it. No statement of another currency gets past this place."""
    rows = cursor.execute(
        """select s.id, s.upload_batch_id, s.statement_ref, s.period_start, s.period_end, s.stated_total,
                  b.report_type, a.id as account_id, a.marketplace, a.display_name,
                  exists (select from app.calculation_runs r where r.organization_id = b.organization_id
                    and r.upload_batch_id = b.id and r.inputs ? 'rebuilds') as is_rebuilt
           from app.statements s
           join app.upload_batches b on b.organization_id = s.organization_id and b.id = s.upload_batch_id
           join app.marketplace_accounts a on a.organization_id = s.organization_id and a.id = s.marketplace_account_id
           where s.organization_id = %s and s.superseded_at is null and b.currency = %s
             and (%s = 'all' or a.marketplace = %s)""",
        [organization_id, currency, marketplace, marketplace],
    ).fetchall()
    sources = [
        Source(
            id=row["id"],
            upload_id=row["upload_batch_id"],
            ref=row["statement_ref"],
            marketplace=row["marketplace"],
            account_id=row["account_id"],
            account=row["display_name"],
            kind=row["report_type"],
            start=row["period_start"],
            end=row["period_end"],
            currency=currency,
            stated=row["stated_total"],
            is_rebuilt=row["is_rebuilt"],
        )
        for row in rows
    ]
    # Orders, and held rows that name no statement. They have no period, so the last day of the upload's orders counts,
    # or else the day of saving. Those of an upload that was replaced as a whole are left out.
    rows = cursor.execute(
        """select b.id, b.report_type, b.confirmed_at, a.id as account_id, a.marketplace, a.display_name,
                  o.rows as order_rows, o.last_day, h.rows as held_rows, h.amount, h.without_amount
           from app.upload_batches b
           join app.marketplace_accounts a on a.organization_id = b.organization_id and a.id = b.marketplace_account_id
           cross join lateral (
             select count(*) filter (where superseded_at is null) as rows, count(*) as all_rows,
                    max(sold_on) filter (where superseded_at is null) as last_day
             from app.order_lines t join app.upload_files f on f.organization_id = t.organization_id
               and f.id = t.upload_file_id
             where t.organization_id = b.organization_id and f.upload_batch_id = b.id
           ) orders
           cross join lateral (
             select count(*) filter (where superseded_at is null) as rows, count(*) as all_rows,
                    max(happened_on) filter (where superseded_at is null) as last_day
             from app.side_records t join app.upload_files f on f.organization_id = t.organization_id
               and f.id = t.upload_file_id
             where t.organization_id = b.organization_id and f.upload_batch_id = b.id
           ) sides
           cross join lateral (
             select orders.rows + sides.rows as rows, orders.all_rows + sides.all_rows as all_rows,
                    greatest(orders.last_day, sides.last_day) as last_day
           ) o
           cross join lateral (
             select count(*) as rows, coalesce(sum(t.amount), 0) as amount,
                    count(*) filter (where t.amount is null) as without_amount
             from app.quarantined_lines t join app.upload_files f on f.organization_id = t.organization_id
               and f.id = t.upload_file_id
             where t.organization_id = b.organization_id and f.upload_batch_id = b.id
               and t.statement_id is null and t.resolution is null
           ) h
           where b.organization_id = %s and b.state = 'processed' and (%s = 'all' or a.marketplace = %s)
             and coalesce(b.currency, %s) = %s
             and (o.rows > 0 or h.rows > 0)
             and (o.all_rows = 0 or o.rows > 0)
             and (o.all_rows > 0 or not exists (
               select from app.upload_files mine join app.upload_files later
                 on later.organization_id = mine.organization_id and later.sha256 = mine.sha256
               join app.upload_batches again
                 on again.organization_id = later.organization_id and again.id = later.upload_batch_id
               where mine.organization_id = b.organization_id and mine.upload_batch_id = b.id
                 and again.state = 'processed' and again.report_type = b.report_type
                 and again.confirmed_at > b.confirmed_at))
             and (exists (select from app.statements s where s.organization_id = b.organization_id
                            and s.upload_batch_id = b.id and s.superseded_at is null)
                  or not exists (select from app.statements s where s.organization_id = b.organization_id
                                   and s.upload_batch_id = b.id))""",
        [organization_id, marketplace, marketplace, currency, currency],
    ).fetchall()
    for row in rows:
        sources.append(
            Source(
                id=None,
                upload_id=row["id"],
                ref=None,
                marketplace=row["marketplace"],
                account_id=row["account_id"],
                account=row["display_name"],
                kind=row["report_type"],
                start=None,
                end=row["last_day"] or row["confirmed_at"].astimezone(UAE).date(),
                currency=currency,
                converted_rows=row["order_rows"],
                held_rows=row["held_rows"],
                held=row["amount"],
                held_without_amount=row["without_amount"],
            )
        )
    return sources


def fill(cursor: Cursor[dict[str, Any]], organization_id: UUID, sources: Sequence[Source]) -> None:
    """The figures and checks of these statements. Lines never change once saved, so several queries see the same."""
    by_id = {source.id: source for source in sources if source.id}
    asked = [organization_id, list(by_id)]
    with money_context():
        for row in cursor.execute(
            """select statement_id, line_type, fee_name, coalesce(vat_source = 'derived', false) as derived,
                      vat_treatment = 'unknown' as is_unknown, count(*) as lines, sum(amount_inc_vat) as amount,
                      sum(vat_amount) as vat, sum(amount_ex_vat) as net,
                      amount_ex_vat is null as is_open,
                      sum(amount_inc_vat - round(amount_inc_vat / (1 + %s::numeric), 2)) as possible_vat
               from app.statement_lines where organization_id = %s and statement_id = any(%s)
               group by 1, 2, 3, 4, 5, amount_ex_vat is null, amount_inc_vat < 0""",
            [STANDARD_RATE, *asked],
        ):
            source = by_id[row["statement_id"]]
            source.unmapped_lines += row["lines"] if row["line_type"] == "unmapped" else 0
            source.add(row["line_type"], row["fee_name"], row["amount"], row["vat"], row["derived"])
            if row["is_unknown"]:
                source.add_unknown_vat(row["line_type"], row["amount"], row["lines"], row["possible_vat"])
            source.parts.append(read_part(source.marketplace, row))
    for row in cursor.execute(
        """select statement_id, count(distinct (upload_file_id, sheet_number, row_number)) as rows
           from app.statement_lines where organization_id = %s and statement_id = any(%s) group by 1""",
        asked,
    ):
        by_id[row["statement_id"]].converted_rows = row["rows"]
    for row in cursor.execute(
        """select statement_id, count(*) as rows, coalesce(sum(amount), 0) as amount,
                  count(*) filter (where amount is null) as without_amount
           from app.quarantined_lines
           where organization_id = %s and statement_id = any(%s) and resolution is null group by 1""",
        asked,
    ):
        source = by_id[row["statement_id"]]
        source.held_rows, source.held = row["rows"], row["amount"]
        source.held_without_amount = row["without_amount"]
    with money_context():
        for row in cursor.execute(
            """select held.statement_id, decision.classification, decision.kind, count(*) as rows,
                      sum(decision.amount) as amount, coalesce(sum(held.amount), 0) as read_amount,
                      sum(decision.amount - round(decision.amount / (1 + %s::numeric), 2)) as possible_vat
               from app.held_row_decisions decision
               join app.quarantined_lines held
                 on held.organization_id = decision.organization_id and held.id = decision.quarantined_line_id
               where held.organization_id = %s and held.statement_id = any(%s) and decision.voided_at is null
               group by 1, 2, 3, decision.amount < 0""",
            [STANDARD_RATE, *asked],
        ):
            source = by_id[row["statement_id"]]
            if row["kind"] == "adjustment" and row["classification"] != "left_out":
                source.typed_over += row["read_amount"]
            source.add_decided(row["classification"], row["kind"], row["rows"], row["amount"], row["possible_vat"])
        _load_payouts(cursor, organization_id, by_id)
        for source in sources:
            # A typed amount is not from the report, so it must not make a check pass.
            read = source.net - source.typed + source.typed_over
            source.checks = check(Totals(read, source.held, source.stated, source.listed_payout, source.bank))


def payout_number(kind: ReportType, statement_ref: str) -> str:
    """What the marketplace calls the deposit. importing.py puts a word in front of the numbers of two kinds."""
    prefix = {"noon_payout_summary": "payout-", "settlement_overview": "overview-"}.get(kind, "")
    return statement_ref.removeprefix(prefix)


type PayoutKey = tuple[UUID, str, str | None]  # account, payout number and currency


def confirmed_at_bank(cursor: Cursor[dict[str, Any]], organization_id: UUID) -> dict[PayoutKey, Decimal]:
    """By account, payout number and currency, so that a rebuild of the statement keeps what a member confirmed."""
    rows = cursor.execute(
        """select marketplace_account_id, payout_ref, currency, bank_amount from app.payout_confirmations
           where organization_id = %s and voided_at is null""",
        [organization_id],
    )
    return {(row["marketplace_account_id"], row["payout_ref"], row["currency"]): row["bank_amount"] for row in rows}


def _load_payouts(cursor: Cursor[dict[str, Any]], organization_id: UUID, by_id: dict[UUID, Source]) -> None:
    """Noon's list of payouts names the statement by its payout number. A member can confirm what the bank received."""
    listed: dict[PayoutKey, Decimal] = {}
    for row in cursor.execute(
        """select p.statement_id, p.payout_ref, p.amount, s.marketplace_account_id, b.report_type, b.currency
           from app.payouts p
           join app.statements s on s.organization_id = p.organization_id and s.id = p.statement_id
           join app.upload_batches b on b.organization_id = s.organization_id and b.id = s.upload_batch_id
           where p.organization_id = %s and s.superseded_at is null""",
        [organization_id],
    ):
        own = by_id.get(row["statement_id"])
        if row["report_type"] == "noon_payout_summary":
            listed[row["marketplace_account_id"], row["payout_ref"], row["currency"]] = row["amount"]
            if own:
                own.converted_rows += 1
        elif own and row["report_type"] == "noon_transactions":
            own.converted_rows += 1  # a payout is a row of this export, and none of its lines
    totals = {
        (row["marketplace_account_id"], row["statement_ref"], row["currency"]): row["amount"]
        for row in cursor.execute(
            """select r.marketplace_account_id, r.statement_ref, b.currency, sum(r.amount) as amount
               from app.side_records r
               join app.upload_files f on f.organization_id = r.organization_id and f.id = r.upload_file_id
               join app.upload_batches b on b.organization_id = f.organization_id and b.id = f.upload_batch_id
               where r.organization_id = %s and r.kind = 'statement_total' and r.superseded_at is null
               group by 1, 2, 3""",
            [organization_id],
        )
    }
    confirmed = confirmed_at_bank(cursor, organization_id)
    for source in by_id.values():
        if source.kind in ("noon_statement_report", "noon_statement_detail") and source.ref:
            source.listed_payout = listed.get((source.account_id, source.ref, source.currency))
            if (
                source.stated is None
                and (total := totals.get((source.account_id, source.ref, source.currency))) is not None
            ):
                source.stated, source.is_stated_by_account = total, True
        if source.ref and source.is_one_deposit:
            source.bank = confirmed.get((source.account_id, payout_number(source.kind, source.ref), source.currency))


def check_range(start: date, end: date) -> None:
    if start > end:
        raise AppError("The first date must not be after the last date.", 422)
    if start.year < 2000 or end.year > 2100:
        raise AppError("Choose dates between the years 2000 and 2100.", 422)


def invoiced_vat(invoices: int, vat: Decimal, sums: Sums) -> InvoicedVat:
    """Compares the tax invoices with the VAT on fees of the statements, or with its bounds where lines are unknown."""
    if not invoices:
        return InvoicedVat(state="no_invoice", invoices=0, vat=None, difference=None)
    with money_context():
        known = sums.total(lambda s: s.vat_on_fees)
        lowest = known + sums.total(lambda s: s.unknown_fees_vat[0])
        highest = known + sums.total(lambda s: s.unknown_fees_vat[1])
        if lowest != highest or not sums.counted:
            state: Literal["within_range", "differs"] = "within_range" if lowest <= vat <= highest else "differs"
            return InvoicedVat(state=state, invoices=invoices, vat=vat, difference=None)
        difference = to_money(vat - known)
        return InvoicedVat(
            state="differs" if difference else "matches", invoices=invoices, vat=vat, difference=difference
        )


router = APIRouter(prefix="/v1/analytics", tags=["analytics"])


@router.get("")
def get_analytics(
    member: CurrentMember,
    from_date: Annotated[BusinessDate, Query(alias="from")],
    to_date: Annotated[BusinessDate, Query(alias="to")],
    marketplace: Literal["all", "amazon_ae", "noon"] = "all",
    currency: AskedCurrency = None,
) -> Analytics:
    check_range(from_date, to_date)
    before_from, before_to = previous_range(from_date, to_date)
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        shown = shown_currency(cursor, member.organization_id, currency)
        everything = load_sources(cursor, member.organization_id, marketplace, shown)
        choose(everything)
        now = [source for source in everything if from_date <= source.end <= to_date]
        before = [source for source in everything if before_from <= source.end <= before_to]
        fill(cursor, member.organization_id, [*now, *before])
        saved = cursor.execute(
            """select max(b.confirmed_at) filter (where b.state = 'processed') as last_saved,
                      count(*) filter (where b.state in
                        ('uploaded', 'inspected', 'identified', 'mapped', 'validated', 'previewed')) as waiting
               from app.upload_batches b
               left join app.marketplace_accounts a
                 on a.organization_id = b.organization_id and a.id = b.marketplace_account_id
               where b.organization_id = %s and (%s = 'all' or a.marketplace is null or a.marketplace = %s)""",
            [member.organization_id, marketplace, marketplace],
        ).fetchone()
        invoices = cursor.execute(
            f"""select count(distinct (r.marketplace_account_id, r.record_ref)) as invoices,
                      coalesce(sum(r.vat_amount), 0) as vat
               from app.side_records r join app.marketplace_accounts a
                 on a.organization_id = r.organization_id and a.id = r.marketplace_account_id
               where r.organization_id = %(organization)s and r.kind = 'fee_invoice' and r.superseded_at is null
                 and (%(place)s = 'all' or a.marketplace = %(place)s) and {of_currency("r")}
                 and coalesce(r.period_end, r.happened_on) between %(start)s and %(end)s""",
            {
                "organization": member.organization_id,
                "place": marketplace,
                "currency": shown,
                "start": from_date,
                "end": to_date,
            },
        ).fetchone()
    assert saved and invoices
    return build(
        (from_date, to_date), marketplace, shown, now, before,
        latest=max((source.end for source in everything if source.counts), default=None),
        waiting=saved["waiting"], last_saved=saved["last_saved"],
        invoiced=(invoices["invoices"], invoices["vat"]),
    )  # fmt: skip


def build(
    period: tuple[date, date],
    marketplace: Literal["all", "amazon_ae", "noon"],
    currency: str,
    now: Sequence[Source],
    before: Sequence[Source],
    *,
    latest: date | None = None,
    waiting: int = 0,
    last_saved: datetime | None = None,
    invoiced: tuple[int, Decimal] = (0, ZERO),
) -> Analytics:
    sums, earlier = Sums(now), Sums(before)
    there_was_one = bool(earlier.counted)
    status = sums.status()
    points, by_month = _points(now)
    unknown_lines = sum(source.unknown_lines for source in sums.counted)
    on_sales, on_fees = sums.total(lambda s: s.vat_on_sales), sums.total(lambda s: s.vat_on_fees)
    previous = previous_range(*period)
    shown = sorted(now, key=lambda s: (s.end, s.counts, s.ref or "", str(s.upload_id)), reverse=True)
    return Analytics(
        period=Range(from_=period[0], to=period[1]),
        previous_period=Range(from_=previous[0], to=previous[1]),
        marketplace=marketplace,
        currency=currency,
        health=_health(sums, waiting, last_saved),
        figures=Figures(
            gross_sales=_amount(sums.gross, earlier.gross, there_was_one, status),
            net_payout=_amount(sums.net, earlier.net, there_was_one, status),
            fee_drag=Rate(
                percent=percent(sums.fees, sums.gross), previous=percent(earlier.fees, earlier.gross), status=status
            ),
            vat=Vat(
                on_sales=on_sales,
                on_fees=on_fees,
                on_sales_lowest=on_sales + sums.total(lambda s: s.unknown_sales_vat[0]),
                on_sales_highest=on_sales + sums.total(lambda s: s.unknown_sales_vat[1]),
                on_fees_lowest=on_fees + sums.total(lambda s: s.unknown_fees_vat[0]),
                on_fees_highest=on_fees + sums.total(lambda s: s.unknown_fees_vat[1]),
                invoiced=invoiced_vat(*invoiced, sums),
                withheld=sums.deductions["vat_withheld"],
                sales_without_vat_facts=sums.total(lambda s: s.unknown_sales),
                fees_without_vat_facts=sums.total(lambda s: s.unknown_fees),
                lines_without_vat_facts=unknown_lines,
                status=sums.status(
                    is_known=not unknown_lines, is_estimated=any(source.vat_is_estimated for source in sums.counted)
                ),
            ),
            held=Held(
                rows=sums.held_rows,
                rows_read=sums.held_rows + sums.converted_rows,
                percent=sums.held_percent,
                previous=earlier.held_percent,
                amount=sums.held,
                rows_without_amount=sums.held_without_amount,
                status="complete" if now and not sums.held_rows else "incomplete",
            ),
            by_hand=ByHand(
                rows=sum(source.manual_rows for source in sums.counted),
                amount=sums.total(lambda s: s.manual),
                typed_rows=sum(source.typed_rows for source in sums.counted),
                typed_amount=sums.total(lambda s: s.typed),
                rebuilt_statements=sum(source.is_rebuilt for source in sums.counted),
            ),
            bank=_bank(sums),
        ),
        points=points,
        points_are_months=by_month,
        deductions=[
            Deduction(key=name, amount=amount, percent_of_sales=percent(amount, sums.gross))
            for name, amount in sums.deductions.items()
        ],
        vat_on_sales_in_payout=sums.total(lambda s: s.vat_on_sales_lines),
        statements=[_row(source) for source in shown[:MAX_STATEMENTS]],
        statements_total=len(shown),
        latest_statement_on=latest,
    )
