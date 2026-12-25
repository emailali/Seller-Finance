"""Step 5, first half: says what each row of a report is. Pure logic, without files or the database.

A row becomes lines, a payout or an order, or it is ignored for a stated reason, or it is held for review. There is no
other way out, so nothing disappears, and one strange row never stops the others. A label that is not listed here is
held with its name, because Amazon publishes no full list and a similar name is not proof.
"""

import hashlib
import json
import re
from collections import Counter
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
    is_broken,
    key,
    label,
    moment,
    quantity,
    reference,
    sku,
    text_of,
    why_no_amount,
    why_no_reference,
)
from app.inspect_worker import meaning
from app.inspection import Cell
from app.money import money_context, to_money
from app.reports import ORDER_REPORTS, SIDE_REPORTS, ReportType

RULES_VERSION = "2026-12-25.1"  # change it with every change to how a row is understood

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
    "other_marketplace",
    "duplicate_row",
    "member_decision",
    "broken_row",
]
SideKind = Literal["return", "refund", "adjustment", "reimbursement", "reserve", "payout", "fee_invoice"]
SideState = Literal["pending", "done", "rejected", "unknown"]
OrderStatus = Literal["shipped", "returning", "returned"]
Ignored = Literal["statement_header", "cancelled", "not_shipped", "already_imported", "total_row", "repeated_header"]
ZERO = Decimal(0)
STANDARD_RATE = Decimal("0.05")


@dataclass(frozen=True)
class Record:
    """The kept cells of one row, by the names in reports.py."""

    cells: dict[str, Cell]
    conflicts: dict[str, str] = field(default_factory=dict)  # field to the headers that disagree in this row
    including_vat: frozenset[str] = frozenset()  # fees whose header says that VAT is in them
    headers: dict[str, str] = field(default_factory=dict)  # field to the known header that it came from
    with_vat: "Record | None" = None  # the same row with the fee including VAT, if the file has the fee both ways
    is_header: bool = False  # the names of the columns again, as in several files that were joined
    is_broken: bool = False  # a quote out of place, so the cells may have moved


class Layout:
    """Turns cells into a Record. Two columns can hold the same field, such as a fee with and without VAT."""

    def __init__(self, columns: list[tuple[str, str]]) -> None:  # known header and field, in the order of the cells
        self._columns = columns
        self._fields = [name for _, name in columns]
        self._is_plain = len(set(self._fields)) == len(columns)
        self._with_vat = frozenset(name for header, name in columns if header.endswith("including-vat"))
        self._headers = {name: header for header, name in reversed(columns)}
        self._meanings = [meaning(header) for header, _ in columns]

    def _is_header(self, cells: list[Cell]) -> bool:
        same = 0
        for cell, name in zip(cells, self._meanings, strict=True):
            if text := text_of(cell):
                if meaning(text) != name:
                    return False
                same += 1
        return same >= 3

    def record(self, cells: list[Cell]) -> Record:
        if is_broken(cells):
            return Record(dict.fromkeys(self._fields), headers=self._headers, is_broken=True)
        is_header = self._is_header(cells)
        if self._is_plain:
            plain = dict(zip(self._fields, cells, strict=True))
            return Record(plain, including_vat=self._with_vat, headers=self._headers, is_header=is_header)
        filled: dict[str, dict[str, Cell]] = {name: {} for name in self._fields}
        conflicts: dict[str, str] = {}
        for (header, name), cell in zip(self._columns, cells, strict=True):
            if not text_of(cell):
                continue
            if any(
                not _same(cell, other) and not _agree(header, cell, head, other) for head, other in filled[name].items()
            ):
                conflicts[name] = " / ".join(dict.fromkeys(head for head, other in self._columns if other == name))
            filled[name].setdefault(header, cell)
        both = {name for name, found in filled.items() if len({_has_vat(header) for header in found}) == 2}

        def build(want_vat: bool) -> Record:
            chosen = {
                name: next(
                    (
                        (header, cell)
                        for header, cell in found.items()
                        if name not in both or _has_vat(header) is want_vat
                    ),
                    (self._headers[name], None),
                )
                for name, found in filled.items()
            }
            return Record(
                {name: cell for name, (_, cell) in chosen.items()},
                conflicts,
                frozenset(name for name, (header, cell) in chosen.items() if cell is not None and _has_vat(header)),
                {name: header for name, (header, _) in chosen.items()},
                build(True) if both and not want_vat else None,
                is_header,
            )

        return build(False)


def _has_vat(header: str) -> bool:
    return header.endswith("including-vat")


def _agree(header: str, cell: Cell, other_header: str, other: Cell) -> bool:
    """A fee and the same fee including VAT agree if they are one 5% VAT apart, to the fils. This only compares two
    printed amounts. No VAT is worked out for a report that does not print it."""
    if _has_vat(header) is _has_vat(other_header):
        return False
    net, gross = (other, cell) if _has_vat(header) else (cell, other)
    try:
        printed, whole = amount(net), amount(gross)
    except Unreadable:
        return False
    with money_context():
        return printed is not None and whole is not None and to_money(printed * (1 + STANDARD_RATE)) == whole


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
    status: OrderStatus = "shipped"
    other_sku: str | None = None
    shipping: Decimal | None = None  # what the buyer was charged for shipping and gift wrap
    discount: Decimal | None = None  # what the seller's promotions took off, as a positive number


@dataclass(frozen=True)
class SideRecord:
    """A row of a list next to the statements, such as a refund that waits. It is in no net payout."""

    kind: SideKind
    state: SideState
    status: str | None = None  # as printed
    record_ref: str | None = None
    statement_ref: str | None = None
    other_sku: str | None = None
    label: str | None = None
    quantity: int | None = None
    amount: Decimal | None = None  # None if the list states none
    vat: Decimal | None = None
    period: tuple[date, date] | None = None


@dataclass(frozen=True)
class Outcome:
    statement: str | None = None
    lines: tuple[Line, ...] = ()
    payout: Payout | None = None
    order: Order | None = None
    side: SideRecord | None = None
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


DATE_FIELDS = ("period_start", "period_end", "paid_on", "posted_at", "posted_on", "statement_date", "happened_on")


_NUMBERS = {
    "statement_ref": "Statement number",
    "payout_ref": "Payout number",
    "order_ref": "Order number",
    "transaction_ref": "Transaction number",
    "record_ref": "Record number",
}


@dataclass
class _Row:
    """Reads the fields of one row. Remembers what it could read, so that a held row shows it."""

    record: Record
    dates: Dates
    member_currency: str | None = None  # what the member said, for a report without a currency column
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
            raise self.no_amount(name) from None

    def no_amount(self, *names: str) -> _Hold:
        return _Hold("unreadable_amount", self._what_is_wrong(names))

    def _what_is_wrong(self, names: Iterable[str]) -> str:
        """Names the columns as the file does, for those that it has."""
        there = [name for name in names if name in self.record.cells]
        if not there:
            return "The report has no column for it"
        cells = ((self.record.headers.get(name, name), why_no_amount(self.record.cells[name])) for name in there)
        return ", ".join(f"{header}: {why}" for header, why in cells)[:120]

    def day(self, *names: str) -> tuple[date, datetime | None]:
        """The first of these that can be read."""
        for name in names:
            try:
                if found := self.dates.read(self.cell(name)):
                    return found
            except Unreadable:
                continue
        raise _Hold("unreadable_date", self._what_is_wrong(names))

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
        found = key(self.cell("currency")) or otherwise or self.member_currency
        if found != "aed":
            self.amount = None  # dollars must not be added to dirhams
            printed = text_of(self.cell("currency")) or (found or "").upper()
            self.currency = printed if re.fullmatch("[A-Za-z]{1,10}", printed) else None
            raise _Hold("unsupported_currency", None if printed else "currency: not stated")

    def done(
        self,
        *lines: Line,
        payout: Payout | None = None,
        order: Order | None = None,
        side: SideRecord | None = None,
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
            side=side,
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
    "EasyShipWeightHandling",
)
_AMAZON_SERVICES = _labels(
    "fee", "FBAStorageFee", "FBALongTermStorageFee", "Subscription", "SubscriptionFee", "AdvertisingFee"
)
# VAT on a sale that Amazon keeps, because it pays it to the tax authority itself
_AMAZON_WITHHELD = {
    key(f"{name}-{price}"): "vat"
    for name in ("MarketplaceFacilitatorVAT", "MarketplaceFacilitatorTax")
    for price in ("Principal", "Shipping", "GiftWrap", "RestockingFee", "OtherCharge")
}
_AMAZON_OTHER = {
    **_labels("reserve_held", "Current Reserve Amount"),
    **_labels("reserve_released", "Previous Reserve Amount Balance"),
    **_labels("fee", "Storage Fee", "StorageRenewalBilling", "Long Term Storage Fee", "Subscription Fee"),
    **_labels("fee", "DisposalComplete", "RemovalComplete", "Shipping label purchase"),
    **_labels("adjustment", "Refund Reimbursal", "REVERSAL_REIMBURSEMENT", "WAREHOUSE_DAMAGE", "WAREHOUSE_LOST"),
}
_ADVERTISING = tuple(map(key, ("ServiceFee", "Cost of Advertising", "TransactionTotalAmount")))
_PRICE, _FEES, _SHIPMENT_FEES, _OTHER = map(key, ("ItemPrice", "ItemFees", "Shipment-Fees", "other-transaction"))
_WITHHELD, _SERVICE = map(key, ("ItemWithheldTax", "ServiceFee"))
_REIMBURSEMENT = key("FBA Inventory Reimbursement")
_AMAZON_ORDERS = {key(name) for name in ("Order", "SALE_CREDIT")}
_AMAZON_REFUNDS = {key(name) for name in ("Refund", "RETURN_DEBIT")}
_ANOTHER_MARKETPLACE = re.compile(r"\bnoon\b|\bamazon\.(?!ae\b)", re.IGNORECASE)  # "Non-Amazon" is Amazon's own service


def amazon_line_type(transaction: str, group: str, description: str) -> LineType | None:
    """Takes three keys, and all of them count. "Principal" is a sale in one group and a discount in another."""
    if transaction in _AMAZON_ORDERS | _AMAZON_REFUNDS:
        sale: LineType = "sale" if transaction in _AMAZON_ORDERS else "refund"
        if group == _PRICE:
            if description == "goodwill" and sale == "refund":
                return "refund"
            return sale if description in _AMAZON_PRICES else _AMAZON_TAXES.get(description)
        if group == "promotion":  # a discount lowers the sale, and a refund gives the discount back
            return sale if description in _AMAZON_DISCOUNTS else None
        if group == _WITHHELD:
            return "vat" if description in _AMAZON_WITHHELD else None
        return _AMAZON_FEES.get(description) if group in (_FEES, _SHIPMENT_FEES) else None
    if transaction == _SERVICE and group == "other":
        return _AMAZON_SERVICES.get(description)
    if (transaction, group, description) == _ADVERTISING:
        return "fee"
    if group == _REIMBURSEMENT:
        return "adjustment" if _AMAZON_OTHER.get(description) == "adjustment" else None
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
    _days: dict[str, Counter[date]] = field(default_factory=dict)

    @property
    def unclear(self) -> list[str]:
        return sorted(self.unreadable | self.conflicting)

    def keep(self, name: str, value: date | Decimal | str | None) -> None:
        if isinstance(value, date):  # Amazon can repeat the dates on every row, and one row may be wrong
            days = self._days.setdefault(name, Counter())
            days[value] += 1
            usual, rows = days.most_common(1)[0]
            is_clear = rows * 2 > days.total()
            setattr(self, name, usual if is_clear else None)
            (self.conflicting.discard if is_clear else self.conflicting.add)(name)
            if is_clear:
                self.unreadable.discard(name)
            return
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


def _differs(row: _Row, name: str, usual: date | None) -> bool:
    """An unreadable date does not count, because the other rows of the settlement say it."""
    with suppress(Unreadable, _Hold):
        return _fact(row, name) not in (None, usual)
    return False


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
                if name == "total" or getattr(facts, name) is None:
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

        if _ANOTHER_MARKETPLACE.search(place := text_of(row.record.cells.get("marketplace_name"))):
            row.amount = row.money("amount")
            row.read_order()
            raise _Hold("other_marketplace", place[:40] if re.fullmatch(r"[\w. -]+", place) else None)
        kind, group, description = (row.cell(name) for name in ("line_type", "amount_type", "fee_name"))
        row.amount = row.money("amount")
        row.require_dirham(facts.currency)
        if row.amount is None:
            if key(kind) or key(group) or key(description):
                raise row.no_amount("amount")
            self._check_facts(row, facts)
            return row.done(ignored="statement_header")
        row.read_order()
        parts = [part for part in map(label, (kind, group, description)) if part]
        line_type = amazon_line_type(key(kind), key(group), key(description))
        if line_type is None:
            raise _Hold("unknown_line_type", " / ".join(parts)[:120] or None)
        row.cell("fee_referral")  # not added up, but its two columns must agree
        for name in ("period_start", "period_end", "paid_on"):
            if name not in facts.conflicting and _differs(row, name, getattr(facts, name)):
                raise _Hold("conflicting_statement_facts", row.record.headers.get(name, name))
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
            if value is not None and (name in facts.conflicting or value != getattr(facts, name)):
                raise _Hold("conflicting_statement_facts", name)


# Orders

_CANCELLED = {key(name) for name in ("Cancelled", "Canceled", "Undelivered")}
_NOT_SHIPPED = {
    key(name)
    for name in ("Pending", "Unshipped", "Created", "Confirmed", "Processing", "Pending Availability", "Ready to ship")
}
_SHIPPED = {key(name) for name in ("Shipped", "Delivered", "Out for delivery", "In transit")}
_RETURNED = {key(name) for name in ("Returned", "Customer return", "Customer returned", "Undelivered return")}


def _order_status(kind: ReportType, status: Cell) -> OrderStatus | None:
    found = key(status)
    if kind == "noon_orders":
        return "shipped" if found in _SHIPPED else "returned" if found in _RETURNED else None
    if not found.startswith("shipped"):  # also "Shipped - Delivered to Buyer"
        return None
    if "returning" in found:
        return "returning"
    return "returned" if "returned" in found or "rejected" in found else "shipped"


def _extra(row: _Row, *names: str) -> Decimal | None:
    """The sum of what the buyer paid or saved on top. None if the report does not say it clearly. It never holds the
    order, because the price of the item does not depend on it."""
    found = []
    for name in names:
        with suppress(_Hold):
            if (value := row.money(name)) is not None:
                found.append(abs(value))
    return sum(found, ZERO) if found else None


def read_order(row: _Row, kind: ReportType) -> Outcome:
    printed = row.cell("order_status")
    row.read_order()
    if key(printed) in _CANCELLED:
        return row.done(ignored="cancelled")
    if key(printed) in _NOT_SHIPPED:
        return row.done(ignored="not_shipped")
    row.amount = row.money("amount")
    row.require_dirham()
    status = _order_status(kind, printed)
    if status is None:
        raise _Hold("unknown_line_type", label(printed))
    if row.order_ref is None:
        raise row.no_ref("order_ref")
    if row.sku is None:
        raise _Hold("missing_sku")
    try:
        # Noon's reports have one row for each item, so an export without this column means one.
        count = quantity(row.cell("quantity")) if "quantity" in row.record.cells else 1
    except Unreadable:
        count = None
    if row.amount is None:
        raise row.no_amount("amount")
    if not count or count < 0:
        raise row.no_amount("quantity")
    row.posted_on, row.posted_at = row.day("posted_at")
    return row.done(
        order=Order(
            count,
            row.amount,
            row.money("vat_amount"),
            status,
            sku(row.record.cells.get("other_sku")),
            _extra(row, "shipping_amount", "gift_wrap_amount"),
            _extra(row, "item_discount", "shipping_discount"),
        )
    )


# Lists next to the statements

_STATES: dict[SideState, tuple[str, ...]] = {
    "pending": (
        *("Pending", "Requested", "Open", "Initiated", "Authorized", "Approved", "Processing", "In progress", "Held"),
        *("In transit", "Awaiting", "Awaiting return", "Scheduled", "Upcoming", "On hold", "Hold", "Under review"),
        *("Expected", "Not released", "Deferred", "Reserved"),
    ),
    "done": (
        *("Completed", "Complete", "Refunded", "Paid", "Paid out", "Released", "Processed", "Closed", "Settled"),
        *("Reimbursed", "Done", "Transferred", "Issued"),
    ),
    "rejected": ("Rejected", "Denied", "Declined", "Cancelled", "Canceled", "Failed", "Expired"),
}
_STATE_OF = {key(name): state for state, names in _STATES.items() for name in names}
_KINDS: tuple[tuple[SideKind, tuple[str, ...]], ...] = (
    ("reimbursement", ("reimburs",)),
    ("adjustment", ("adjust", "penalt", "correction")),
    ("refund", ("refund", "return")),
    ("reserve", ("reserve", "hold", "held", "deferred")),
    ("payout", ("payout", "transfer", "payment", "disbursement", "settlement")),
)
_KINDS_OF_REPORT: dict[ReportType, tuple[SideKind, ...]] = {
    "refund_log": ("reimbursement", "adjustment", "refund"),
    "payout_schedule": ("reserve", "payout"),
}


def _state_of(status: Cell) -> SideState:
    """A status that the app does not know is kept as printed and shown as unknown. It holds nothing up."""
    return _STATE_OF.get(key(status), "unknown")


def _side_kind(row: _Row, kind: ReportType) -> SideKind:
    """From the column that names it, or else from the header of the amount or the date."""
    printed = row.cell("record_kind")
    headers = "" if key(printed) else key(" ".join(row.record.headers.get(x, "") for x in ("amount", "happened_on")))
    for found, parts in _KINDS:
        if found in _KINDS_OF_REPORT[kind] and any(part in (key(printed) or headers) for part in parts):
            return found
    raise _Hold("unknown_line_type", label(printed) or "The report does not say what kind of row this is")


def read_side(row: _Row, kind: ReportType) -> Outcome:
    if kind != "amazon_fba_returns":
        row.amount = row.money("amount")
        row.require_dirham()
    if "order_ref" in row.record.cells:
        row.read_order()
    row.posted_on, _ = row.day("happened_on")
    status = row.record.cells.get("record_status")
    try:
        count = quantity(row.record.cells.get("quantity"))
    except Unreadable:
        count = None
    record = SideRecord(
        kind="return",
        state=_state_of(status),
        status=label(status),
        record_ref=row.ref("record_ref"),
        statement_ref=row.ref("statement_ref"),
        other_sku=sku(row.record.cells.get("other_sku")),
        label=label(row.record.cells.get("reason")),
        quantity=count if count and count > 0 else None,
        amount=row.amount,
    )
    if kind == "uae_fee_tax_invoice":
        return row.done(side=_invoice(row, record))
    if kind == "amazon_fba_returns":  # Amazon lists an item once it is back, whatever happens to it afterwards
        record = replace(record, state="done")
    elif kind == "amazon_fba_reimbursements":
        record = replace(record, kind="reimbursement", state="done")
    else:
        record = replace(record, kind=_side_kind(row, kind))
    if record.kind in ("return", "refund") and row.order_ref is None:
        raise row.no_ref("order_ref")
    if record.kind == "refund" and row.amount is not None:  # money can only go back to the buyer
        row.amount = -abs(row.amount)
        record = replace(record, amount=row.amount)
    elif row.amount is None and record.kind not in ("return", "refund"):
        raise row.no_amount("amount")
    return row.done(side=record)


def _invoice(row: _Row, record: SideRecord) -> SideRecord:
    vat, net = row.money("vat_amount"), row.money("amount_ex_vat")
    if row.amount is None or vat is None:
        raise row.no_amount("amount" if row.amount is None else "vat_amount")
    if record.record_ref is None:
        raise row.no_ref("record_ref")
    if net is not None and net + vat != row.amount:
        raise _Hold("amounts_do_not_add_up", record.label)
    if "credit" in key(row.cell("record_kind")):  # it takes back part of an invoice, however its amounts are written
        row.amount, vat = -abs(row.amount), -abs(vat)
    period = None
    with suppress(_Hold):
        start, end = row.day("period_start")[0], row.day("period_end")[0]
        period = (start, end) if start <= end else None
    return replace(record, kind="fee_invoice", state="done", amount=row.amount, vat=vat, period=period)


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
# The same for a settlement overview. Its refunds are a deduction too.
_OVERVIEW_AMOUNTS: tuple[tuple[str, LineType, str, bool], ...] = (
    ("shipping_credit", "sale", "Shipping", False),
    ("promotion_amount", "sale", "Promotion", False),
    ("refund_amount", "refund", "Refunds", True),
    ("fee_total", "fee", "Fees", True),
    ("fee_referral", "fee", "Referral fee", True),
    ("fee_fulfilment", "fee", "Fulfilment fee", True),
    ("fee_storage", "fee", "Storage fee", True),
    ("fee_advertising", "fee", "Advertising", True),
    ("reimbursement", "adjustment", "Reimbursement", False),
    ("fee_adjustment", "adjustment", "Other adjustments", False),
    ("reserve_amount", "reserve_held", "Reserve", False),
)
_PAYOUT_DEDUCTIONS = ("refund_amount", "fee_referral", "fee_fulfilment", "fee_vat", "reserve_amount")
_NOON_SALES = {key(name) for name in ("Order", "Sale", "Order Update", "SALE_CREDIT")}
_NOON_REFUNDS = {key(name) for name in ("Refund", "Return", "Customer Return", "RETURN_DEBIT")}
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


def _sum(row: _Row, kind: ReportType, *, deductions_are_positive: bool) -> tuple[Decimal, list[Line]]:
    sale = row.money("sale_amount") or ZERO
    total, lines = sale, [Line("sale" if sale > 0 else "refund", sale)] if sale else []
    for name, line_type, title, is_deduction in _OVERVIEW_AMOUNTS if kind == "settlement_overview" else _NOON_AMOUNTS:
        value = row.money(name)
        if not value:
            continue
        if is_deduction and deductions_are_positive:
            value = -value
        total += value
        if line_type == "reserve_held" and value > 0:
            line_type = "reserve_released"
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
        sums = {sign: _sum(row, kind, deductions_are_positive=sign)[0] for sign in (False, True)}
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
        raise row.no_amount("net_amount")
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
    _, lines = _sum(row, kind, deductions_are_positive=positive)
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
        raise row.no_amount("payout_amount")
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


def read_overview(row: _Row, signs: Signs) -> Outcome:
    row.amount = row.money("net_amount")
    if row.amount is None:
        raise row.no_amount("net_amount")
    row.statement = row.ref("statement_ref")
    if row.statement is None:
        raise row.no_ref("statement_ref")
    if len(row.statement) > 55:  # importing.py puts "overview-" in front of it
        raise _Hold("unreadable_reference", "Statement number: too long")
    row.require_dirham()
    row.posted_on, _ = row.day("statement_date", "period_end", "paid_on")
    start = row.day("period_start", "statement_date", "period_end", "paid_on")[0]
    end = row.day("period_end", "statement_date", "paid_on")[0]
    if start > end:
        raise _Hold("unreadable_date", "The period ends before it starts")
    positive = signs.judge(row, "settlement_overview")
    _, lines = _sum(row, "settlement_overview", deductions_are_positive=positive)
    return row.done(*lines, period=(start, end))


# All reports

_WORDS = (
    ("statement_ref", "payout_ref", "order_ref", "transaction_ref", "item_ref", "marketplace_sku", "marketplace_name")
    + ("line_type", "amount_type", "fee_name", "order_status", "payout_status", "ordered_on", "delivered_on")
    + ("returned_on", "record_ref", "record_kind", "record_status", "reason", *DATE_FIELDS)
)


def _is_total(record: Record) -> bool:
    """A row such as "TOTAL" below a table. It names nothing else, so it adds nothing to the other rows."""
    texts = {key(cell) for name in _WORDS if text_of(cell := record.cells.get(name))}
    return bool(texts) and texts <= {"total", "grandtotal", "subtotal"}


@dataclass
class Reader:
    """Reads all files of one upload, because one settlement can be spread over several."""

    kind: ReportType
    imported: list[tuple[date, date]] = field(default_factory=list)
    """Periods of earlier exports that name no statement. Their rows must not count twice."""
    amazon: AmazonSettlement = field(default_factory=AmazonSettlement)
    member_currency: str | None = None
    _payouts: set[str] = field(default_factory=set)
    _seen: dict[bytes, object] = field(default_factory=dict)

    def _row(self, record: Record, dates: Dates) -> _Row:
        # Only if the report has no such column. An empty cell in one can mean anything.
        currency = None if "currency" in record.cells or not self.member_currency else key(self.member_currency)
        row = _Row(record, dates, currency)
        if record.with_vat and self.kind.startswith("noon"):  # the total of the row tells which of the two is in it
            other = _Row(record.with_vat, dates, currency)
            with suppress(_Hold):
                if not _signs_that_fit(row, self.kind) and _signs_that_fit(other, self.kind):
                    return other
        return row

    def read(
        self,
        records: Callable[[], Iterable[Record]],
        *,
        dates_from_1904: bool = False,
        place: Callable[[], object] = lambda: None,
    ) -> Iterator[Outcome]:
        """`records` is called several times: to see how this file writes its dates and signs, and then to read it.
        `place` says which file and sheet the last record came from."""
        dates, signs = Dates(dates_from_1904), Signs()
        orders = {day_comes_first(record.cells.get(name)) for record in records() for name in DATE_FIELDS} - {None}
        if len(orders) == 1:
            (dates.day_first,) = orders
        if self.kind not in ORDER_REPORTS + SIDE_REPORTS:
            for record in records():
                if record.is_header or record.is_broken or _is_total(record):
                    continue
                with money_context():
                    row = self._row(record, dates)
                    if self.kind == "amazon_ae_settlement_v2":
                        self.amazon.look(row)
                    else:
                        signs.look(row, self.kind)
        for record in records():
            with money_context():
                row = self._row(record, dates)
                try:
                    if record.is_broken:
                        raise _Hold("broken_row", "A quotation mark is in the wrong place")
                    if record.is_header or _is_total(record):
                        outcome = row.done(ignored="repeated_header" if record.is_header else "total_row")
                    else:
                        outcome = self._once(row, self._read_one(row, signs), place())
                except _Hold as problem:
                    outcome = row.done(reason=problem.reason, name=problem.name)
            yield outcome

    def _read_one(self, row: _Row, signs: Signs) -> Outcome:
        if self.kind == "amazon_ae_settlement_v2":
            return self.amazon.read(row)
        if self.kind in ORDER_REPORTS:
            return read_order(row, self.kind)
        if self.kind in SIDE_REPORTS:
            return read_side(row, self.kind)
        if self.kind == "noon_payout_summary":
            return read_noon_payout(row, signs)
        if self.kind == "settlement_overview":
            return read_overview(row, signs)
        return read_noon(row, self.kind, signs)

    def _once(self, row: _Row, outcome: Outcome, place: object) -> Outcome:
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
        elif not outcome.ignored:
            # Two files or sheets of one upload can overlap. Inside one of them, Amazon does print equal rows.
            cells = sorted((name, text_of(cell)) for name, cell in row.record.cells.items())
            digest = hashlib.blake2b(json.dumps(cells).encode(), digest_size=16).digest()
            if self._seen.setdefault(digest, place) != place:
                raise _Hold("duplicate_row")
        return outcome
