"""Step 5, first half: says what each row of a report is. Pure logic, without files or the database.

A row becomes lines, a payout or an order, or it is ignored for a stated reason, or it is quarantined. There is no
other way out, so nothing disappears. A label that is not listed here is quarantined with its name, because Amazon
publishes no full list and a similar name is not proof.
"""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from app.cells import Unreadable, amount, key, label, moment, quantity, reference
from app.inspection import Cell
from app.money import money_context
from app.reports import ReportType

LineType = Literal["sale", "refund", "fee", "vat", "reserve_held", "reserve_released", "adjustment"]
Reason = Literal[
    "unknown_line_type",
    "unreadable_amount",
    "unreadable_date",
    "unreadable_reference",
    "unsupported_currency",
    "amounts_do_not_add_up",
]
Ignored = Literal["statement_header", "cancelled", "not_shipped"]
Fields = dict[str, Cell]  # by the names in reports.py
ZERO = Decimal(0)


@dataclass(frozen=True)
class Line:
    line_type: LineType
    amount: Decimal  # as it counts for the seller: money in is positive
    name: str | None = None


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
    reason: Reason | None = None  # quarantined
    name: str | None = None  # the label that was not understood
    amount: Decimal | None = None  # what the row adds to the statement. None if it cannot be read
    order_ref: str | None = None
    sku: str | None = None
    posted_on: date | None = None
    posted_at: datetime | None = None


class CannotValidate(Exception):
    """The report as a whole cannot be trusted. The code is one of ReportProblem in identification.py."""

    def __init__(
        self, code: Literal["unreadable_statement", "unsupported_currency", "too_many_statements"], detail: str
    ) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


class _Quarantine(Exception):
    def __init__(self, reason: Reason, name: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.name = name


@dataclass
class _Row:
    """Reads the fields of one row. Remembers what it could read, so that a quarantined row shows it."""

    fields: Fields
    dates_from_1904: bool
    statement: str | None = None
    order_ref: str | None = None
    sku: str | None = None
    amount: Decimal | None = None
    posted_on: date | None = None
    posted_at: datetime | None = None

    def money(self, name: str) -> Decimal | None:
        try:
            return amount(self.fields.get(name))
        except Unreadable:
            raise _Quarantine("unreadable_amount") from None

    def day(self, *names: str) -> tuple[date, datetime | None]:
        """The first of these that is filled."""
        for name in names:
            try:
                found = moment(self.fields.get(name), dates_from_1904=self.dates_from_1904)
            except Unreadable:
                break
            if found:
                return found
        raise _Quarantine("unreadable_date")

    def ref(self, name: str) -> str | None:
        try:
            return reference(self.fields.get(name))
        except Unreadable:
            raise _Quarantine("unreadable_reference") from None

    def read_order(self) -> None:
        self.sku = label(self.fields.get("marketplace_sku"))
        self.order_ref = self.ref("order_ref")

    def require_dirham(self) -> None:
        if key(self.fields.get("currency")) != "aed":
            self.amount = None  # dollars must not be added to dirhams
            raise _Quarantine("unsupported_currency")

    def done(
        self,
        *lines: Line,
        payout: Payout | None = None,
        order: Order | None = None,
        ignored: Ignored | None = None,
        reason: Reason | None = None,
        name: str | None = None,
    ) -> Outcome:
        return Outcome(
            self.statement,
            lines,
            payout,
            order,
            ignored,
            reason,
            name,
            self.amount,
            self.order_ref,
            self.sku,
            self.posted_on,
            self.posted_at,
        )


@dataclass
class StatementFacts:
    period_start: date | None = None
    period_end: date | None = None
    paid_on: date | None = None
    total: Decimal | None = None
    currency: str | None = None


# Amazon.ae settlement report


def _names(kind: LineType, *names: str) -> dict[str, LineType]:
    return dict.fromkeys(names, kind)


_AMAZON_PRICES = {"principal", "shipping", "giftwrap"}
_AMAZON_TAXES = {"tax", "shippingtax", "giftwraptax"}
_AMAZON_FEES = {
    "commission",
    "refundcommission",
    "fbaperunitfulfillmentfee",
    "fbaperorderfulfillmentfee",
    "fbaweightbasedfee",
    "fbatransportationfee",
    "fixedclosingfee",
    "variableclosingfee",
    "giftwrapchargeback",
    "shippingchargeback",
    "shippinghb",
    "digitalservicesfee",
}
_AMAZON_OTHER = {
    **_names("reserve_held", "currentreserveamount"),
    **_names("reserve_released", "previousreserveamountbalance"),
    **_names("fee", "storagefee", "storagerenewalbilling", "longtermstoragefee", "subscriptionfee"),
    **_names("fee", "disposalcomplete", "removalcomplete", "shippinglabelpurchase"),
    **_names("adjustment", "refundreimbursal", "reversalreimbursement", "warehousedamage", "warehouselost"),
}


def amazon_line_type(transaction: str, group: str, description: str) -> LineType | None:
    """All three columns count. "Principal" is a sale in one group and a discount in another."""
    if transaction in ("order", "refund"):
        sale: LineType = "sale" if transaction == "order" else "refund"
        if group == "itemprice":
            if description == "goodwill" and transaction == "refund":
                return "refund"
            return sale if description in _AMAZON_PRICES else "vat" if description in _AMAZON_TAXES else None
        if group == "promotion":  # a discount lowers the sale, and a refund gives the discount back
            return sale if description in ("principal", "shipping", "promotion") else None
        if group in ("itemfees", "shipmentfees"):
            return "fee" if description in _AMAZON_FEES else None
        return None
    if (transaction, group, description) == ("servicefee", "costofadvertising", "transactiontotalamount"):
        return "fee"
    if group == "othertransaction":
        return _AMAZON_OTHER.get(description)
    return None


class AmazonSettlement:
    """The total, period and currency stand on one row of each settlement, and may be repeated on others."""

    def __init__(self) -> None:
        self.statements: dict[str, StatementFacts] = {}

    def read(self, row: _Row) -> Outcome:
        try:
            row.statement = reference(row.fields.get("statement_ref"))
        except Unreadable:
            row.statement = None
        if row.statement is None:  # without its settlement, a row has no place
            row.amount = row.money("amount")
            raise _Quarantine("unreadable_reference")
        self._keep_facts(row, self.statements.setdefault(row.statement, StatementFacts()))

        kind, group, description = (row.fields.get(name) for name in ("line_type", "amount_type", "fee_name"))
        row.amount = row.money("amount")
        if row.amount is None:
            if not (key(kind) or key(group) or key(description)):
                return row.done(ignored="statement_header")
            raise _Quarantine("unreadable_amount")
        row.read_order()
        parts = [part for part in map(label, (kind, group, description)) if part]
        name = " / ".join(parts)[:120] or None
        line_type = amazon_line_type(key(kind), key(group), key(description))
        if line_type is None:
            raise _Quarantine("unknown_line_type", name)
        row.posted_on, row.posted_at = row.day("posted_at", "posted_on")
        return row.done(Line(line_type, row.amount, label(description)))

    def _keep_facts(self, row: _Row, facts: StatementFacts) -> None:
        def keep(name: str, value: object) -> None:
            known = getattr(facts, name)
            if value is not None and known is not None and known != value:
                raise self._broken(row, "says two different things about itself")
            if value is not None:
                setattr(facts, name, value)

        try:
            for name in ("period_start", "period_end", "paid_on"):
                found = moment(row.fields.get(name), dates_from_1904=row.dates_from_1904)
                keep(name, found and found[0])
            keep("total", amount(row.fields.get("payout_amount")))
        except Unreadable:
            raise self._broken(row, "has a date or total that cannot be read") from None
        currency = key(row.fields.get("currency"))
        if currency and currency != "aed":
            raise CannotValidate("unsupported_currency", f"Settlement {row.statement} is not in AED.")
        keep("currency", currency or None)

    def _broken(self, row: _Row, what: str) -> CannotValidate:
        return CannotValidate("unreadable_statement", f"Settlement {row.statement} {what}.")

    def check(self) -> None:
        for name, facts in self.statements.items():
            if None in (facts.period_start, facts.period_end, facts.total, facts.currency):
                raise CannotValidate(
                    "unreadable_statement", f"Settlement {name} has no period, total or currency. Download it again."
                )


# Amazon.ae all orders report


def read_amazon_order(row: _Row) -> Outcome:
    status = row.fields.get("order_status")
    row.read_order()
    if key(status) in ("cancelled", "canceled"):
        return row.done(ignored="cancelled")
    if key(status) in ("pending", "unshipped"):
        return row.done(ignored="not_shipped")
    row.amount = row.money("amount")
    if not key(status).startswith("shipped"):  # also "Shipped - Delivered to Buyer"
        raise _Quarantine("unknown_line_type", label(status))
    if row.order_ref is None or row.sku is None:
        raise _Quarantine("unreadable_reference")
    row.require_dirham()
    try:
        count = quantity(row.fields.get("quantity"))
    except Unreadable:
        count = None
    if row.amount is None or not count or count < 0:
        raise _Quarantine("unreadable_amount")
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
_NOON_SALES = {"order", "sale", "orderupdate"}
_NOON_REFUNDS = {"refund", "return", "customerreturn"}
_NOON_FEES = {"fee", "statementfee"}
_NOON_PAYOUTS = {"payment", "payout"}
# https://helpcenter.noon.partners/en/category/finance-and-payments/new-statement-detail-report
_NOON_FEE_NAMES = {
    **_names("fee", "referralfee", "fbnoutboundfee", "directshipoutboundfee", "monthlystoragefee"),
    **_names("fee", "longtermstoragefee", "nonsaleableitemstoragefee", "weighthandlingfee", "inventoryremovalfee"),
    **_names("fee", "advertisingfee", "cancellationfees", "cncl", "warranty", "wnty"),
    **_names(
        "fee", "alternatesellerfulfillmentfee", "altf", "retentionpenaltyfee", "retp", "miscellaneousfees", "misc"
    ),
    **_names("adjustment", "damagedreturnsfee", "shippingfee", "noonpromo", "noonmarkup", "noonpenalty"),
    **_names("vat", "vatpayable"),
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
        lines.append(Line(line_type, value, title))
    return total, lines


def deductions_are_positive(rows: Iterable[_Row], add_up: Callable[[_Row, bool], bool]) -> bool:
    """Noon does not say whether a fee of 10 is written as 10 or -10. The rows tell, because each states its total."""
    negative = positive = 0
    for row in rows:
        try:
            fits = add_up(row, False), add_up(row, True)
        except _Quarantine:
            continue
        negative += fits == (True, False)
        positive += fits == (False, True)
    return positive > negative


def _noon_row_adds_up(row: _Row, positive: bool) -> bool:
    return _sum(row, deductions_are_positive=positive)[0] == row.money("net_amount")


def read_noon(row: _Row, kind: ReportType, positive: bool) -> Outcome:
    row.amount = row.money("net_amount")
    if row.amount is None:
        raise _Quarantine("unreadable_amount")
    row.statement = row.ref("statement_ref") or row.ref("payout_ref")
    row.require_dirham()
    row.posted_on, row.posted_at = row.day("posted_on", "statement_date")
    row.read_order()

    named = "fee_name" if kind == "noon_statement_detail" else "line_type"
    what = key(row.fields.get(named))
    if kind == "noon_transactions" and what in _NOON_PAYOUTS:
        ref = row.ref("transaction_ref")
        if ref is None:
            raise _Quarantine("unreadable_reference")
        return row.done(payout=Payout(ref, row.posted_on, row.amount))
    known = _NOON_FEE_NAMES if named == "fee_name" else _NOON_SALES | _NOON_REFUNDS | _NOON_FEES
    if what not in known:
        raise _Quarantine("unknown_line_type", label(row.fields.get(named)))

    total, lines = _sum(row, deductions_are_positive=positive)
    is_refund_with_income = what in _NOON_REFUNDS and any(line.line_type == "sale" for line in lines)
    if total != row.amount or is_refund_with_income:
        raise _Quarantine("amounts_do_not_add_up", label(row.fields.get(named)))
    if named == "fee_name":  # the column for all other amounts is explained by the name of the fee
        title = label(row.fields.get(named))
        lines = [Line(_NOON_FEE_NAMES[what], line.amount, title) if line.name == "Other" else line for line in lines]
    elif what in _NOON_FEES and (title := label(row.fields.get("fee_name"))):
        lines = [Line(line.line_type, line.amount, title) if line.name == "Non-order fee" else line for line in lines]
    return row.done(*lines)


_PAYOUT_DEDUCTIONS = ("refund_amount", "fee_referral", "fee_fulfilment", "fee_vat", "reserve_amount")


def _payout_adds_up(row: _Row, positive: bool) -> bool:
    deducted = sum((row.money(name) or ZERO for name in _PAYOUT_DEDUCTIONS), ZERO)
    sales = row.money("sale_amount") or ZERO
    return (sales - deducted if positive else sales + deducted) == row.money("payout_amount")


def read_noon_payout(row: _Row, positive: bool) -> Outcome:
    row.amount = row.money("payout_amount")
    if row.amount is None:
        raise _Quarantine("unreadable_amount")
    row.statement = row.ref("payout_ref")
    if row.statement is None:
        raise _Quarantine("unreadable_reference")
    row.require_dirham()
    row.posted_on, _ = row.day("paid_on")
    if not _payout_adds_up(row, positive):
        raise _Quarantine("amounts_do_not_add_up")
    return row.done(payout=Payout(row.statement, row.posted_on, row.amount))


# All reports


@dataclass
class Reader:
    """Reads all files of one upload, because one settlement can be spread over several."""

    kind: ReportType
    amazon: AmazonSettlement = field(default_factory=AmazonSettlement)

    def read(self, rows: Callable[[], Iterator[Fields]], *, dates_from_1904: bool = False) -> Iterator[Outcome]:
        """`rows` is called twice for Noon: first to see how deductions are written, then to read them."""

        def fresh() -> Iterator[_Row]:
            return (_Row(fields, dates_from_1904) for fields in rows())

        with money_context():
            positive = False
            if self.kind == "noon_payout_summary":
                positive = deductions_are_positive(fresh(), _payout_adds_up)
            elif self.kind.startswith("noon"):
                positive = deductions_are_positive(fresh(), _noon_row_adds_up)
        for row in fresh():
            with money_context():
                try:
                    outcome = self._read_one(row, positive)
                except _Quarantine as problem:
                    outcome = row.done(reason=problem.reason, name=problem.name)
            yield outcome

    def _read_one(self, row: _Row, positive: bool) -> Outcome:
        if self.kind == "amazon_ae_settlement_v2":
            return self.amazon.read(row)
        if self.kind == "amazon_ae_all_orders":
            return read_amazon_order(row)
        if self.kind == "noon_payout_summary":
            return read_noon_payout(row, positive)
        return read_noon(row, self.kind, positive)
