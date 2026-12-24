"""Step 5, first half: says what each row of a report is. Pure logic, without files or the database.

A row becomes lines, a payout or an order, or it is ignored for a stated reason, or it is held for review. There is no
other way out, so nothing disappears, and one strange row never stops the others. A label that is not listed here is
held with its name, because Amazon publishes no full list and a similar name is not proof.
"""

import re
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from app.cells import (
    Unreadable,
    amount,
    day_comes_first,
    document_number,
    key,
    label,
    moment,
    quantity,
    reference,
    sku,
    text_of,
    why_no_reference,
)
from app.inspection import Cell
from app.money import money_context
from app.reports import ReportType

RULES_VERSION = "2026-12-24.3"  # change it with every change to how a row is understood

LineType = Literal["sale", "refund", "fee", "vat", "reserve_held", "reserve_released", "adjustment"]
Reason = Literal[
    "unknown_line_type",
    "unreadable_amount",
    "unreadable_date",
    "unreadable_reference",
    "missing_sku",
    "unsupported_currency",
    "amounts_do_not_add_up",
    "conflicting_signs",
    "conflicting_columns",
    "conflicting_statement_facts",
    "duplicate_payout",
    "period_already_imported",
]
Ignored = Literal["statement_header", "cancelled", "not_shipped", "already_imported"]
ZERO = Decimal(0)


@dataclass(frozen=True)
class Record:
    """The kept cells of one row, by the names in reports.py."""

    cells: dict[str, Cell]
    conflicts: dict[str, str] = field(default_factory=dict)  # field to the headers that disagree in this row
    including_vat: frozenset[str] = frozenset()  # fees whose header says that VAT is in them


class Layout:
    """Turns cells into a Record. Two columns can hold the same field, such as a fee with and without VAT."""

    def __init__(self, columns: list[tuple[str, str]]) -> None:  # known header and field, in the order of the cells
        self._columns = columns
        self._fields = [name for _, name in columns]
        self._is_plain = len(set(self._fields)) == len(columns)
        self._with_vat = frozenset(name for header, name in columns if header.endswith("including-vat"))

    def record(self, cells: list[Cell]) -> Record:
        if self._is_plain:
            return Record(dict(zip(self._fields, cells, strict=True)), including_vat=self._with_vat)
        filled: dict[str, dict[str, Cell]] = {name: {} for name in self._fields}
        conflicts: dict[str, str] = {}
        for (header, name), cell in zip(self._columns, cells, strict=True):
            if not text_of(cell):
                continue
            if any(not _same(cell, other) for other in filled[name].values()):
                conflicts[name] = " / ".join(dict.fromkeys(head for head, other in self._columns if other == name))
            filled[name].setdefault(header, cell)
        return Record(
            {name: next(iter(found.values()), None) for name, found in filled.items()},
            conflicts,
            frozenset(name for name, found in filled.items() if next(iter(found), "").endswith("including-vat")),
        )


def _same(one: Cell, other: Cell) -> bool:
    if text_of(one) == text_of(other):
        return True
    try:
        return amount(one) == amount(other)
    except Unreadable:
        return False


@dataclass(frozen=True)
class Line:
    line_type: LineType
    amount: Decimal  # as it counts for the seller: money in is positive
    name: str | None = None
    including_vat: bool = False  # the header of the fee says so


@dataclass(frozen=True)
class Payout:
    payout_ref: str
    paid_on: date | None
    amount: Decimal


@dataclass(frozen=True)
class Order:
    quantity: int
    item_price: Decimal  # as printed. Whether VAT is in it is not known yet
    vat: Decimal | None


@dataclass(frozen=True)
class Outcome:
    statement: str | None = None
    lines: tuple[Line, ...] = ()
    payout: Payout | None = None
    order: Order | None = None
    ignored: Ignored | None = None
    reason: Reason | None = None  # held for review
    name: str | None = None  # the label or columns that were not understood
    amount: Decimal | None = None  # what the row adds to the statement. None if it cannot be read
    order_ref: str | None = None
    sku: str | None = None
    posted_on: date | None = None
    posted_at: datetime | None = None
    period: tuple[date, date] | None = None  # only a payout summary has one in each row
    currency: str | None = None  # only if it is why the row is held


class _Hold(Exception):
    def __init__(self, reason: Reason, name: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.name = name


@dataclass
class Dates:
    """How this file writes its dates."""

    from_1904: bool = False
    day_first: bool | None = None  # None if no date with slashes proves the order, or if two of them disagree

    def read(self, cell: Cell) -> tuple[date, datetime | None] | None:
        return moment(cell, dates_from_1904=self.from_1904, day_first=self.day_first)


DATE_FIELDS = ("period_start", "period_end", "paid_on", "posted_at", "posted_on", "statement_date")


_NUMBERS = {
    "statement_ref": "Statement number",
    "payout_ref": "Payout number",
    "order_ref": "Order number",
    "transaction_ref": "Transaction number",
}


@dataclass
class _Row:
    """Reads the fields of one row. Remembers what it could read, so that a held row shows it."""

    record: Record
    dates: Dates
    statement: str | None = None
    order_ref: str | None = None
    sku: str | None = None
    amount: Decimal | None = None
    posted_on: date | None = None
    posted_at: datetime | None = None
    currency: str | None = None

    def cell(self, name: str) -> Cell:
        if name in self.record.conflicts:
            raise _Hold("conflicting_columns", self.record.conflicts[name])
        return self.record.cells.get(name)

    def money(self, name: str) -> Decimal | None:
        try:
            return amount(self.cell(name))
        except Unreadable:
            raise _Hold("unreadable_amount") from None

    def day(self, *names: str) -> tuple[date, datetime | None]:
        """The first of these that can be read."""
        for name in names:
            try:
                if found := self.dates.read(self.cell(name)):
                    return found
            except Unreadable:
                continue
        raise _Hold("unreadable_date")

    def ref(self, name: str) -> str | None:
        cell = self.cell(name)
        try:
            return reference(cell) if name in ("order_ref", "transaction_ref") else document_number(cell)
        except Unreadable:
            raise self.no_ref(name) from None

    def no_ref(self, name: str) -> _Hold:
        """Tells which number is meant and what is wrong with it."""
        why = why_no_reference(self.record.cells.get(name))
        return _Hold("unreadable_reference", f"{_NUMBERS[name]}: {why}")

    def read_order(self) -> None:
        self.sku = sku(self.record.cells.get("marketplace_sku"))
        self.order_ref = self.ref("order_ref")

    def require_dirham(self, otherwise: str | None = None) -> None:
        """`otherwise` is what the statement says, for a row that has no currency of its own."""
        found = key(self.cell("currency")) or otherwise
        if found != "aed":
            self.amount = None  # dollars must not be added to dirhams
            printed = text_of(self.cell("currency")) or (found or "").upper()
            self.currency = printed if re.fullmatch("[A-Za-z]{1,10}", printed) else None
            raise _Hold("unsupported_currency")

    def done(
        self,
        *lines: Line,
        payout: Payout | None = None,
        order: Order | None = None,
        ignored: Ignored | None = None,
        reason: Reason | None = None,
        name: str | None = None,
        period: tuple[date, date] | None = None,
    ) -> Outcome:
        return Outcome(
            statement=self.statement,
            lines=lines,
            payout=payout,
            order=order,
            ignored=ignored,
            reason=reason,
            name=name,
            amount=self.amount,
            order_ref=self.order_ref,
            sku=self.sku,
            posted_on=self.posted_on,
            posted_at=self.posted_at,
            period=period,
            currency=self.currency,
        )


# Amazon.ae settlement report


def _labels(kind: LineType, *names: str) -> dict[str, LineType]:
    return {key(name): kind for name in names}


_AMAZON_PRICES = _labels("sale", "Principal", "Shipping", "GiftWrap")
_AMAZON_TAXES = _labels("vat", "Tax", "ShippingTax", "GiftWrapTax")
_AMAZON_DISCOUNTS = _labels("sale", "Principal", "Shipping", "Promotion")
_AMAZON_FEES = _labels(
    "fee",
    "Commission",
    "RefundCommission",
    "FBAPerUnitFulfillmentFee",
    "FBAPerOrderFulfillmentFee",
    "FBAWeightBasedFee",
    "FBATransportationFee",
    "FixedClosingFee",
    "VariableClosingFee",
    "GiftwrapChargeback",
    "ShippingChargeback",
    "ShippingHB",
    "DigitalServicesFee",
)
_AMAZON_OTHER = {
    **_labels("reserve_held", "Current Reserve Amount"),
    **_labels("reserve_released", "Previous Reserve Amount Balance"),
    **_labels("fee", "Storage Fee", "StorageRenewalBilling", "Long Term Storage Fee", "Subscription Fee"),
    **_labels("fee", "DisposalComplete", "RemovalComplete", "Shipping label purchase"),
    **_labels("adjustment", "Refund Reimbursal", "REVERSAL_REIMBURSEMENT", "WAREHOUSE_DAMAGE", "WAREHOUSE_LOST"),
}
_ADVERTISING = tuple(map(key, ("ServiceFee", "Cost of Advertising", "TransactionTotalAmount")))
_PRICE, _FEES, _SHIPMENT_FEES, _OTHER = map(key, ("ItemPrice", "ItemFees", "Shipment-Fees", "other-transaction"))


def amazon_line_type(transaction: str, group: str, description: str) -> LineType | None:
    """Takes three keys, and all of them count. "Principal" is a sale in one group and a discount in another."""
    if transaction in ("order", "refund"):
        sale: LineType = "sale" if transaction == "order" else "refund"
        if group == _PRICE:
            if description == "goodwill" and transaction == "refund":
                return "refund"
            return sale if description in _AMAZON_PRICES else _AMAZON_TAXES.get(description)
        if group == "promotion":  # a discount lowers the sale, and a refund gives the discount back
            return sale if description in _AMAZON_DISCOUNTS else None
        return _AMAZON_FEES.get(description) if group in (_FEES, _SHIPMENT_FEES) else None
    if (transaction, group, description) == _ADVERTISING:
        return "fee"
    return _AMAZON_OTHER.get(description) if group == _OTHER else None


@dataclass
class StatementFacts:
    """What a settlement says about itself. A fact that is unreadable, or given in two ways, is unclear and not used."""

    period_start: date | None = None
    period_end: date | None = None
    paid_on: date | None = None
    total: Decimal | None = None
    currency: str | None = None
    unreadable: set[str] = field(default_factory=set)
    conflicting: set[str] = field(default_factory=set)

    @property
    def unclear(self) -> list[str]:
        return sorted(self.unreadable | self.conflicting)

    def keep(self, name: str, value: date | Decimal | str | None) -> None:
        known = getattr(self, name)
        if value is None or known == value or name in self.conflicting:
            return
        if known is None:
            setattr(self, name, value)
        else:
            setattr(self, name, None)
            self.conflicting.add(name)


_FACTS = {"period_start": "period_start", "period_end": "period_end", "paid_on": "paid_on", "total": "payout_amount"}


def _fact(row: _Row, name: str) -> date | Decimal | None:
    cell = row.cell(_FACTS[name])
    if name == "total":
        return amount(cell)
    found = row.dates.read(cell)
    return found[0] if found else None


class AmazonSettlement:
    """The total, period and currency stand on one row of each settlement, and may be repeated on others."""

    def __init__(self) -> None:
        self.statements: dict[str, StatementFacts] = {}

    def look(self, row: _Row) -> None:
        """Collects the facts before any row is judged, because they can stand on the last row."""
        try:
            ref = row.ref("statement_ref")
        except _Hold:
            return
        if ref is None:
            return
        facts = self.statements.setdefault(ref, StatementFacts())
        for name in _FACTS:
            try:
                facts.keep(name, _fact(row, name))
            except (Unreadable, _Hold):
                facts.unreadable.add(name)
        if text_of(row.record.cells.get("amount")) and not text_of(row.record.cells.get(_FACTS["total"])):
            return  # the currency of a single line. It must not cast doubt on the whole statement
        try:
            facts.keep("currency", key(row.cell("currency")) or None)
        except _Hold:
            facts.unreadable.add("currency")

    def read(self, row: _Row) -> Outcome:
        try:
            row.statement = row.ref("statement_ref")
        except _Hold:
            row.statement = None
        if row.statement is None:  # without its settlement, a row has no place
            row.amount = row.money("amount")
            with suppress(_Hold):  # so that a person can find the row
                row.read_order()
            raise row.no_ref("statement_ref")
        facts = self.statements[row.statement]

        kind, group, description = (row.cell(name) for name in ("line_type", "amount_type", "fee_name"))
        row.amount = row.money("amount")
        row.require_dirham(facts.currency)
        if row.amount is None:
            if key(kind) or key(group) or key(description):
                raise _Hold("unreadable_amount")
            self._check_facts(row, facts)
            return row.done(ignored="statement_header")
        row.read_order()
        parts = [part for part in map(label, (kind, group, description)) if part]
        line_type = amazon_line_type(key(kind), key(group), key(description))
        if line_type is None:
            raise _Hold("unknown_line_type", " / ".join(parts)[:120] or None)
        if any(text_of(row.record.cells.get(name)) for name in ("posted_at", "posted_on")):
            row.posted_on, row.posted_at = row.day("posted_at", "posted_on")
        elif not (facts.period_start and facts.period_end and facts.period_start <= facts.period_end):
            raise _Hold("unreadable_date", "Posted date: empty, and the settlement states no clear period")
        # Without a date, the line belongs to the period of its settlement. No day is made up for it.
        return row.done(Line(line_type, row.amount, label(description)))

    def _check_facts(self, row: _Row, facts: StatementFacts) -> None:
        """Holds the row with the facts. The lines are still read, and the statement shows what is unclear."""
        for name in _FACTS:
            try:
                value = _fact(row, name)
            except Unreadable:
                raise _Hold("unreadable_amount" if name == "total" else "unreadable_date", name) from None
            if value is not None and name in facts.conflicting:
                raise _Hold("conflicting_statement_facts", name)


# Amazon.ae all orders report


def read_amazon_order(row: _Row) -> Outcome:
    status = row.cell("order_status")
    row.read_order()
    if key(status) in ("cancelled", "canceled"):
        return row.done(ignored="cancelled")
    if key(status) in ("pending", "unshipped"):
        return row.done(ignored="not_shipped")
    row.amount = row.money("amount")
    row.require_dirham()
    if not key(status).startswith("shipped"):  # also "Shipped - Delivered to Buyer"
        raise _Hold("unknown_line_type", label(status))
    if row.order_ref is None:
        raise row.no_ref("order_ref")
    if row.sku is None:
        raise _Hold("missing_sku")
    try:
        count = quantity(row.cell("quantity"))
    except Unreadable:
        count = None
    if row.amount is None or not count or count < 0:
        raise _Hold("unreadable_amount")
    row.posted_on, row.posted_at = row.day("posted_at")
    return row.done(order=Order(count, row.amount, row.money("vat_amount")))


# Noon. One row holds several amounts and their total.

# The field, what it is, its name for people, and whether it is a deduction
_NOON_AMOUNTS: tuple[tuple[str, LineType, str, bool], ...] = (
    ("fee_referral", "fee", "Referral fee", True),
    ("fee_fulfilment", "fee", "Fulfilment fee", True),
    ("fee_shipping", "fee", "Shipping fee", True),
    ("fee_payment", "fee", "Payment fee", True),
    ("other_order_fee", "fee", "Other order fee", True),
    ("non_order_fee", "fee", "Non-order fee", True),
    ("fee_adjustment", "adjustment", "Penalties and adjustments", True),
    ("fee_vat", "vat", "VAT on fees", True),
    ("shipping_credit", "adjustment", "Shipping credit", False),
    ("order_subsidy", "adjustment", "Noon promotion", False),
    ("non_order_subsidy", "adjustment", "Non-order subsidy", False),
    ("price_adjustment", "adjustment", "Noon markup", False),
    ("other_amount", "adjustment", "Other", False),
)
_PAYOUT_DEDUCTIONS = ("refund_amount", "fee_referral", "fee_fulfilment", "fee_vat", "reserve_amount")
_NOON_SALES = {key(name) for name in ("Order", "Sale", "Order Update")}
_NOON_REFUNDS = {key(name) for name in ("Refund", "Return", "Customer Return")}
_NOON_FEES = {key(name) for name in ("Fee", "Statement Fee")}
_NOON_PAYOUTS = {key(name) for name in ("Payment", "Payout")}
# https://helpcenter.noon.partners/en/category/finance-and-payments/new-statement-detail-report
_NOON_FEE_NAMES = {
    **_labels("fee", "Referral fee", "FBN outbound fee", "Directship outbound fee", "Monthly storage fee"),
    **_labels("fee", "Long-term storage fee", "Non-Saleable Item Storage Fee", "Weight Handling fee"),
    **_labels("fee", "Inventory removal fee", "Advertising Fee"),
    **_labels("fee", "Cancellation fees", "Cancellation fees (CNCL)", "CNCL", "Warranty", "Warranty (WNTY)", "WNTY"),
    **_labels("fee", "Alternate Seller Fulfillment Fee", "Alternate Seller Fulfillment Fee (ALTF)", "ALTF"),
    **_labels("fee", "Retention Penalty Fee", "Retention Penalty Fee (RETP)", "RETP"),
    **_labels("fee", "Miscellaneous fees", "Miscellaneous fees (MISC)", "MISC"),
    **_labels("adjustment", "Damaged returns fee", "Shipping fee", "noon Promo", "noon Markup", "noon Penalty"),
    **_labels("vat", "VAT Payable"),
}


def _sum(row: _Row, *, deductions_are_positive: bool) -> tuple[Decimal, list[Line]]:
    sale = row.money("sale_amount") or ZERO
    total, lines = sale, [Line("sale" if sale > 0 else "refund", sale)] if sale else []
    for name, line_type, title, is_deduction in _NOON_AMOUNTS:
        value = row.money(name)
        if not value:
            continue
        if is_deduction and deductions_are_positive:
            value = -value
        total += value
        with_vat = name in row.record.including_vat
        lines.append(Line(line_type, value, f"{title} including VAT" if with_vat else title, with_vat))
    return total, lines


def _payout_sum(row: _Row, *, deductions_are_positive: bool) -> Decimal:
    deducted = sum((row.money(name) or ZERO for name in _PAYOUT_DEDUCTIONS), ZERO)
    sales = row.money("sale_amount") or ZERO
    return sales - deducted if deductions_are_positive else sales + deducted


def _signs_that_fit(row: _Row, kind: ReportType) -> set[bool]:
    """Whether the row adds up to its own total with a deduction of 10 written as 10 (True), as -10 (False), or both."""
    if kind == "noon_payout_summary":
        stated = row.money("payout_amount")
        sums = {sign: _payout_sum(row, deductions_are_positive=sign) for sign in (False, True)}
    else:
        stated = row.money("net_amount")
        sums = {sign: _sum(row, deductions_are_positive=sign)[0] for sign in (False, True)}
    return {sign for sign, total in sums.items() if total == stated}


@dataclass
class Signs:
    """Noon does not say whether a fee of 10 is written as 10 or -10. The rows tell, because each states its total."""

    negative: int = 0
    positive: int = 0

    def look(self, row: _Row, kind: ReportType) -> None:
        try:
            fits = _signs_that_fit(row, kind)
        except _Hold:
            return
        self.negative += fits == {False}
        self.positive += fits == {True}

    @property
    def usual(self) -> bool | None:
        """True if this file writes deductions as positive numbers. None if as many rows prove one as the other."""
        if self.positive and self.positive == self.negative:
            return None
        return self.positive > self.negative

    def judge(self, row: _Row, kind: ReportType, name: str | None = None) -> bool:
        """The sign for this row. Holds a row that does not add up, or only with the sign that the file does not use."""
        fits = _signs_that_fit(row, kind)
        if not fits:
            raise _Hold("amounts_do_not_add_up", name)
        if len(fits) == 2:
            return False  # its deductions are zero
        if self.usual not in fits:
            raise _Hold("conflicting_signs", name)
        return bool(self.usual)


def read_noon(row: _Row, kind: ReportType, signs: Signs) -> Outcome:
    row.amount = row.money("net_amount")
    if row.amount is None:
        raise _Hold("unreadable_amount")
    row.statement = row.ref("statement_ref") or row.ref("payout_ref")
    row.require_dirham()
    row.posted_on, row.posted_at = row.day("posted_on", "statement_date")
    row.read_order()

    named = "fee_name" if kind == "noon_statement_detail" else "line_type"
    what, name = key(row.cell(named)), label(row.cell(named))
    if kind == "noon_transactions" and what in _NOON_PAYOUTS:
        ref = row.ref("transaction_ref")
        if ref is None:
            raise row.no_ref("transaction_ref")
        return row.done(payout=Payout(ref, row.posted_on, row.amount))
    if what not in (_NOON_FEE_NAMES if named == "fee_name" else _NOON_SALES | _NOON_REFUNDS | _NOON_FEES):
        raise _Hold("unknown_line_type", name)

    positive = signs.judge(row, kind, name)
    _, lines = _sum(row, deductions_are_positive=positive)
    if what in _NOON_REFUNDS and any(line.line_type == "sale" for line in lines):
        raise _Hold("conflicting_signs", name)
    if named == "fee_name":  # the column for all other amounts is explained by the name of the fee
        lines = [
            replace(line, line_type=_NOON_FEE_NAMES[what], name=name) if _is(line, "Other") else line for line in lines
        ]
    elif what in _NOON_FEES and (title := label(row.record.cells.get("fee_name"))):
        lines = [replace(line, name=title) if _is(line, "Non-order fee") else line for line in lines]
    return row.done(*lines)


def _is(line: Line, title: str) -> bool:
    return line.name in (title, f"{title} including VAT")


def read_noon_payout(row: _Row, signs: Signs) -> Outcome:
    row.amount = row.money("payout_amount")
    if row.amount is None:
        raise _Hold("unreadable_amount")
    row.statement = row.ref("payout_ref")
    if row.statement is None:
        raise row.no_ref("payout_ref")
    if len(row.statement) > 57:  # importing.py puts "payout-" in front of it
        raise _Hold("unreadable_reference", "Payout number: too long")
    row.require_dirham()
    row.posted_on, _ = row.day("paid_on")
    signs.judge(row, "noon_payout_summary")
    start, end = row.day("period_start", "paid_on")[0], row.day("period_end", "paid_on")[0]
    period = (start, end) if start <= end else (row.posted_on, row.posted_on)
    return row.done(payout=Payout(row.statement, row.posted_on, row.amount), period=period)


# All reports


@dataclass
class Reader:
    """Reads all files of one upload, because one settlement can be spread over several."""

    kind: ReportType
    imported: list[tuple[date, date]] = field(default_factory=list)
    """Periods of earlier exports that name no statement. Their rows must not count twice."""
    amazon: AmazonSettlement = field(default_factory=AmazonSettlement)
    _payouts: set[str] = field(default_factory=set)

    def read(self, records: Callable[[], Iterable[Record]], *, dates_from_1904: bool = False) -> Iterator[Outcome]:
        """`records` is called several times: to see how this file writes its dates and signs, and then to read it."""
        dates, signs = Dates(dates_from_1904), Signs()
        orders = {day_comes_first(record.cells.get(name)) for record in records() for name in DATE_FIELDS} - {None}
        if len(orders) == 1:
            (dates.day_first,) = orders
        if self.kind != "amazon_ae_all_orders":
            for record in records():
                row = _Row(record, dates)
                with money_context():
                    if self.kind == "amazon_ae_settlement_v2":
                        self.amazon.look(row)
                    else:
                        signs.look(row, self.kind)
        for record in records():
            row = _Row(record, dates)
            with money_context():
                try:
                    outcome = self._once(row, self._read_one(row, signs))
                except _Hold as problem:
                    outcome = row.done(reason=problem.reason, name=problem.name)
            yield outcome

    def _read_one(self, row: _Row, signs: Signs) -> Outcome:
        if self.kind == "amazon_ae_settlement_v2":
            return self.amazon.read(row)
        if self.kind == "amazon_ae_all_orders":
            return read_amazon_order(row)
        if self.kind == "noon_payout_summary":
            return read_noon_payout(row, signs)
        return read_noon(row, self.kind, signs)

    def _once(self, row: _Row, outcome: Outcome) -> Outcome:
        """Leaves out what an earlier export already has. On its last day, more rows can have come after the export."""
        day = outcome.posted_on
        if self.kind.startswith("noon") and outcome.statement is None and day:
            last_days = [end for start, end in self.imported if start <= day <= end]
            if any(day < end for end in last_days):
                return row.done(ignored="already_imported")
            if last_days:
                raise _Hold("period_already_imported")
        if outcome.payout:
            if outcome.payout.payout_ref in self._payouts:
                raise _Hold("duplicate_payout", outcome.payout.payout_ref)
            self._payouts.add(outcome.payout.payout_ref)
        return outcome
