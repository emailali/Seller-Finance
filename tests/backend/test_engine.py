"""The calculation core, against figures that were worked out by hand."""

import random
from dataclasses import replace
from decimal import Decimal as D
from decimal import FloatOperation, localcontext

import pytest
from app.engine import Evidence, Figure, SavedLine, bridge, calculate, status_of
from app.money import format_money
from app.vat import split
from test_identification import NOON_STATEMENT
from test_importing import FILE, saved
from test_validation import noon, report


def net(kind, amount, marketplace="amazon_ae"):
    return SavedLine(marketplace, kind, D(amount), D(amount))


def vat(amount, marketplace="amazon_ae"):
    return SavedLine(marketplace, "vat", D(amount), D(0))


def unknown(kind, amount, marketplace="amazon_ae"):
    return SavedLine(marketplace, kind, D(amount))


MONTH = [
    net("sale", "1000.00"),
    vat("50.00"),
    net("refund", "-200.00"),
    vat("-10.00"),
    net("fee", "-150.00"),
    net("fee", "20.00"),  # a commission given back
    vat("-7.50", "noon"),
    SavedLine("noon", "fee", D("-10.50"), D("-10.00"), vat_is_derived=True),
    net("reserve_held", "-80.00"),
    net("reserve_released", "60.00"),
    unknown("adjustment", "-12.25"),
]


def test_a_month_by_hand():
    found = calculate(MONTH)
    assert {name: getattr(found, name).amount for name in vars(found) if name != "lines"} == {
        "net_sales": D(800),  # 1000 - 200. Refunds lower the sales
        "marketplace_costs": D(140),  # 150 - 20 + 10
        "contribution": D(660),
        "vat_collected": D(40),  # 50 - 10
        "vat_on_fees": D(8),  # 7.50 + 0.50
        "reserve_held": D(80),
        "reserve_released": D(60),
        "adjustments": D("-12.25"),
        "expected_payout": D("659.75"),
    }
    assert found.lines == len(MONTH)
    assert bridge(found) == [
        ("contribution", D(660)),
        ("vat_collected", D(40)),
        ("vat_on_fees", D(-8)),
        ("reserve_held", D(-80)),
        ("reserve_released", D(60)),
        ("adjustments", D("-12.25")),
        ("payout", D("659.75")),
    ]


def test_neither_vat_nor_a_reserve_changes_the_contribution():
    before = calculate(MONTH).contribution
    more = [*MONTH, vat("500"), vat("-90", "noon"), net("reserve_held", "-300"), unknown("adjustment", "44")]
    assert calculate(more).contribution == before


def test_an_unknown_vat_gives_a_range_and_never_an_amount():
    found = calculate([net("sale", "100.00"), vat("5.00"), unknown("fee", "-10.50")])
    assert found.net_sales.amount == D(100)
    assert (found.marketplace_costs.lowest, found.marketplace_costs.highest) == (D(10), D("10.50"))
    assert (found.contribution.lowest, found.contribution.highest) == (D("89.50"), D(90))
    assert (found.vat_on_fees.lowest, found.vat_on_fees.highest) == (D(0), D("0.50"))
    assert found.marketplace_costs.amount is found.contribution.amount is None
    assert found.expected_payout.amount == D("94.50"), "the payout needs no VAT"
    assert bridge(found) is None


def test_the_range_holds_the_truth():
    """Lines with a known VAT, of which some are then hidden. The seed makes a failure repeatable."""
    chance = random.Random(19)
    for _ in range(300):
        true: list[SavedLine] = []
        for _ in range(chance.randrange(1, 12)):
            kind = chance.choice(["sale", "refund", "fee"])
            gross = D(chance.randrange(-99_999, 99_999)) / 100
            true.append(SavedLine("noon", kind, gross, chance.choice([gross, split(gross).ex_vat])))
        shown = [replace(line, amount_ex_vat=None) if chance.random() < 0.5 else line for line in true]
        exact, found = calculate(true), calculate(shown)
        for name in ("net_sales", "marketplace_costs", "contribution", "vat_collected", "vat_on_fees"):
            figure = getattr(found, name)
            assert figure.lowest <= getattr(exact, name).amount <= figure.highest, name
        assert found.expected_payout == exact.expected_payout
        assert bridge(exact)[-1] == ("payout", sum(line.amount_inc_vat for line in true))


def test_no_precision_is_lost():
    many = calculate([net("sale", "0.0001")] * 10_000 + [net("sale", "99999999999999.9999")])
    assert many.net_sales.amount == D("100000000000000.9999")
    with localcontext(prec=5):
        assert calculate([net("sale", "1234567.89")]).net_sales.amount == D("1234567.89")
    assert format_money(calculate([net("fee", "1.005")]).contribution.amount) == "1.01"


def test_a_float_is_refused():
    with pytest.raises((FloatOperation, TypeError)):
        calculate([SavedLine("noon", "sale", 0.1, D("0.1"))])
    with pytest.raises((FloatOperation, TypeError)):
        calculate([SavedLine("noon", "sale", D("0.1"), 0.1)])


EXACT, ESTIMATED, RANGE = Figure(D(1), D(1)), Figure(D(1), D(1), True), Figure(D(1), D(2))


@pytest.mark.parametrize(
    ("figure", "lines", "held", "balances", "status"),
    [
        (EXACT, 1, 0, ["passed"], "matched"),
        (EXACT, 1, 0, ["passed", "not_possible"], "complete"),
        (EXACT, 1, 0, ["not_possible"], "complete"),
        (EXACT, 1, 0, [], "complete"),
        (ESTIMATED, 1, 0, ["passed"], "estimated"),
        (RANGE, 1, 0, ["passed"], "incomplete"),
        (EXACT, 1, 1, ["passed"], "incomplete"),
        (ESTIMATED, 1, 1, ["passed"], "incomplete"),
        (EXACT, 0, 0, ["passed"], "incomplete"),
        (EXACT, 1, 0, ["passed", "failed"], "discrepancy"),
        (RANGE, 1, 1, ["failed"], "discrepancy"),
    ],
)
def test_the_first_status_that_applies_wins(figure, lines, held, balances, status):
    assert status_of(figure, lines, Evidence(held, balances)) == status


def test_an_estimate_marks_only_the_figures_that_it_is_in():
    found = calculate(MONTH)
    assert not found.net_sales.is_estimated and not found.expected_payout.is_estimated
    assert found.marketplace_costs.is_estimated and found.contribution.is_estimated and found.vat_on_fees.is_estimated


def test_no_lines_are_not_a_complete_zero():
    found = calculate([])
    assert status_of(found.net_sales, found.lines, Evidence()) == "incomplete"


# From files, through the database, to the figures


def figures_of(owner, organization_id):
    rows = owner.execute(
        """select a.marketplace, l.line_type, l.amount_inc_vat, l.amount_ex_vat, coalesce(l.vat_source = 'derived', false)
           from app.statement_lines l join app.statements s on s.id = l.statement_id
           join app.marketplace_accounts a on a.id = s.marketplace_account_id
           where s.organization_id = %s and s.superseded_at is null""",
        [organization_id],
    )
    return calculate(SavedLine(*row) for row in rows)


def test_saved_reports_give_the_figures(owner_browser, owner):
    upload, _ = saved(owner_browser, FILE)
    saved(owner_browser, report(NOON_STATEMENT, [noon("Fee", "", "-10.00", "-0.50", "-10.50")], ","), "noon")
    ((organization_id,),) = owner.execute(
        "select organization_id from app.upload_batches where id = %s", [upload]
    ).fetchall()
    found = figures_of(owner, organization_id)
    assert (found.net_sales.amount, found.vat_collected.amount) == (D(100), D(5))
    assert (found.marketplace_costs.lowest, found.marketplace_costs.highest) == (D("24.29"), D(25))
    assert found.expected_payout.amount == D(72)  # 82.50 from Amazon, less 10.50 from Noon
