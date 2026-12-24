"""Which part of a line is VAT. Pure logic. It uses what the report says, and answers "unknown" for all else.

VAT is known in three cases only:
  1. The line is VAT itself. Then nothing of it is a net amount.
  2. The report gives the VAT of this line on a line of its own. Both count towards the total, so neither can be inside
     the other. Then all of this line is a net amount. The two must fit the standard rate, or the line stays unknown.
  3. The header of a fee says "including VAT". Then the VAT is split off at the standard rate, and is an estimate.
"""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from app.cells import key
from app.money import money_context, to_money
from app.reports import ReportType

STANDARD_RATE = Decimal("0.05")
ZERO = Decimal(0)
_HALF_FILS = Decimal("0.005")

VatTreatment = Literal["standard", "zero_rated", "exempt", "out_of_scope", "unknown"]
VatSource = Literal["statement", "derived"]


@dataclass(frozen=True)
class Vat:
    """The VAT fields of a line. If the treatment is unknown, there are no amounts."""

    treatment: VatTreatment = "unknown"
    ex_vat: Decimal | None = None
    vat: Decimal | None = None
    rate: Decimal | None = None
    source: VatSource | None = None


UNKNOWN = Vat()
NOT_A_SUPPLY = Vat("out_of_scope")


def all_vat(amount: Decimal) -> Vat:
    return Vat("standard", ZERO, amount, None, "statement")


def all_net(amount: Decimal) -> Vat:
    """Its VAT stands on another line, so there is none in this one."""
    return Vat("standard", amount, ZERO, STANDARD_RATE, "statement")


def split(gross: Decimal) -> Vat:
    """Rounds the net amount and takes the VAT as the rest, so that the two always add up."""
    with money_context():
        net = to_money(gross / (1 + STANDARD_RATE))
        return Vat("standard", net, gross - net, STANDARD_RATE, "derived")


def fits(net: Decimal, vat: Decimal, roundings: int) -> bool:
    """Whether this is the VAT on this amount. Each printed VAT amount can be half a fils away from the exact one."""
    with money_context():
        return bool(vat) and abs(net * STANDARD_RATE - vat) <= roundings * _HALF_FILS


# Amazon prints the VAT of each of these prices under a name of its own
_PRICE_OF_TAX = {
    key(tax): key(price)
    for tax, price in {"Tax": "Principal", "ShippingTax": "Shipping", "GiftWrapTax": "GiftWrap"}.items()
}
_PRICES = frozenset(_PRICE_OF_TAX.values())
# The VAT of these fees has lines of its own: https://helpcenter.noon.partners/en/category/finance-and-payments/new-statement-detail-report
_FEES_ARE_NET: ReportType = "noon_statement_detail"

Row = dict[str, Any]  # as Book keeps it, with amounts as text
_Order = tuple[str, str, bool, str]  # statement, order, whether it is a refund, price


@dataclass
class _Printed:
    prices: Decimal = ZERO
    discounts: Decimal = ZERO
    vat: Decimal = ZERO
    vat_lines: int = 0

    @property
    def price_is_net(self) -> bool:
        return fits(self.prices, self.vat, self.vat_lines) or self.discount_is_net

    @property
    def discount_is_net(self) -> bool:
        with money_context():
            return fits(self.prices + self.discounts, self.vat, self.vat_lines)


class VatReader:
    """`look` at every row first, because Amazon can print the VAT of an order far away from its price."""

    def __init__(self, kind: ReportType) -> None:
        self.kind = kind
        self._orders: defaultdict[_Order, _Printed] = defaultdict(_Printed)

    @property
    def must_look(self) -> bool:
        return self.kind == "amazon_ae_settlement_v2"

    def look(self, row: Row) -> None:
        for line_type, text, name, _ in row["lines"]:
            amount = Decimal(text)
            order = self._order(row, line_type, amount, name)
            if order is None:
                continue
            printed = self._orders[order]
            with money_context():
                if line_type == "vat":
                    printed.vat += amount
                    printed.vat_lines += 1
                elif _is_discount(line_type, amount):
                    printed.discounts += amount
                else:
                    printed.prices += amount

    def read(self, row: Row) -> list[Vat]:
        """One answer for each line of the row."""
        found = [self._read_line(row, *line) for line in row["lines"]]
        if self.kind == "noon_statement_report":  # one VAT amount for all fees of the row
            fees = [Decimal(text) for line_type, text, *_ in row["lines"] if line_type == "fee"]
            vat = [Decimal(text) for line_type, text, *_ in row["lines"] if line_type == "vat"]
            with money_context():
                if fits(sum(fees, ZERO), sum(vat, ZERO), max(len(fees), 1)):
                    return [
                        all_net(Decimal(line[1])) if line[0] == "fee" else answer
                        for line, answer in zip(row["lines"], found, strict=True)
                    ]
        return found

    def _read_line(self, row: Row, line_type: str, text: str, name: str | None, including_vat: bool) -> Vat:
        amount = Decimal(text)
        if line_type == "vat":
            return all_vat(amount)
        if line_type == "fee":
            if including_vat:
                return split(amount)
            return all_net(amount) if self.kind == _FEES_ARE_NET else UNKNOWN
        if line_type in ("reserve_held", "reserve_released"):  # money that waits, and nothing that was sold
            return NOT_A_SUPPLY
        order = self._order(row, line_type, amount, name)
        printed = self._orders.get(order) if order else None
        if printed is None:
            return UNKNOWN
        is_net = printed.discount_is_net if _is_discount(line_type, amount) else printed.price_is_net
        return all_net(amount) if is_net else UNKNOWN

    def _order(self, row: Row, line_type: str, amount: Decimal, name: str | None) -> _Order | None:
        """What this price or VAT belongs to. None if the report does not tell."""
        if not self.must_look or not row["order_ref"] or line_type not in ("sale", "refund", "vat"):
            return None
        price = key(name)
        if line_type == "vat":  # Amazon takes the VAT back with a minus sign
            price, is_refund = _PRICE_OF_TAX.get(price, ""), amount < 0
        else:
            is_refund = line_type == "refund"
        return (row["statement"], row["order_ref"], is_refund, price) if price in _PRICES else None


def _is_discount(line_type: str, amount: Decimal) -> bool:
    """A discount has the name of the price that it lowers, and the opposite sign."""
    return amount > 0 if line_type == "refund" else amount < 0
