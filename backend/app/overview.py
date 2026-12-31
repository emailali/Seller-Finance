"""The figures of the Overview page: net sales, what the marketplace costs, the contribution and the way to the payout.

They come from the same statements as the Analytics page, so both pages show the same payout. While the VAT of a line is
not known, a figure has a lowest and a highest value and no amount. The contribution is before product costs and
expenses, so it is never called a profit.
"""

from collections.abc import Sequence
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from app.analytics import Range, Source, Sums, by_end, check_range, choose, fill, load_sources
from app.currencies import AskedCurrency, shown_currency
from app.engine import Figure, Figures, Status, bridge, calculate
from app.expenses import BusinessDate
from app.money import Money
from app.sessions import CurrentMember

MarketplaceFilter = Literal["all", "amazon_ae", "noon"]
Warned = Literal["discrepancy", "held_rows", "vat_unknown", "vat_estimated", "cannot_check", "no_statement"]
BridgeKey = Literal[
    "contribution",
    "vat_collected",
    "vat_on_fees",
    "before_reserves",
    "reserve_held",
    "reserve_released",
    "adjustments",
    "unmapped",
    "payout",
]


class Between(BaseModel):
    lowest: Money
    highest: Money


class Metric(Between):
    amount: Money | None  # null while only the range is known
    status: Status
    reasons: list[Warned]  # every reason why it is not "matched"


class OverviewPoint(BaseModel):
    from_: date = Field(serialization_alias="from")
    to: date
    sales: Between
    marketplace_costs: Between
    contribution: Between
    status: Status


class BridgeStep(Between):
    key: BridgeKey
    amount: Money | None  # as it changes the payout


class Overview(BaseModel):
    period: Range
    marketplace: MarketplaceFilter
    currency: str  # of every amount here
    is_sample: Literal[False] = False
    statements: int
    latest_statement_on: date | None  # in any range
    lines_without_vat_facts: int
    held_rows: int
    net_sales_ex_vat: Metric
    marketplace_costs: Metric  # without VAT. A positive number is a cost
    contribution_after_marketplace_costs: Metric  # before product costs and expenses
    expected_payout: Metric  # the net payout of the Analytics page
    points: list[OverviewPoint]
    points_are_months: bool
    payout_bridge: list[BridgeStep]


def figures_of(sources: Sequence[Source]) -> Figures:
    return calculate(part for source in sources if source.counts for part in source.parts)


def metric(figure: Figure, sums: Sums) -> Metric:
    is_known = figure.amount is not None
    balances = {source.checks.overall for source in sums.counted}
    said: dict[Warned, bool] = {
        "discrepancy": "failed" in balances,
        "held_rows": sums.held_rows > 0,
        "vat_unknown": not is_known,
        "vat_estimated": is_known and figure.is_estimated,
        "cannot_check": "not_possible" in balances,
        "no_statement": not sums.counted,
    }
    return Metric(
        amount=figure.amount,
        lowest=figure.lowest,
        highest=figure.highest,
        status=sums.status(is_known=is_known, is_estimated=figure.is_estimated),
        reasons=[reason for reason, applies in said.items() if applies],
    )


def _between(figure: Figure) -> Between:
    return Between(lowest=figure.lowest, highest=figure.highest)


def build(
    period: tuple[date, date],
    marketplace: MarketplaceFilter,
    currency: str,
    now: Sequence[Source],
    latest: date | None,
) -> Overview:
    sums, found = Sums(now), figures_of(now)
    groups, by_month = by_end([source for source in now if source.counts])
    points = []
    for first, last, members in groups:
        part = figures_of(members)
        points.append(
            OverviewPoint(
                from_=first,
                to=last,
                sales=_between(part.net_sales),
                marketplace_costs=_between(part.marketplace_costs),
                contribution=_between(part.contribution),
                status=metric(part.contribution, Sums(members)).status,
            )
        )
    return Overview(
        period=Range(from_=period[0], to=period[1]),
        marketplace=marketplace,
        currency=currency,
        statements=len(sums.counted),
        latest_statement_on=latest,
        lines_without_vat_facts=sum(source.unknown_lines for source in sums.counted),
        held_rows=sums.held_rows,
        net_sales_ex_vat=metric(found.net_sales, sums),
        marketplace_costs=metric(found.marketplace_costs, sums),
        contribution_after_marketplace_costs=metric(found.contribution, sums),
        expected_payout=metric(found.expected_payout, sums),
        points=points,
        points_are_months=by_month,
        payout_bridge=[
            BridgeStep.model_validate(
                {"key": key, "amount": step.amount, "lowest": step.lowest, "highest": step.highest}
            )
            for key, step in bridge(found)
        ],
    )


router = APIRouter(prefix="/v1/overview", tags=["overview"])


@router.get("")
def get_overview(
    member: CurrentMember,
    from_date: Annotated[BusinessDate, Query(alias="from")],
    to_date: Annotated[BusinessDate, Query(alias="to")],
    marketplace: MarketplaceFilter = "all",
    currency: AskedCurrency = None,
) -> Overview:
    check_range(from_date, to_date)
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        shown = shown_currency(cursor, member.organization_id, currency)
        everything = load_sources(cursor, member.organization_id, marketplace, shown)
        choose(everything)
        now = [source for source in everything if from_date <= source.end <= to_date]
        fill(cursor, member.organization_id, now)
    latest = max((source.end for source in everything if source.counts), default=None)
    return build((from_date, to_date), marketplace, shown, now, latest)
