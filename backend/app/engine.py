"""Works out the figures of FINANCIAL_ENGINE_SPEC.md from saved lines. Pure logic, without files or the database.

A figure is never guessed. If the VAT of a line is not known, its net amount lies between the amount without 5% VAT and
the whole amount. The figure then has a lowest and a highest value, and `amount` is None.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from app.lines import LineType
from app.marketplace_accounts import Marketplace
from app.money import money_context
from app.vat import ZERO, split

Status = Literal["discrepancy", "incomplete", "estimated", "matched", "complete"]
Balance = Literal["passed", "failed", "not_possible"]


@dataclass(frozen=True)
class SavedLine:
    """A row of app.statement_lines. Money in is positive."""

    marketplace: Marketplace
    line_type: LineType
    amount_inc_vat: Decimal
    amount_ex_vat: Decimal | None = None  # None if the VAT is not known
    vat_is_derived: bool = False


@dataclass(frozen=True)
class Figure:
    lowest: Decimal = ZERO
    highest: Decimal = ZERO
    is_estimated: bool = False
    """VAT that was split off at a rate is in it."""

    @property
    def amount(self) -> Decimal | None:
        return self.lowest if self.lowest == self.highest else None

    def __add__(self, other: "Figure") -> "Figure":
        return Figure(self.lowest + other.lowest, self.highest + other.highest, self.is_estimated or other.is_estimated)

    def __neg__(self) -> "Figure":
        return Figure(-self.highest, -self.lowest, self.is_estimated)

    def __sub__(self, other: "Figure") -> "Figure":
        return self + -other


@dataclass(frozen=True)
class Evidence:
    """What is known about the statements that the lines come from."""

    held_rows: int = 0
    balances: Collection[Balance] = ()


@dataclass(frozen=True)
class Figures:
    net_sales: Figure  # without VAT, less refunds
    marketplace_costs: Figure  # without VAT. A positive number is a cost
    contribution: Figure  # before COGS and expenses. It is not a profit
    vat_collected: Figure
    vat_on_fees: Figure  # a positive number is a cost
    reserve_held: Figure  # a positive number is money that the marketplace keeps for now
    reserve_released: Figure
    adjustments: Figure  # as printed. In the payout, and not in the contribution
    expected_payout: Figure
    lines: int


@dataclass
class _Sums:
    net: Figure = field(default_factory=Figure)
    vat: Figure = field(default_factory=Figure)

    def add(self, line: SavedLine) -> None:
        net = _net(line)
        self.net += net
        self.vat += Figure(line.amount_inc_vat, line.amount_inc_vat) - net


def _net(line: SavedLine) -> Figure:
    if line.amount_ex_vat is not None:
        return Figure(line.amount_ex_vat, line.amount_ex_vat, line.vat_is_derived)
    without = split(line.amount_inc_vat).ex_vat or ZERO
    return Figure(min(without, line.amount_inc_vat), max(without, line.amount_inc_vat))


def calculate(lines: Iterable[SavedLine]) -> Figures:
    """Rounds nothing. The lines are already rounded, and the API rounds each figure once."""
    sales, fees = _Sums(), _Sums()
    cash: dict[str, Decimal] = {"reserve_held": ZERO, "reserve_released": ZERO, "adjustment": ZERO}
    payout, count = ZERO, 0
    with money_context():
        for line in lines:
            count += 1
            payout += line.amount_inc_vat
            if line.line_type in ("sale", "refund"):
                sales.add(line)
            elif line.line_type == "fee":
                fees.add(line)
            elif line.line_type == "vat":
                # Amazon prints the VAT on sales on lines of its own, and Noon the VAT on its fees.
                (sales if line.marketplace == "amazon_ae" else fees).add(line)
            else:
                cash[line.line_type] += line.amount_inc_vat
        held, released, adjusted = (Figure(amount, amount) for amount in cash.values())
        return Figures(
            net_sales=sales.net,
            marketplace_costs=-fees.net,
            contribution=sales.net + fees.net,
            vat_collected=sales.vat,
            vat_on_fees=-fees.vat,
            reserve_held=-held,
            reserve_released=released,
            adjustments=adjusted,
            expected_payout=Figure(payout, payout),
            lines=count,
        )


def status_of(figure: Figure, lines: int, evidence: Evidence) -> Status:
    """The first that applies, in the approved order (D6). Each figure has a status of its own."""
    if "failed" in evidence.balances:
        return "discrepancy"
    if figure.amount is None or evidence.held_rows or not lines:
        return "incomplete"
    if figure.is_estimated:
        return "estimated"
    return "matched" if set(evidence.balances) == {"passed"} else "complete"


def bridge(figures: Figures) -> list[tuple[str, Decimal]] | None:
    """From the contribution to the payout. None while a step is unknown. An explanation, and no proof of profit."""
    signed = (
        ("contribution", figures.contribution),
        ("vat_collected", figures.vat_collected),
        ("vat_on_fees", -figures.vat_on_fees),
        ("reserve_held", -figures.reserve_held),
        ("reserve_released", figures.reserve_released),
        ("adjustments", figures.adjustments),
    )
    steps = [(name, figure.amount) for name, figure in signed if figure.amount is not None]
    if len(steps) < len(signed):
        return None
    with money_context():
        total = sum((amount for _, amount in steps), ZERO)
    if total != figures.expected_payout.amount:
        raise RuntimeError("The bridge does not lead to the payout")
    return [*steps, ("payout", total)]
