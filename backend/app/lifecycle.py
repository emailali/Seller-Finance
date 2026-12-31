"""Where the money of each order and product stands, worked out from what is saved and stored nowhere.

An item is one product of one order. Orders exports, statements, decisions of members, held rows and lists such as a
refund log are put next to each other by order number and product. How sure that is stays visible: `exact` needs the
same order number and the same product code, `probable` says what was different, and what has no partner is
`unmatched`. An amount is never a reason to match, no row is left out, and nothing here asks a marketplace.

The amounts of all items and of the lines without an order add up to the net payout of the same range in analytics.py.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal, get_args
from uuid import UUID

from fastapi import APIRouter, Query
from psycopg import Cursor
from psycopg.rows import dict_row
from pydantic import BaseModel

from app.analytics import (
    DeductionKey,
    Range,
    Source,
    check_range,
    choose,
    decided_part,
    fill,
    load_sources,
    meaning,
    read_part,
)
from app.balance import Balance
from app.cells import key
from app.currencies import AskedCurrency, of_currency, shown_currency
from app.engine import SavedLine
from app.errors import AppError
from app.expenses import BusinessDate
from app.lines import Reason, SideKind, SideState
from app.marketplace_accounts import Marketplace
from app.money import Money, money_context
from app.sessions import CurrentMember
from app.validation import REASONS
from app.vat import STANDARD_RATE

ZERO = Decimal(0)
PAGE = 50
# Amazon settles every 14 days and can hold an order until 7 days after delivery. An order that is on no statement
# although one ends this many days after the sale is no longer called "awaiting".
LATEST_AFTER_DAYS = 30
# A sale outside this window around the order may be of another order with the same number
_EARLIEST, _LATEST = timedelta(days=-2), timedelta(days=90)

Stage = Literal["settled", "refunded", "refund_pending", "awaiting_payout", "unverified"]
StageReason = Literal[
    "refund_requested",
    "item_returned",
    "refund_status_unknown",
    "refund_not_on_a_statement",
    "no_statement_saved",
    "missing_from_statements",
    "only_held_rows",
    "only_on_a_list",
]
Match = Literal["exact", "probable", "unmatched"]
MatchReason = Literal[
    "order_number_written_differently",
    "product_code_written_differently",
    "other_product_code",
    "product_not_named",
    "dates_far_apart",
    "no_orders_export",
    "product_not_in_order",
    "not_on_a_statement",
]
# How an amount of an order reaches the payout. All of them together are what the statement pays for it.
Step = Literal["sale", "vat_on_sales", "marketplace_paid", DeductionKey]
STEPS: tuple[Step, ...] = get_args(Step)
_MARKETPLACE_PAID = ("promo", "promotion", "subsidy")  # Noon's own share of a price

MarketplaceFilter = Literal["all", "amazon_ae", "noon"]


class StatementLink(BaseModel):
    id: UUID
    statement_ref: str
    is_in_range: bool


class OrderItem(BaseModel):
    marketplace: Marketplace
    account_id: UUID
    account: str
    order_ref: str
    sku: str | None  # null if no source names the product
    other_sku: str | None  # the marketplace's own product number
    quantity: int | None  # null without an orders export
    sold_on: date | None
    last_posted_on: date | None
    stage: Stage
    stage_reason: StageReason | None
    is_partly_refunded: bool
    match: Match
    match_reasons: list[MatchReason]
    order_price: Money | None  # as the orders export prints it, before fees. Null without one
    net_in_range: Money  # on statements that end in the range
    net_total: Money  # on all saved statements
    refund_total: Money
    refund_requested: Money  # on lists of refunds that wait. In no other figure
    held_rows: int
    held_amount: Money  # in no other figure
    manual_rows: int
    is_rebuilt: bool
    has_conflict: bool  # a decision of a member stands in for what the app now reads
    statements: list[StatementLink]


class StageTotal(BaseModel):
    stage: Stage
    items: int
    net_in_range: Money
    order_price: Money  # of its items that are on no statement
    refund_total: Money
    refund_requested: Money


class MatchTotal(BaseModel):
    match: Match
    items: int
    needs_orders_export: int
    net_in_range: Money


class ListTotal(BaseModel):
    """From lists such as a payout schedule. They repeat what statements say, so they are in no other figure."""

    kind: SideKind
    state: SideState
    rows: int
    amount: Money
    rows_without_amount: int


class Strip(BaseModel):
    """For all items of the range, whatever is filtered below it."""

    net_payout: Money  # the same as on the Analytics page
    stages: list[StageTotal]
    without_order: Money  # lines that name no order, such as storage, advertising and reserves
    reserve_held: Money  # what the reserves of the range took from the payouts, less what they gave back
    matches: list[MatchTotal]
    lists: list[ListTotal]  # what waits, whenever it is due, and what was done in the range


class Orders(BaseModel):
    period: Range
    marketplace: MarketplaceFilter
    currency: str  # of every amount here
    strip: Strip
    items: list[OrderItem]
    total: int  # that fit the filters
    offset: int


class StepAmount(BaseModel):
    step: Step
    amount: Money  # as it changes the payout
    manual_amount: Money  # the part of it that a member decided


class Charged(BaseModel):
    """What the buyer was charged, and who paid for the discounts. Null means that no source says it."""

    source: Literal["statement", "orders_export"]
    products: Money
    shipping: Money | None
    vat: Money | None  # printed apart from the price
    seller_discounts: Money | None
    marketplace_paid: Money
    buyer_paid: Money | None


class ItemDetail(OrderItem):
    steps: list[StepAmount]
    charged: Charged | None


class StatementOfOrder(BaseModel):
    id: UUID
    statement_ref: str
    period_start: date | None
    ended_on: date
    amount: Money  # what it pays for this order
    balance: Balance
    bank: Balance
    is_bank_confirmed: bool
    is_rebuilt: bool


class ListRow(BaseModel):
    kind: SideKind
    state: SideState
    status_text: str | None
    record_ref: str | None
    sku: str | None
    label: str | None
    happened_on: date
    amount: Money | None


class HeldRowOfOrder(BaseModel):
    upload_id: UUID
    reason: Reason
    detail: str
    label: str | None
    sku: str | None
    amount: Money | None
    decision: str | None  # what a member said it is
    decided_amount: Money | None
    is_adjustment: bool


class OrderDetail(BaseModel):
    currency: str  # of every amount here
    marketplace: Marketplace
    account: str
    order_ref: str
    items: list[ItemDetail]
    statements: list[StatementOfOrder]
    records: list[ListRow]
    held_rows: list[HeldRowOfOrder]


# Without the database


def plain(ref: str) -> str:
    """The same for 403-1234567 and 4031234567. The database has an index on the same expression."""
    return ref.translate(str.maketrans("", "", "-_")).lower()


def _plain_sku(sku: str) -> str:
    return "".join(sign for sign in sku.casefold() if sign.isalnum())


@dataclass
class OrderRow:
    account_id: UUID
    order_ref: str
    sku: str | None  # null if the export names no product
    other_sku: str | None
    quantity: int
    sold_on: date
    price: Decimal | None  # null if the export has no amounts
    status: str
    shipping: Decimal | None
    discount: Decimal | None


@dataclass
class LineRow:
    """A sum of lines of one kind, or a decision about a held row."""

    account_id: UUID
    statement_id: UUID
    order_ref: str
    sku: str | None
    step: Step
    amount: Decimal
    first_on: date | None = None
    last_on: date | None = None
    manual_rows: int = 0
    part: SavedLine | None = None  # the same money, for the contribution


@dataclass
class HeldRow:
    account_id: UUID
    statement_id: UUID
    order_ref: str
    sku: str | None
    is_conflict: bool
    rows: int
    amount: Decimal


@dataclass
class SideRow:
    account_id: UUID
    order_ref: str
    sku: str | None
    other_sku: str | None
    kind: SideKind
    state: SideState
    happened_on: date
    amount: Decimal | None


def _statement_rows(item: "Item") -> list[LineRow | HeldRow]:
    return [*item.lines, *item.held]


@dataclass
class Item:
    account_id: UUID
    order_ref: str
    sku: str | None
    orders: list[OrderRow] = field(default_factory=list)
    lines: list[LineRow] = field(default_factory=list)
    held: list[HeldRow] = field(default_factory=list)
    sides: list[SideRow] = field(default_factory=list)
    reasons: set[MatchReason] = field(default_factory=set)

    @property
    def sold_on(self) -> date | None:
        return min((order.sold_on for order in self.orders), default=None)

    def amount(self, *steps: Step, only: set[UUID] | None = None) -> Decimal:
        with money_context():
            return sum(
                (
                    line.amount
                    for line in self.lines
                    if (not steps or line.step in steps) and (only is None or line.statement_id in only)
                ),
                ZERO,
            )


def step_of(marketplace: str, line_type: str, name: str | None, amount: Decimal) -> Step:
    """As in the figures of the Analytics page, with one difference: what Noon pays towards a price has its own name."""
    found = meaning(marketplace, line_type, name, amount)
    if found == "adjustments" and any(word in key(name) for word in _MARKETPLACE_PAID):
        return "marketplace_paid"
    return found


class _Order:
    """All that is known about one order number of one account, sorted into its products."""

    def __init__(self) -> None:
        self.items: dict[str | None, Item] = {}
        self.orders: list[OrderRow] = []
        self.lines: list[LineRow] = []
        self.held: list[HeldRow] = []
        self.sides: list[SideRow] = []

    def sorted(self) -> list[Item]:
        for order in self.orders:
            self._own(order).orders.append(order)
        ordered = list(self.items.values())
        rows: list[LineRow | HeldRow] = [*self.lines, *self.held]
        for row in sorted(rows, key=lambda row: (row.sku is None, row.sku or "")):
            item, reason = self._find(row, ordered)
            if isinstance(row, LineRow):
                item.lines.append(row)
            else:
                item.held.append(row)
            if reason:
                item.reasons.add(reason)
            if item.orders and plain(row.order_ref) == plain(item.order_ref) and row.order_ref != item.order_ref:
                item.reasons.add("order_number_written_differently")
        for side in self.sides:
            known = list(self.items.values())
            item, reason = self._find(side, ordered or known)
            # A list that names no product, for an order of several, is about all of them
            about = known if side.sku is None and reason == "product_not_named" and len(known) > 1 else [item]
            for one in about:
                one.sides.append(side)
        for item in self.items.values():
            self._judge(item, bool(ordered))
        return [item for item in self.items.values() if item.orders or item.lines or item.held or item.sides]

    def _own(self, row: OrderRow | LineRow | HeldRow | SideRow, sku: str | None = None) -> Item:
        name = sku or row.sku
        return self.items.setdefault(name, Item(row.account_id, row.order_ref, name))

    def _find(self, row: LineRow | HeldRow | SideRow, ordered: Sequence[Item]) -> tuple[Item, MatchReason | None]:
        known = ordered or list(self.items.values())
        if row.sku is None:
            named = [item for item in known if item.sku is not None]
            if len(named) == 1:
                return named[0], "product_not_named"
            return self._own(row), "product_not_named" if named else None
        if row.sku in self.items:
            return self.items[row.sku], None
        if len(known) == 1 and known[0].sku is None:
            return known[0], "product_not_named"
        same = [item for item in known if item.sku and _plain_sku(item.sku) == _plain_sku(row.sku)]
        if len(same) == 1:
            return same[0], "product_code_written_differently"
        wanted = {row.sku, row.other_sku} if isinstance(row, SideRow) else {row.sku}
        same = [item for item in known if any(order.other_sku in wanted for order in item.orders if order.other_sku)]
        if len(same) == 1:
            return same[0], "other_product_code"
        return self._own(row), None

    @staticmethod
    def _judge(item: Item, has_orders: bool) -> None:
        if not item.orders:
            if item.reasons >= {"product_not_named"} and has_orders:
                return  # the order is known, and several of its products could be meant
            item.reasons = {"product_not_in_order" if has_orders else "no_orders_export"}
        elif not item.lines and not item.held:
            item.reasons = {"not_on_a_statement"}
        else:
            sold_on = item.sold_on
            days = [line.first_on for line in item.lines if line.step == "sale" and line.first_on]
            if sold_on and any(not _EARLIEST <= day - sold_on <= _LATEST for day in days):
                item.reasons.add("dates_far_apart")


_UNMATCHED: frozenset[MatchReason] = frozenset({"no_orders_export", "product_not_in_order", "not_on_a_statement"})


def match_of(item: Item) -> Match:
    return "unmatched" if item.reasons & _UNMATCHED else "probable" if item.reasons else "exact"


def assemble(
    orders: Iterable[OrderRow], lines: Iterable[LineRow], held: Iterable[HeldRow], sides: Iterable[SideRow]
) -> list[Item]:
    """Every row given here ends up in an item. Rows of different accounts never meet."""
    found: defaultdict[tuple[UUID, str], _Order] = defaultdict(_Order)
    for order in orders:
        found[order.account_id, plain(order.order_ref)].orders.append(order)
    for line in lines:
        found[line.account_id, plain(line.order_ref)].lines.append(line)
    for row in held:
        found[row.account_id, plain(row.order_ref)].held.append(row)
    for side in sides:
        found[side.account_id, plain(side.order_ref)].sides.append(side)
    return [item for order in found.values() for item in order.sorted()]


def stage_of(item: Item, last_statement: date | None) -> tuple[Stage, StageReason | None]:
    """`last_statement` is the last day of the newest saved statement of the account."""
    if item.amount("refunds"):
        return "refunded", None
    refunds = {side.state for side in item.sides if side.kind == "refund"}
    if "pending" in refunds:
        return "refund_pending", "refund_requested"
    if "done" in refunds:
        return "refund_pending", "refund_not_on_a_statement"
    if "unknown" in refunds:
        return "refund_pending", "refund_status_unknown"
    if any(side.kind == "return" for side in item.sides) or any(
        order.status in ("returning", "returned") for order in item.orders
    ):
        return "refund_pending", "item_returned"
    if item.lines:
        return "settled", None
    if item.held:
        return "unverified", "only_held_rows"
    if item.sold_on is None:
        return "unverified", "only_on_a_list"
    if last_statement is None:
        return "unverified", "no_statement_saved"
    if last_statement - item.sold_on > timedelta(days=LATEST_AFTER_DAYS):
        return "unverified", "missing_from_statements"
    return "awaiting_payout", None


def charged_of(item: Item, marketplace: str) -> Charged | None:
    paid = item.amount("marketplace_paid")
    with money_context():
        if products := item.amount("sale"):
            shipping, vat = item.amount("shipping_credits"), item.amount("vat_on_sales")
            rebates = -item.amount("rebates")
            is_split = marketplace == "amazon_ae"  # Noon states its proceeds, and not what the buyer paid
            has_refund = bool(item.amount("refunds"))  # a refund takes shipping and VAT back under the same names
            return Charged(
                source="statement",
                products=products,
                shipping=shipping,
                vat=vat if is_split else None,
                seller_discounts=rebates if is_split else None,
                marketplace_paid=paid,
                buyer_paid=products + shipping + vat - rebates if is_split and not has_refund else None,
            )
        if all(order.price is None for order in item.orders):
            return None

        def total(values: list[Decimal | None]) -> Decimal | None:
            known = [value for value in values if value is not None]
            return sum(known, ZERO) if known else None

        price = total([order.price for order in item.orders]) or ZERO
        charge, discount = (
            total([order.shipping for order in item.orders]), total([order.discount for order in item.orders])
        )  # fmt: skip
        # Without either, the report may simply not say it
        is_said = marketplace == "amazon_ae" and charge is not None and discount is not None
        return Charged(
            source="orders_export",
            products=price,
            shipping=charge,
            vat=None,
            seller_discounts=discount,
            marketplace_paid=paid,
            buyer_paid=price + (charge or ZERO) - (discount or ZERO) if is_said else None,
        )


@dataclass
class View:
    """The items of a range, with what is needed to describe them."""

    sources: dict[UUID, Source]  # counted statements only
    in_range: set[UUID]
    accounts: dict[UUID, tuple[Marketplace, str]]

    def last_statement(self, account_id: UUID) -> date | None:
        return max((source.end for source in self.sources.values() if source.account_id == account_id), default=None)

    def show(self, item: Item) -> OrderItem:
        marketplace, account = self.accounts[item.account_id]
        stage, why = stage_of(item, self.last_statement(item.account_id))
        with money_context():
            refund = item.amount("refunds")
            statements = {row.statement_id for row in _statement_rows(item)}
            waiting = [side.amount or ZERO for side in item.sides if side.kind == "refund" and side.state == "pending"]
            days = [line.last_on for line in item.lines if line.last_on]
            return OrderItem(
                marketplace=marketplace,
                account_id=item.account_id,
                account=account,
                order_ref=item.order_ref,
                sku=item.sku,
                other_sku=next((order.other_sku for order in item.orders if order.other_sku), None),
                quantity=sum(order.quantity for order in item.orders) if item.orders else None,
                sold_on=item.sold_on,
                last_posted_on=max(days, default=None),
                stage=stage,
                stage_reason=why,
                is_partly_refunded=bool(refund) and -refund < item.amount("sale"),
                match=match_of(item),
                match_reasons=sorted(item.reasons),
                order_price=sum((order.price or ZERO for order in item.orders), ZERO)
                if any(order.price is not None for order in item.orders)
                else None,
                net_in_range=item.amount(only=self.in_range),
                net_total=item.amount(),
                refund_total=refund,
                refund_requested=sum(waiting, ZERO),
                held_rows=sum(row.rows for row in item.held),
                held_amount=sum((row.amount for row in item.held), ZERO),
                manual_rows=sum(line.manual_rows for line in item.lines),
                is_rebuilt=any(self.sources[statement].is_rebuilt for statement in statements),
                has_conflict=any(row.is_conflict for row in item.held),
                statements=[
                    StatementLink(id=source.id, statement_ref=source.ref or "", is_in_range=source.id in self.in_range)
                    for source in sorted((self.sources[one] for one in statements), key=lambda s: (s.end, s.ref or ""))
                    if source.id
                ],
            )


def strip_of(items: Sequence[OrderItem], without_order: dict[Step, Decimal], lists: list[ListTotal]) -> Strip:
    with money_context():
        rest = sum(without_order.values(), ZERO)
        reserve = without_order.get("reserve_held", ZERO) + without_order.get("reserve_released", ZERO)
        stages = []
        for stage in get_args(Stage):
            found = [item for item in items if item.stage == stage]
            stages.append(
                StageTotal(
                    stage=stage,
                    items=len(found),
                    net_in_range=sum((item.net_in_range for item in found), ZERO),
                    order_price=sum((item.order_price or ZERO for item in found if not item.statements), ZERO),
                    refund_total=sum((item.refund_total for item in found), ZERO),
                    refund_requested=sum((item.refund_requested for item in found), ZERO),
                )
            )
        matches = []
        for match in get_args(Match):
            found = [item for item in items if item.match == match]
            matches.append(
                MatchTotal(
                    match=match,
                    items=len(found),
                    needs_orders_export=sum("no_orders_export" in item.match_reasons for item in found),
                    net_in_range=sum((item.net_in_range for item in found), ZERO),
                )
            )
        return Strip(
            net_payout=sum((item.net_in_range for item in items), ZERO) + rest,
            stages=stages,
            without_order=rest,
            reserve_held=ZERO - reserve,
            matches=matches,
            lists=lists,
        )


# From the database

_PLAIN = "lower(translate({}::text, '-_', ''))"


class _Loader:
    def __init__(
        self, cursor: Cursor[dict[str, Any]], organization_id: UUID, marketplace: MarketplaceFilter, currency: str
    ) -> None:
        self._cursor = cursor
        self._currency = currency
        self._organization = organization_id
        everything = load_sources(cursor, organization_id, marketplace, currency)
        choose(everything)
        self.sources = {source.id: source for source in everything if source.id and source.counts}
        self.accounts: dict[UUID, tuple[Marketplace, str]] = {
            row["id"]: (row["marketplace"], row["display_name"])
            for row in cursor.execute(
                """select id, marketplace, display_name from app.marketplace_accounts
                   where organization_id = %s and (%s = 'all' or marketplace = %s)""",
                [organization_id, marketplace, marketplace],
            )
        }

    def _ask(self, query: str, **values: Any) -> list[dict[str, Any]]:
        return self._cursor.execute(
            query, values | {"organization": self._organization, "currency": self._currency}
        ).fetchall()

    def refs_in(self, start: date, end: date, in_range: set[UUID]) -> list[str]:
        """The order numbers that have anything to do with the range."""
        rows = self._ask(
            f"""select {_PLAIN.format("order_ref")} as ref from app.statement_lines
                where organization_id = %(organization)s and statement_id = any(%(statements)s)
                  and order_ref is not null
                union select {_PLAIN.format("order_ref")} from app.quarantined_lines
                where organization_id = %(organization)s and statement_id = any(%(statements)s)
                  and order_ref is not null
                union select {_PLAIN.format("order_ref")} from app.order_lines
                where organization_id = %(organization)s and superseded_at is null
                  and marketplace_account_id = any(%(accounts)s) and sold_on between %(start)s and %(end)s
                  and {of_currency("order_lines")}
                union select {_PLAIN.format("order_ref")} from app.side_records
                where organization_id = %(organization)s and superseded_at is null and order_ref is not null
                  and marketplace_account_id = any(%(accounts)s) and happened_on between %(start)s and %(end)s
                  and {of_currency("side_records")}""",
            statements=list(in_range), accounts=list(self.accounts), start=start, end=end,
        )  # fmt: skip
        return [row["ref"] for row in rows]

    def items(self, refs: list[str]) -> list[Item]:
        """All that is saved about these orders, also outside the range."""
        asked = {"refs": refs, "accounts": list(self.accounts), "statements": list(self.sources)}
        orders = self._ask(
            f"""select marketplace_account_id as account_id, order_ref, marketplace_sku as sku, other_sku, quantity,
                  sold_on, amount_inc_vat as price, order_status as status, shipping_amount as shipping,
                  discount_amount as discount
                from app.order_lines where organization_id = %(organization)s and superseded_at is null
                  and marketplace_account_id = any(%(accounts)s) and {_PLAIN.format("order_ref")} = any(%(refs)s)
                  and {of_currency("order_lines")}
                order by order_ref, marketplace_sku, sold_on, id""",
            **asked,
        )
        lines = self._ask(
            f"""with parcel as (  -- a shipment with one product, so a fee for the shipment is of that product
                  select statement_id, awb_ref, min(marketplace_sku) as sku from app.statement_lines
                  where organization_id = %(organization)s and statement_id = any(%(statements)s)
                    and awb_ref is not null and {_PLAIN.format("order_ref")} = any(%(refs)s)
                  group by 1, 2 having count(distinct marketplace_sku) = 1
                ), line as (
                  select l.*, coalesce(l.marketplace_sku, p.sku) as code from app.statement_lines l
                  left join parcel p on p.statement_id = l.statement_id and p.awb_ref = l.awb_ref
                  where l.organization_id = %(organization)s and l.statement_id = any(%(statements)s)
                    and {_PLAIN.format("l.order_ref")} = any(%(refs)s)
                )
                select statement_id, order_ref, code as sku, line_type, fee_name,
                  sum(amount_inc_vat) as amount, min(posted_on) as first_on, max(posted_on) as last_on,
                  coalesce(vat_source = 'derived', false) as derived, amount_ex_vat is null as is_open,
                  sum(amount_ex_vat) as net,
                  sum(amount_inc_vat - round(amount_inc_vat / (1 + %(rate)s::numeric), 2)) as possible_vat
                from line
                group by 1, 2, 3, 4, 5, derived, is_open, amount_inc_vat < 0 order by 1, 2, 3, 4, 5""",
            rate=STANDARD_RATE,
            **asked,
        )
        decided = self._ask(
            f"""select held.statement_id, held.order_ref, held.marketplace_sku as sku, decision.classification,
                  sum(decision.amount) as amount, count(*) as rows,
                  sum(decision.amount - round(decision.amount / (1 + %(rate)s::numeric), 2)) as possible_vat
                from app.held_row_decisions decision join app.quarantined_lines held
                  on held.organization_id = decision.organization_id and held.id = decision.quarantined_line_id
                where held.organization_id = %(organization)s and held.statement_id = any(%(statements)s)
                  and {_PLAIN.format("held.order_ref")} = any(%(refs)s) and decision.voided_at is null
                  and decision.classification <> 'left_out'
                group by 1, 2, 3, 4, decision.amount < 0 order by 1, 2, 3, 4""",
            rate=STANDARD_RATE,
            **asked,
        )
        held = self._ask(
            f"""select statement_id, order_ref, marketplace_sku as sku, reason = 'member_decision' as is_conflict,
                  resolution is null as waits, count(*) as rows, coalesce(sum(amount), 0) as amount
                from app.quarantined_lines where organization_id = %(organization)s
                  and statement_id = any(%(statements)s) and {_PLAIN.format("order_ref")} = any(%(refs)s)
                  and (resolution is null or reason = 'member_decision')
                group by 1, 2, 3, 4, 5 order by 1, 2, 3, 4, 5""",
            **asked,
        )
        sides = self._ask(
            f"""select marketplace_account_id as account_id, order_ref, marketplace_sku as sku, other_sku, kind, state,
                  happened_on, amount
                from app.side_records where organization_id = %(organization)s and superseded_at is null
                  and marketplace_account_id = any(%(accounts)s) and {_PLAIN.format("order_ref")} = any(%(refs)s)
                  and {of_currency("side_records")}
                order by order_ref, happened_on, id""",
            **asked,
        )
        return assemble(
            (OrderRow(**row) for row in orders),
            [*map(self._line, lines), *map(self._decision, decided)],
            (
                HeldRow(
                    self.sources[row["statement_id"]].account_id, row["statement_id"], row["order_ref"], row["sku"],
                    row["is_conflict"], row["rows"] if row["waits"] else 0, row["amount"] if row["waits"] else ZERO,
                )
                for row in held
            ),
            (SideRow(**row) for row in sides),
        )  # fmt: skip

    def _line(self, row: dict[str, Any]) -> LineRow:
        source = self.sources[row["statement_id"]]
        step = step_of(source.marketplace, row["line_type"], row["fee_name"], row["amount"])
        return LineRow(
            source.account_id, row["statement_id"], row["order_ref"], row["sku"], step, row["amount"],
            row["first_on"], row["last_on"], part=read_part(source.marketplace, row),
        )  # fmt: skip

    def _decision(self, row: dict[str, Any]) -> LineRow:
        source = self.sources[row["statement_id"]]
        return LineRow(
            source.account_id, row["statement_id"], row["order_ref"], row["sku"], row["classification"], row["amount"],
            manual_rows=row["rows"],
            part=decided_part(source.marketplace, row["classification"], row["amount"], row["possible_vat"]),
        )  # fmt: skip

    def without_order(self, in_range: set[UUID]) -> dict[Step, Decimal]:
        found: defaultdict[Step, Decimal] = defaultdict(lambda: ZERO)
        with money_context():
            for row in self._ask(
                """select statement_id, line_type, fee_name, sum(amount_inc_vat) as amount from app.statement_lines
                   where organization_id = %(organization)s and statement_id = any(%(statements)s) and order_ref is null
                   group by 1, 2, 3, amount_inc_vat < 0""",
                statements=list(in_range),
            ):
                marketplace = self.sources[row["statement_id"]].marketplace
                found[step_of(marketplace, row["line_type"], row["fee_name"], row["amount"])] += row["amount"]
            for row in self._ask(
                """select decision.classification, sum(decision.amount) as amount
                   from app.held_row_decisions decision join app.quarantined_lines held
                     on held.organization_id = decision.organization_id and held.id = decision.quarantined_line_id
                   where held.organization_id = %(organization)s and held.statement_id = any(%(statements)s)
                     and held.order_ref is null and decision.voided_at is null
                     and decision.classification <> 'left_out'
                   group by 1""",
                statements=list(in_range),
            ):
                found[row["classification"]] += row["amount"]
        return found

    def lists(self, start: date, end: date) -> list[ListTotal]:
        rows = self._ask(
            f"""select kind, state, count(*) as rows, coalesce(sum(amount), 0) as amount,
                 count(*) filter (where amount is null) as rows_without_amount
               from app.side_records where organization_id = %(organization)s and superseded_at is null
                 and kind not in ('statement_total', 'balance', 'stock_count')
                 and marketplace_account_id = any(%(accounts)s)
                 and {of_currency("side_records")}
                 and (state = 'pending' or happened_on between %(start)s and %(end)s)
               group by 1, 2""",
            accounts=list(self.accounts), start=start, end=end,
        )  # fmt: skip
        order = [*get_args(SideKind)]
        return sorted((ListTotal(**row) for row in rows), key=lambda row: (order.index(row.kind), row.state))


router = APIRouter(prefix="/v1/analytics", tags=["analytics"])


def _belongs(item: Item, start: date, end: date, in_range: set[UUID]) -> bool:
    return (
        any(row.statement_id in in_range for row in _statement_rows(item))
        or any(start <= order.sold_on <= end for order in item.orders)
        or any(start <= side.happened_on <= end for side in item.sides)
    )


@dataclass
class OrdersOfRange:
    found: list[Item]
    view: View
    without_order: dict[Step, Decimal]
    lists: list[ListTotal]


def orders_of_range(
    cursor: Cursor[dict[str, Any]],
    organization_id: UUID,
    marketplace: MarketplaceFilter,
    currency: str,
    start: date,
    end: date,
    *,
    filled: bool = False,
) -> OrdersOfRange:
    """`filled` also works out the figures of the statements in the range."""
    loader = _Loader(cursor, organization_id, marketplace, currency)
    in_range = {name for name, source in loader.sources.items() if start <= source.end <= end}
    if filled:
        fill(cursor, organization_id, [loader.sources[one] for one in in_range])
    found = loader.items(loader.refs_in(start, end, in_range))
    return OrdersOfRange(
        found=[item for item in found if _belongs(item, start, end, in_range)],
        view=View(loader.sources, in_range, loader.accounts),
        without_order=loader.without_order(in_range),
        lists=loader.lists(start, end),
    )


@router.get("/orders")
def list_orders(
    member: CurrentMember,
    from_date: Annotated[BusinessDate, Query(alias="from")],
    to_date: Annotated[BusinessDate, Query(alias="to")],
    marketplace: MarketplaceFilter = "all",
    currency: AskedCurrency = None,
    stage: Stage | None = None,
    match: Match | None = None,
    statement_id: UUID | None = None,
    q: Annotated[str, Query(max_length=100)] = "",
    offset: Annotated[int, Query(ge=0, le=10_000_000)] = 0,
) -> Orders:
    """The newest items first. The strip is for the whole range, and the filters are for the list only."""
    check_range(from_date, to_date)
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        shown = shown_currency(cursor, member.organization_id, currency)
        orders = orders_of_range(cursor, member.organization_id, marketplace, shown, from_date, to_date)
    items = [orders.view.show(item) for item in orders.found]
    wanted = q.strip().casefold()
    chosen = [
        item
        for item in items
        if (stage is None or item.stage == stage)
        and (match is None or item.match == match)
        and (statement_id is None or any(link.id == statement_id for link in item.statements))
        and (
            not wanted or any(wanted in (text or "").casefold() for text in (item.order_ref, item.sku, item.other_sku))
        )
    ]
    chosen.sort(key=lambda item: (item.order_ref, item.sku or ""))
    chosen.sort(key=lambda item: item.sold_on or item.last_posted_on or date.min, reverse=True)
    return Orders(
        period=Range(from_=from_date, to=to_date),
        marketplace=marketplace,
        currency=shown,
        strip=strip_of(items, orders.without_order, orders.lists),
        items=chosen[offset : offset + PAGE],
        total=len(chosen),
        offset=offset,
    )


@router.get("/orders/{account_id}/{order_ref}")
def get_order(account_id: UUID, order_ref: str, member: CurrentMember, currency: AskedCurrency = None) -> OrderDetail:
    """Everything that is saved about one order, step by step."""
    ref = plain(order_ref)
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        shown = shown_currency(cursor, member.organization_id, currency)
        loader = _Loader(cursor, member.organization_id, "all", shown)
        items = [item for item in loader.items([ref]) if item.account_id == account_id] if ref else []
        if not items:
            raise AppError("This order was not found.", 404)
        used = {row.statement_id for item in items for row in _statement_rows(item)}
        sources = [loader.sources[one] for one in used]
        fill(cursor, member.organization_id, sources)
        records = cursor.execute(
            f"""select kind, state, status_text, record_ref, marketplace_sku as sku, label, happened_on, amount
                from app.side_records where organization_id = %(organization)s
                  and marketplace_account_id = %(account)s and {of_currency("side_records")}
                  and superseded_at is null and {_PLAIN.format("order_ref")} = %(ref)s
                order by happened_on, id limit 200""",
            {"organization": member.organization_id, "account": account_id, "ref": ref, "currency": shown},
        ).fetchall()
        held = cursor.execute(
            f"""select file.upload_batch_id as upload_id, held.reason, held.fee_name as label,
                  held.marketplace_sku as sku, held.amount, decision.classification as decision,
                  decision.amount as decided_amount, coalesce(decision.kind = 'adjustment', false) as is_adjustment
                from app.quarantined_lines held
                join app.upload_files file
                  on file.organization_id = held.organization_id and file.id = held.upload_file_id
                left join app.held_row_decisions decision on decision.organization_id = held.organization_id
                  and decision.quarantined_line_id = held.id and decision.voided_at is null
                where held.organization_id = %s and held.statement_id = any(%s)
                  and {_PLAIN.format("held.order_ref")} = %s
                order by held.sheet_number, held.row_number, held.id limit 200""",
            [member.organization_id, [name for name, s in loader.sources.items() if s.account_id == account_id], ref],
        ).fetchall()
    view = View(loader.sources, set(loader.sources), loader.accounts)
    with money_context():
        amounts = {one: sum((item.amount(only={one}) for item in items), ZERO) for one in used}
    marketplace, account = loader.accounts[account_id]
    return OrderDetail(
        currency=shown,
        marketplace=marketplace,
        account=account,
        order_ref=items[0].order_ref,
        items=[
            ItemDetail(**view.show(item).model_dump(), steps=_steps(item), charged=charged_of(item, marketplace))
            for item in items
        ],
        statements=[
            StatementOfOrder(
                id=source.id,
                statement_ref=source.ref or "",
                period_start=source.start,
                ended_on=source.end,
                amount=amounts[source.id],
                balance=source.checks.statement,
                bank=source.checks.bank,
                is_bank_confirmed=source.bank is not None,
                is_rebuilt=source.is_rebuilt,
            )
            for source in sorted(sources, key=lambda source: (source.end, source.ref or ""))
            if source.id
        ],
        records=[ListRow(**row) for row in records],
        held_rows=[HeldRowOfOrder(**row, detail=REASONS[row["reason"]]) for row in held],
    )


def _steps(item: Item) -> list[StepAmount]:
    by_hand: defaultdict[Step, Decimal] = defaultdict(lambda: ZERO)
    with money_context():
        for line in item.lines:
            if line.manual_rows:
                by_hand[line.step] += line.amount
    there = {line.step for line in item.lines}
    return [
        StepAmount(step=step, amount=item.amount(step), manual_amount=by_hand[step]) for step in STEPS if step in there
    ]
