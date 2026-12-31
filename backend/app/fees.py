"""What the marketplaces charge and what refunds take back, for the Fees & Refunds page.

The fees and refunds are those of the Analytics page, split by the names on the statements. No rate that a marketplace
publishes is known here, so a commission is only ever compared with what the same account paid for the same product.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from statistics import median
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query
from psycopg import Cursor
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from app.analytics import FEES, DeductionKey, Percent, Range, Source, Sums, by_end, check_range, meaning, percent
from app.currencies import AskedCurrency, shown_currency
from app.engine import Status
from app.expenses import BusinessDate
from app.lifecycle import Item, MarketplaceFilter, OrdersOfRange, orders_of_range
from app.marketplace_accounts import Marketplace
from app.money import Money, money_context, to_money
from app.sessions import CurrentMember
from app.vat import ZERO

SHOWN = 50
LEAST_ITEMS = 3  # with fewer, no rate is the usual one
LEAST_POINTS = Decimal(1)  # percentage points
LEAST_AMOUNT = Decimal(1)  # in the currency of the page


class FeeGroup(BaseModel):
    key: DeductionKey
    amount: Money  # above zero lowers the payout, as on the Analytics page
    percent_of_sales: Percent | None


class FeeName(BaseModel):
    group: DeductionKey
    marketplace: Marketplace
    name: str | None  # as the statement prints it. Null for rows that a member explained
    is_by_hand: bool
    lines: int
    charged: Money
    given_back: Money
    amount: Money  # charged, less what was given back


class FeePoint(BaseModel):
    from_: date = Field(serialization_alias="from")
    to: date
    groups: dict[DeductionKey, Money]
    refunds: Money
    percent_of_sales: Percent | None


class RefundedProduct(BaseModel):
    marketplace: Marketplace | None  # null for refunds that name no order
    account: str | None
    sku: str | None
    items: int  # one product of one order
    sold: Money
    refunded: Money  # above zero lowers the payout
    fees_given_back: Money
    percent_of_sales: Percent | None


class UnusualCharge(BaseModel):
    """Worth a look, and no proof of an error. Categories and prices can have rates of their own."""

    account_id: UUID
    marketplace: Marketplace
    account: str
    order_ref: str
    sku: str
    sold: Money
    charged: Money
    percent: Percent | None
    usual_percent: Percent | None
    compared_items: int
    difference: Money  # above zero: more than usual


class Fees(BaseModel):
    period: Range
    marketplace: MarketplaceFilter
    currency: str  # of every amount here
    status: Status
    statements: int
    held_rows: int
    gross_sales: Money
    fees: Money  # the same as in the fee drag of the Analytics page
    fees_percent: Percent | None
    charged: Money
    given_back: Money
    vat_on_fees: Money  # printed apart from the fees
    refunds: Money
    refunds_percent: Percent | None
    groups: list[FeeGroup]
    names: list[FeeName]  # the largest first
    points: list[FeePoint]
    points_are_months: bool
    refunded_products: list[RefundedProduct]
    refunded_products_total: int
    unusual: list[UnusualCharge]
    unusual_total: int
    unusual_above: Money  # what the charges above the usual rate add up to
    compared_items: int
    latest_statement_on: date | None


@dataclass
class _Name:
    lines: int = 0
    charged: Decimal = ZERO
    given_back: Decimal = ZERO

    def add(self, amount: Decimal, lines: int) -> None:
        self.lines += lines
        if amount < 0:
            self.charged -= amount
        else:
            self.given_back += amount


type _NameKey = tuple[DeductionKey, Marketplace, str | None, bool]


def _names(cursor: Cursor[dict[str, Any]], organization_id: UUID, sources: dict[UUID, Source]) -> list[FeeName]:
    found: defaultdict[_NameKey, _Name] = defaultdict(_Name)
    asked = [organization_id, list(sources)]
    with money_context():
        for row in cursor.execute(
            """select statement_id, fee_name, sum(amount_inc_vat) as amount, count(*) as lines
               from app.statement_lines
               where organization_id = %s and statement_id = any(%s) and line_type = 'fee'
               group by 1, 2, amount_inc_vat < 0""",
            asked,
        ):
            shop = sources[row["statement_id"]].marketplace
            group = meaning(shop, "fee", row["fee_name"], row["amount"])
            if group in FEES:
                found[group, shop, row["fee_name"], False].add(row["amount"], row["lines"])
        for row in cursor.execute(
            """select held.statement_id, decision.classification as what, sum(decision.amount) as amount,
                      count(*) as lines
               from app.held_row_decisions decision join app.quarantined_lines held
                 on held.organization_id = decision.organization_id and held.id = decision.quarantined_line_id
               where held.organization_id = %s and held.statement_id = any(%s) and decision.voided_at is null
                 and decision.classification = any(%s) group by 1, 2, decision.amount < 0""",
            [*asked, list(FEES)],
        ):
            found[row["what"], sources[row["statement_id"]].marketplace, None, True].add(row["amount"], row["lines"])
        names = [
            FeeName(
                group=group, marketplace=shop, name=name, is_by_hand=by_hand, lines=one.lines, charged=one.charged,
                given_back=one.given_back, amount=one.charged - one.given_back,
            )
            for (group, shop, name, by_hand), one in found.items()
        ]  # fmt: skip
    return sorted(names, key=lambda one: (-one.amount, one.group, one.marketplace, one.name or ""))


def _refunded(orders: OrdersOfRange) -> list[RefundedProduct]:
    items: defaultdict[tuple[UUID, str | None], list[Item]] = defaultdict(list)
    now = orders.view.in_range
    for item in orders.found:
        items[item.account_id, item.sku].append(item)
    found = []
    with money_context():
        for (account_id, sku), all_of_it in items.items():
            back = [item for item in all_of_it if item.amount("refunds", only=now)]
            if not back:
                continue
            marketplace, account = orders.view.accounts[account_id]
            sold = sum((item.amount("sale", only=now) for item in all_of_it), ZERO)
            refunded = ZERO - sum((item.amount("refunds", only=now) for item in back), ZERO)
            given_back = sum(
                (line.amount for item in back for line in item.lines
                 if line.step in FEES and line.amount > 0 and line.statement_id in now), ZERO,
            )  # fmt: skip
            found.append(
                RefundedProduct(
                    marketplace=marketplace,
                    account=account,
                    sku=sku,
                    items=len(back),
                    sold=sold,
                    refunded=refunded,
                    fees_given_back=given_back,
                    percent_of_sales=percent(refunded, sold),
                )  # fmt: skip
            )
        if rest := orders.without_order.get("refunds", ZERO):
            found.append(
                RefundedProduct(
                    marketplace=None,
                    account=None,
                    sku=None,
                    items=0,
                    sold=ZERO,
                    refunded=-rest,
                    fees_given_back=ZERO,
                    percent_of_sales=None,
                )  # fmt: skip
            )
    return sorted(found, key=lambda one: (-one.refunded, one.sku or ""))


def _comparable(items: Iterable[Item], now: set[UUID]) -> dict[tuple[UUID, str], list[tuple[Item, Decimal, Decimal]]]:
    """Whole sales with a commission. A refund, a held row or a decision by hand can change either side of the rate."""
    found: defaultdict[tuple[UUID, str], list[tuple[Item, Decimal, Decimal]]] = defaultdict(list)
    for item in items:
        sold, charged = item.amount("sale"), -item.amount("commission")
        is_whole = not item.held and not item.amount("refunds") and not any(line.manual_rows for line in item.lines)
        if item.sku and is_whole and sold > 0 and charged > 0 and any(line.statement_id in now for line in item.lines):
            found[item.account_id, item.sku].append((item, sold, charged))
    return {key: group for key, group in found.items() if len(group) >= LEAST_ITEMS}


def _unusual(orders: OrdersOfRange) -> tuple[list[UnusualCharge], int]:
    found, compared = [], 0
    with money_context():
        for (account_id, sku), group in _comparable(orders.found, orders.view.in_range).items():
            compared += len(group)
            usual = median(charged / sold for _, sold, charged in group)
            marketplace, account = orders.view.accounts[account_id]
            for item, sold, charged in group:
                difference = to_money(charged - usual * sold)
                points = abs(charged / sold - usual) * 100
                if points < LEAST_POINTS or abs(difference) < LEAST_AMOUNT:
                    continue
                found.append(
                    UnusualCharge(
                        account_id=account_id,
                        marketplace=marketplace,
                        account=account,
                        order_ref=item.order_ref,
                        sku=sku,
                        sold=sold,
                        charged=charged,
                        percent=percent(charged, sold),
                        usual_percent=percent(usual, Decimal(1)),
                        compared_items=len(group),
                        difference=difference,
                    )  # fmt: skip
                )
    return sorted(found, key=lambda one: (-abs(one.difference), one.order_ref)), compared


def _points_of(sources: Sequence[Source]) -> tuple[list[FeePoint], bool]:
    groups, by_month = by_end(sources)
    points = []
    for first, last, members in groups:
        sums = Sums(members)
        points.append(
            FeePoint(
                from_=first,
                to=last,
                groups={name: sums.deductions[name] for name in FEES},
                refunds=sums.deductions["refunds"],
                percent_of_sales=percent(sums.fees, sums.gross),
            )
        )
    return points, by_month


router = APIRouter(prefix="/v1/fees", tags=["fees"])


@router.get("")
def get_fees(
    member: CurrentMember,
    from_date: Annotated[BusinessDate, Query(alias="from")],
    to_date: Annotated[BusinessDate, Query(alias="to")],
    marketplace: MarketplaceFilter = "all",
    currency: AskedCurrency = None,
) -> Fees:
    check_range(from_date, to_date)
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        shown = shown_currency(cursor, member.organization_id, currency)
        orders = orders_of_range(cursor, member.organization_id, marketplace, shown, from_date, to_date, filled=True)
        now = {name: source for name, source in orders.view.sources.items() if name in orders.view.in_range}
        names = _names(cursor, member.organization_id, now)
    sums = Sums(list(now.values()))
    refunded = _refunded(orders)
    unusual, compared = _unusual(orders)
    points, by_month = _points_of(list(now.values()))
    refunds = sums.deductions["refunds"]
    with money_context():
        return Fees(
            period=Range(from_=from_date, to=to_date),
            marketplace=marketplace,
            currency=shown,
            status=sums.status(),
            statements=len(sums.counted),
            held_rows=sums.held_rows,
            gross_sales=sums.gross,
            fees=sums.fees,
            fees_percent=percent(sums.fees, sums.gross),
            charged=sum((name.charged for name in names), ZERO),
            given_back=sum((name.given_back for name in names), ZERO),
            vat_on_fees=sums.deductions["vat_on_fees"],
            refunds=refunds,
            refunds_percent=percent(refunds, sums.gross),
            groups=[
                FeeGroup(
                    key=name, amount=sums.deductions[name], percent_of_sales=percent(sums.deductions[name], sums.gross)
                )
                for name in FEES
            ],
            names=names,
            points=points,
            points_are_months=by_month,
            refunded_products=refunded[:SHOWN],
            refunded_products_total=len(refunded),
            unusual=unusual[:SHOWN],
            unusual_total=len(unusual),
            unusual_above=sum((one.difference for one in unusual if one.difference > 0), ZERO),
            compared_items=compared,
            latest_statement_on=max((source.end for source in orders.view.sources.values()), default=None),
        )
