"""Products, what a unit costs the seller, and what is left of the contribution after that.

A product is one product code of one account until a member joins codes. A cost applies from its first day until the
next one. It is multiplied by the units that an orders export states. If a sold product has no cost or no known
quantity, the figure after product costs is empty, and never a guess. It is before expenses, so it is not a profit.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response
from psycopg import Connection, Cursor
from psycopg.rows import dict_row
from pydantic import AfterValidator, BaseModel, Field

from app.analytics import Range, check_range
from app.audit import record
from app.currencies import AskedCurrency, CurrencyCode, shown_currency
from app.engine import Figure, calculate
from app.errors import AppError
from app.expenses import BusinessDate, not_negative
from app.lifecycle import Item, MarketplaceFilter, OrdersOfRange, orders_of_range
from app.marketplace_accounts import Marketplace
from app.money import Money, MoneyInput, money_context
from app.overview import Between, figures_of
from app.requests import RequestBody, not_blank, storable
from app.sessions import CurrentMember, Member
from app.vat import ZERO

SHOWN = 500

# known: every sold unit has a cost. partly: some have. no_quantity: no orders export tells how many units
# counted_earlier: an earlier statement has the first sale of the same orders, so the units counted there
CostState = Literal["known", "partly", "no_cost", "no_quantity", "counted_earlier", "not_sold"]


class Known(Between):
    amount: Money | None  # null while only the range is known


class Cost(BaseModel):
    id: UUID
    unit_cost: Money
    effective_from: date


class Listing(BaseModel):
    account_id: UUID
    account: str
    marketplace: Marketplace
    sku: str


class Product(BaseModel):
    id: UUID | None  # null until a cost is saved or codes are joined
    listings: list[Listing]
    sold_items: int  # one product of one order, with a sale in the range
    units: int | None  # null if no orders export states any of them
    items_without_quantity: int
    items_without_cost: int
    items_counted_earlier: int  # sales in the range whose units count on an earlier statement
    net_sales: Known
    contribution: Known  # after marketplace costs
    product_costs: Money  # of the units that are known
    contribution_after_product_costs: Known | None  # null unless every sold item has a cost and a quantity
    cost_state: CostState
    costs: list[Cost]  # the newest first
    same_code_as: Listing | None  # in another shop. Only a suggestion


class ProductTotals(BaseModel):
    products_sold: int
    contribution: Known  # the same as on the Overview page
    not_by_product: Known  # the part of it that names no product, such as storage and advertising
    product_costs: Money
    contribution_after_product_costs: Known | None
    items_without_product: int
    items_without_cost: int
    items_without_quantity: int
    items_counted_earlier: int
    products_without_cost: int


class Products(BaseModel):
    period: Range
    marketplace: MarketplaceFilter
    currency: str  # of every amount here
    statements: int
    totals: ProductTotals
    products: list[Product]  # those without a cost first, then by contribution
    products_total: int
    can_change: bool
    latest_statement_on: date | None


type Code = tuple[UUID, str]  # an account and a product code


@dataclass
class CostRow:
    id: UUID
    unit_cost: Decimal
    effective_from: date


@dataclass
class Catalog:
    """What members said about products."""

    product_of: dict[Code, UUID] = field(default_factory=dict)
    costs: dict[UUID, list[CostRow]] = field(default_factory=dict)  # the newest first

    def costs_of(self, code: Code) -> list[CostRow]:
        return self.costs.get(self.product_of.get(code, UUID(int=0)), [])

    def cost_on(self, code: Code, day: date | None) -> Decimal | None:
        """The cost that applied on the day of the sale. None if the first one is later, or the day is not known."""
        return next((row.unit_cost for row in self.costs_of(code) if day and row.effective_from <= day), None)


def load_catalog(cursor: Cursor[dict[str, Any]], organization_id: UUID, currency: str) -> Catalog:
    """With the costs in one currency. A cost in another one is as good as none, because nothing is converted."""
    catalog = Catalog()
    for row in cursor.execute(
        """select marketplace_account_id, marketplace_sku, product_id from app.product_listings
           where organization_id = %s and product_id is not null""",
        [organization_id],
    ):
        catalog.product_of[row["marketplace_account_id"], row["marketplace_sku"]] = row["product_id"]
    for row in cursor.execute(
        """select id, product_id, unit_cost, effective_from from app.product_costs
           where organization_id = %s and currency = %s and voided_at is null order by effective_from desc""",
        [organization_id, currency],
    ):
        catalog.costs.setdefault(row["product_id"], []).append(
            CostRow(row["id"], row["unit_cost"], row["effective_from"])
        )
    return catalog


def sold_in(item: Item, orders: OrdersOfRange) -> bool:
    """A sale can stand on two statements. Its units count once, where the first of them ends."""
    sources = orders.view.sources
    sales = {line.statement_id for line in item.lines if line.step == "sale"}
    first = min(sales, key=lambda one: (sources[one].end, sources[one].ref or "", str(one)), default=None)
    return first in orders.view.in_range


def day_of(item: Item) -> date | None:
    """The day of the order, or else the first day that the statement prints."""
    return item.sold_on or min((line.first_on for line in item.lines if line.first_on), default=None)


@dataclass
class _Row:
    codes: set[Code] = field(default_factory=set)
    net_sales: Figure = field(default_factory=Figure)
    contribution: Figure = field(default_factory=Figure)
    sold_items: int = 0
    units: int = 0
    without_quantity: int = 0
    without_cost: int = 0
    earlier: int = 0
    costs: Decimal = ZERO

    def add(self, item: Item, orders: OrdersOfRange, catalog: Catalog) -> None:
        now = orders.view.in_range
        found = calculate(line.part for line in item.lines if line.part and line.statement_id in now)
        self.net_sales += found.net_sales
        self.contribution += found.contribution
        if not sold_in(item, orders):
            self.earlier += any(line.step == "sale" and line.statement_id in now for line in item.lines)
            return
        self.sold_items += 1
        cost = catalog.cost_on((item.account_id, item.sku or ""), day_of(item))
        units = sum(order.quantity for order in item.orders) if item.orders else None
        self.units += units or 0
        self.without_quantity += units is None
        self.without_cost += cost is None
        if cost is not None and units is not None:
            self.costs += cost * units

    @property
    def state(self) -> CostState:
        if not self.sold_items:
            return "counted_earlier" if self.earlier else "not_sold"
        if self.without_cost:
            return "no_cost" if self.without_cost == self.sold_items else "partly"
        if self.without_quantity:
            return "no_quantity" if self.without_quantity == self.sold_items else "partly"
        return "known"


def _known(figure: Figure) -> Known:
    return Known(lowest=figure.lowest, highest=figure.highest, amount=figure.amount)


def _less(figure: Figure, costs: Decimal) -> Known:
    return _known(figure - Figure(costs, costs))


def build_products(
    orders: OrdersOfRange, catalog: Catalog, more_codes: Iterable[Code]
) -> tuple[list[Product], ProductTotals]:
    """`orders` are filled. `more_codes` are joined or have a cost, but may not be sold in the range."""
    rows: defaultdict[UUID | Code, _Row] = defaultdict(_Row)
    accounts = orders.view.accounts

    def row_of(code: Code) -> _Row:
        row = rows[catalog.product_of.get(code, code)]
        row.codes.add(code)
        return row

    unnamed = 0
    with money_context():
        for item in orders.found:
            if not any(line.statement_id in orders.view.in_range for line in item.lines):
                continue
            if item.sku is None:
                unnamed += sold_in(item, orders)
            else:
                row_of((item.account_id, item.sku)).add(item, orders, catalog)
        for code in more_codes:
            if code[0] in accounts:
                row_of(code)

        by_code: defaultdict[str, set[UUID | Code]] = defaultdict(set)
        for name, row in rows.items():
            for _, sku in row.codes:
                by_code[sku.casefold()].add(name)

        def listing(code: Code) -> Listing:
            marketplace, account = accounts[code[0]]
            return Listing(account_id=code[0], account=account, marketplace=marketplace, sku=code[1])

        def suggested(name: UUID | Code, row: _Row) -> Listing | None:
            mine = {account for account, _ in row.codes}
            for _, sku in sorted(row.codes, key=str):
                for other in sorted(by_code[sku.casefold()] - {name}, key=str):
                    for code in sorted(rows[other].codes, key=str):
                        if code[0] not in mine and code[1].casefold() == sku.casefold():
                            return listing(code)
            return None

        products = []
        for name, row in rows.items():
            codes = sorted(row.codes, key=lambda code: (accounts[code[0]], code[1]))
            products.append(
                Product(
                    id=name if isinstance(name, UUID) else None,
                    listings=[listing(code) for code in codes],
                    sold_items=row.sold_items,
                    units=row.units if row.sold_items > row.without_quantity else None,
                    items_without_quantity=row.without_quantity,
                    items_without_cost=row.without_cost,
                    items_counted_earlier=row.earlier,
                    net_sales=_known(row.net_sales),
                    contribution=_known(row.contribution),
                    product_costs=row.costs,
                    contribution_after_product_costs=(
                        _less(row.contribution, row.costs) if row.state == "known" else None
                    ),
                    cost_state=row.state,
                    costs=[
                        Cost(id=cost.id, unit_cost=cost.unit_cost, effective_from=cost.effective_from)
                        for cost in catalog.costs_of(codes[0])
                    ],
                    same_code_as=suggested(name, row),
                )
            )
        whole = figures_of([orders.view.sources[one] for one in orders.view.in_range]).contribution
        named = [sum((getattr(row.contribution, end) for row in rows.values()), ZERO) for end in ("lowest", "highest")]
        costs = sum((row.costs for row in rows.values()), ZERO)
        without_cost = sum(row.without_cost for row in rows.values())
        without_quantity = sum(row.without_quantity for row in rows.values())
        is_whole = bool(orders.view.in_range) and not (unnamed or without_cost or without_quantity)
        totals = ProductTotals(
            products_sold=sum(row.sold_items > 0 for row in rows.values()),
            contribution=_known(whole),
            # Each line has bounds of its own, so what is left of them is exact
            not_by_product=_known(Figure(whole.lowest - named[0], whole.highest - named[1])),
            product_costs=costs,
            contribution_after_product_costs=_less(whole, costs) if is_whole else None,
            items_without_product=unnamed,
            items_without_cost=without_cost,
            items_without_quantity=without_quantity,
            items_counted_earlier=sum(row.earlier for row in rows.values()),
            products_without_cost=sum(row.without_cost > 0 for row in rows.values()),
        )
    products.sort(key=lambda one: (not one.items_without_cost, -one.contribution.lowest, one.listings[0].sku))
    return products, totals


router = APIRouter(prefix="/v1/products", tags=["products"])


@router.get("")
def list_products(
    member: CurrentMember,
    from_date: Annotated[BusinessDate, Query(alias="from")],
    to_date: Annotated[BusinessDate, Query(alias="to")],
    marketplace: MarketplaceFilter = "all",
    currency: AskedCurrency = None,
) -> Products:
    check_range(from_date, to_date)
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        shown = shown_currency(cursor, member.organization_id, currency)
        orders = orders_of_range(cursor, member.organization_id, marketplace, shown, from_date, to_date, filled=True)
        catalog = load_catalog(cursor, member.organization_id, shown)
    products, totals = build_products(orders, catalog, catalog.product_of)
    return Products(
        period=Range(from_=from_date, to=to_date),
        marketplace=marketplace,
        currency=shown,
        statements=len(orders.view.in_range),
        totals=totals,
        products=products[:SHOWN],
        products_total=len(products),
        can_change=member.role != "viewer",
        latest_statement_on=max((source.end for source in orders.view.sources.values()), default=None),
    )


# What members say

Sku = Annotated[str, Field(min_length=1, max_length=100), AfterValidator(storable), AfterValidator(not_blank)]


class CodeInput(RequestBody):
    account_id: UUID
    sku: Sku

    @property
    def code(self) -> Code:
        return self.account_id, self.sku


class NewCost(CodeInput):
    unit_cost: Annotated[MoneyInput, AfterValidator(not_negative)]
    currency: CurrencyCode
    effective_from: BusinessDate
    replaces: UUID | None = None  # the cost from the same day that the person saw, if there was one


class Join(CodeInput):
    to: CodeInput | None  # null takes the code out of its product


def _lock(cursor: Cursor[dict[str, Any]], organization_id: UUID) -> None:
    """Changes to the products of one organization wait for each other."""
    cursor.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"products {organization_id}"])


def _listing(cursor: Cursor[dict[str, Any]], organization_id: UUID, code: Code) -> dict[str, Any]:
    """Only a code that stands on a saved report can have a product. Adds the row that remembers it."""
    asked = [organization_id, *code]
    found = cursor.execute(
        """select 1 from app.order_lines
             where organization_id = %s and marketplace_account_id = %s and marketplace_sku = %s
           union all select 1 from app.statement_lines l join app.statements s
             on s.organization_id = l.organization_id and s.id = l.statement_id
             where l.organization_id = %s and s.marketplace_account_id = %s and l.marketplace_sku = %s
           union all select 1 from app.quarantined_lines q join app.statements s
             on s.organization_id = q.organization_id and s.id = q.statement_id
             where q.organization_id = %s and s.marketplace_account_id = %s and q.marketplace_sku = %s
           limit 1""",
        [*asked, *asked, *asked],
    ).fetchone()
    if not found:
        raise AppError("This product code is on no saved report of the account. Reload the page.", 404)
    return _remember(cursor, organization_id, code)


def _remember(cursor: Cursor[dict[str, Any]], organization_id: UUID, code: Code) -> dict[str, Any]:
    asked = [organization_id, *code]
    cursor.execute(
        """insert into app.product_listings (organization_id, marketplace_account_id, marketplace_sku)
           values (%s, %s, %s) on conflict do nothing""",
        asked,
    )
    row = cursor.execute(
        """select id, product_id from app.product_listings
           where organization_id = %s and marketplace_account_id = %s and marketplace_sku = %s""",
        asked,
    ).fetchone()
    assert row
    return row


def _product(cursor: Cursor[dict[str, Any]], organization_id: UUID, code: Code) -> UUID:
    """The product of a code. Without one, a new product under the same code."""
    listing = _listing(cursor, organization_id, code)
    if listing["product_id"]:
        return UUID(str(listing["product_id"]))
    product = _new_product(cursor, organization_id, code[1])
    _set_product(cursor, organization_id, listing["id"], product)
    return product


def _new_product(cursor: Cursor[dict[str, Any]], organization_id: UUID, code: str) -> UUID:
    """Under the same name as its code, if no other product has it."""
    taken = {
        row["sku"]
        for row in cursor.execute(
            "select sku from app.products where organization_id = %s and starts_with(sku, %s)",
            [organization_id, code[:90]],
        )
    }
    name, number = code, 2
    while name in taken:
        name, number = f"{code[:90]} ({number})", number + 1
    row = cursor.execute(
        "insert into app.products (organization_id, sku) values (%s, %s) returning id", [organization_id, name]
    ).fetchone()
    assert row
    return UUID(str(row["id"]))


def _set_product(cursor: Cursor[dict[str, Any]], organization_id: UUID, listing: UUID, product: UUID | None) -> None:
    cursor.execute(
        "update app.product_listings set product_id = %s where organization_id = %s and id = %s",
        [product, organization_id, listing],
    )


def _void(connection: Connection, member: Member, cost: UUID) -> bool:
    row = connection.execute(
        """update app.product_costs set voided_at = now(), voided_by = %s
           where organization_id = %s and id = %s and voided_at is null returning id""",
        [member.user_id, member.organization_id, cost],
    ).fetchone()
    if row:
        event = "product.cost_taken_back"
        record(connection, member.organization_id, member.user_id, event, entity=("product_cost", cost))
    return row is not None


@router.post("/costs", status_code=201, responses={200: {"model": Cost, "description": "Already saved like this"}})
def save_cost(body: NewCost, member: CurrentMember, response: Response) -> Cost:
    """A cost from a day that already has one is a correction: the old one is taken back, and stays in the history."""
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        _lock(cursor, member.organization_id)
        today = cursor.execute("select app.uae_today() as today").fetchone()
        assert today
        if not date(2000, 1, 1) <= body.effective_from <= today["today"] + timedelta(days=366):
            raise AppError("The first day must be between the year 2000 and one year from now.", 422)
        product = _product(cursor, member.organization_id, body.code)
        live = cursor.execute(
            """select id, unit_cost, effective_from from app.product_costs
               where organization_id = %s and product_id = %s and currency = %s and effective_from = %s
                 and voided_at is null""",
            [member.organization_id, product, body.currency, body.effective_from],
        ).fetchone()
        if live and live["unit_cost"] == body.unit_cost:
            response.status_code = 200
            return Cost(**live)
        if (live["id"] if live else None) != body.replaces:
            raise AppError("Somebody changed the cost from this day. Reload the page and look at it again.", 409)
        if live:
            _void(connection, member, live["id"])
        saved = cursor.execute(
            """insert into app.product_costs
                 (organization_id, product_id, unit_cost, currency, effective_from, created_by)
               values (%s, %s, %s, %s, %s, %s) returning id, unit_cost, effective_from""",
            [member.organization_id, product, body.unit_cost, body.currency, body.effective_from, member.user_id],
        ).fetchone()
        assert saved
        event = "product.cost_saved"
        record(connection, member.organization_id, member.user_id, event, entity=("product_cost", saved["id"]))
    return Cost(**saved)


@router.post("/costs/{cost_id}/take-back", status_code=204)
def take_cost_back(cost_id: UUID, member: CurrentMember) -> None:
    """Doing it twice changes nothing."""
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        _lock(cursor, member.organization_id)
        known = cursor.execute(
            "select 1 from app.product_costs where organization_id = %s and id = %s", [member.organization_id, cost_id]
        ).fetchone()
        if not known:
            raise AppError("This cost was not found. Reload the page.", 404)
        _void(connection, member, cost_id)


ALWAYS = date(2000, 1, 1)


def save_costs(
    connection: Connection, member: Member, account_id: UUID, currency: str, rows: Iterable[dict[str, Any]]
) -> None:
    """From a list of costs, which names no day. The first cost of a product applies to all of its sales. A different
    one applies from today, so that the past does not change without anyone saying so."""
    with connection.cursor(row_factory=dict_row) as cursor:
        organization_id, today = member.organization_id, None
        for row in rows:
            if today is None:
                _lock(cursor, organization_id)
                found = cursor.execute("select app.uae_today() as today").fetchone()
                assert found
                today = found["today"]
            codes = [code for code in (row["sku"], row["cost"]["other_sku"]) if code]
            product = _product_of_codes(cursor, organization_id, account_id, codes)
            cost = Decimal(row["cost"]["unit_cost"])
            live = cursor.execute(
                """select id, unit_cost, effective_from from app.product_costs
                   where organization_id = %s and product_id = %s and currency = %s and voided_at is null
                     and effective_from <= %s
                   order by effective_from desc limit 1""",
                [organization_id, product, currency, today],
            ).fetchone()
            if live and live["unit_cost"] == cost:
                continue
            if live and live["effective_from"] == today:
                _void(connection, member, live["id"])
            saved = cursor.execute(
                """insert into app.product_costs
                     (organization_id, product_id, unit_cost, currency, effective_from, created_by)
                   values (%s, %s, %s, %s, %s, %s) returning id""",
                [organization_id, product, cost, currency, today if live else ALWAYS, member.user_id],
            ).fetchone()
            assert saved
            event = "product.cost_saved"
            record(connection, organization_id, member.user_id, event, entity=("product_cost", saved["id"]))


def _product_of_codes(
    cursor: Cursor[dict[str, Any]], organization_id: UUID, account_id: UUID, codes: list[str]
) -> UUID:
    """One product for the seller's own code and the marketplace's. A code that already has a product keeps it."""
    listings = [_remember(cursor, organization_id, (account_id, code)) for code in codes]
    known = next((listing["product_id"] for listing in listings if listing["product_id"]), None)
    product = UUID(str(known)) if known else _new_product(cursor, organization_id, codes[0])
    for listing in listings:
        if not listing["product_id"]:
            _set_product(cursor, organization_id, listing["id"], product)
    return product


def _has_costs(cursor: Cursor[dict[str, Any]], organization_id: UUID, product: UUID) -> bool:
    row = cursor.execute(
        """select 1 from app.product_costs where organization_id = %s and product_id = %s and voided_at is null
           limit 1""",
        [organization_id, product],
    ).fetchone()
    return row is not None


@router.post("/join", status_code=204)
def join_codes(body: Join, member: CurrentMember) -> None:
    """Two codes that are one product share its costs. Only a member says that they are."""
    if body.to and body.to.code == body.code:
        raise AppError("Choose another product code.", 422)
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        _lock(cursor, member.organization_id)
        listing = _listing(cursor, member.organization_id, body.code)
        product = _product(cursor, member.organization_id, body.to.code) if body.to else None
        if listing["product_id"] == product:
            return
        if body.to and listing["product_id"] and _has_costs(cursor, member.organization_id, listing["product_id"]):
            others = cursor.execute(
                """select 1 from app.product_listings
                   where organization_id = %s and product_id = %s and id <> %s limit 1""",
                [member.organization_id, listing["product_id"], listing["id"]],
            ).fetchone()
            if not others:  # its costs would belong to no code any more
                raise AppError("This product code has costs of its own. Take them back first, and then join it.", 409)
        _set_product(cursor, member.organization_id, listing["id"], product)
        event = "product.code_joined" if product else "product.code_separated"
        record(connection, member.organization_id, member.user_id, event, entity=("product_listing", listing["id"]))


def missing_costs(orders: OrdersOfRange, catalog: Catalog) -> tuple[set[Code], int]:
    """The codes that were sold without a cost on the day, and the number of sold items that name no product."""
    without: set[Code] = set()
    unnamed = 0
    for item in orders.found:
        if not sold_in(item, orders):
            continue
        if item.sku is None:
            unnamed += 1
        elif catalog.cost_on((item.account_id, item.sku), day_of(item)) is None:
            without.add((item.account_id, item.sku))
    return without, unnamed
