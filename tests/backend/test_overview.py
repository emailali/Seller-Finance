"""The figures of the Overview page, against the month that test_profit_errors.py works out by hand."""

from decimal import Decimal as D
from typing import get_args

import pytest
from app.analytics import Classification, line_type_of
from test_analytics import JANUARY, analytics
from test_balance import ORDER
from test_expenses import create
from test_held_rows import FILE, decide, done, reopen
from test_identification import NOON_NOTED, NOON_STATEMENT, ORDERS, SETTLEMENT
from test_importing import saved, transaction
from test_profit_errors import AMAZON, NOON, STATED, amazon, save_month
from test_validation import FACTS, LINES, line, noon, report

pytestmark = pytest.mark.usefixtures("held_as_before")

NAMES = ("net_sales_ex_vat", "marketplace_costs", "contribution_after_marketplace_costs", "expected_payout")


def overview(person, expected=200, **query):
    response = person.get("/v1/overview", params=JANUARY | query)
    assert response.status_code == expected, response.text
    return response.json()


def between(metric) -> tuple[str, str]:
    return metric["lowest"], metric["highest"]


def contribution(person) -> tuple[str, str]:
    return between(overview(person)["contribution_after_marketplace_costs"])


def test_the_month_by_hand(owner_browser):
    save_month(owner_browser)
    body = overview(owner_browser)
    assert {name: between(body[name]) for name in NAMES} == {
        "net_sales_ex_vat": ("1276.19", "1300.00"),
        "marketplace_costs": ("230.00", "240.95"),
        "contribution_after_marketplace_costs": ("1035.24", "1070.00"),
        "expected_payout": ("1017.50", "1017.50"),
    }
    assert [body[name]["amount"] for name in NAMES] == [None, None, None, "1017.50"], "a range is never one amount"
    assert {body[name]["status"] for name in NAMES} == {"incomplete"}
    assert body["net_sales_ex_vat"]["reasons"] == ["held_rows", "vat_unknown"]
    assert body["expected_payout"]["reasons"] == ["held_rows"], "a payout needs no VAT"
    assert [(step["key"], step["amount"], *between(step)) for step in body["payout_bridge"]] == [
        ("contribution", None, "1035.24", "1070.00"),
        ("vat_collected", None, "40.00", "63.81"),
        ("vat_on_fees", None, "-12.50", "-1.55"),
        ("before_reserves", "1097.50", "1097.50", "1097.50"),  # 1070 + 40 - 12.50, and 1035.24 + 63.81 - 1.55
        ("reserve_held", "-80.00", "-80.00", "-80.00"),
        ("reserve_released", "0.00", "0.00", "0.00"),
        ("adjustments", "0.00", "0.00", "0.00"),
        ("unmapped", "0.00", "0.00", "0.00"),
        ("payout", "1017.50", "1017.50", "1017.50"),
    ]
    assert (body["statements"], body["held_rows"], body["is_sample"]) == (2, 1, False)
    assert body["lines_without_vat_facts"] == 4, "three fees of Amazon and the sale of Noon"


def test_the_points_add_up_to_the_range(owner_browser):
    save_month(owner_browser)
    body = overview(owner_browser)
    assert [(point["from"], point["to"], *between(point["contribution"])) for point in body["points"]] == [
        ("2026-01-14", "2026-01-14", "609.05", "620.00"),  # 800 - 150 - 60 + 19.05, and 800 - 142.86 - 57.14 + 20
        ("2026-01-31", "2026-01-31", "426.19", "450.00"),
    ]
    for of_point, of_range in (("sales", NAMES[0]), ("marketplace_costs", NAMES[1]), ("contribution", NAMES[2])):
        for end in ("lowest", "highest"):
            assert sum(D(point[of_point][end]) for point in body["points"]) == D(body[of_range][end]), of_point


def agrees_with_analytics(person, **query) -> None:
    here, there = overview(person, **query), analytics(person, **query)["figures"]
    assert here["expected_payout"]["amount"] == there["net_payout"]["amount"]
    assert here["expected_payout"]["status"] == there["net_payout"]["status"]
    steps = {step["key"]: step for step in here["payout_bridge"]}
    withheld = D(there["vat"]["withheld"])
    collected = [D(there["vat"][f"on_sales_{end}"]) - withheld for end in ("lowest", "highest")]
    assert [D(end) for end in between(steps["vat_collected"])] == collected
    on_fees = [-D(there["vat"][f"on_fees_{end}"]) for end in ("highest", "lowest")]
    assert [D(end) for end in between(steps["vat_on_fees"])] == on_fees


def test_both_pages_tell_the_same(owner_browser):
    save_month(owner_browser)
    for marketplace in ("all", "amazon_ae", "noon"):
        agrees_with_analytics(owner_browser, marketplace=marketplace)
    assert overview(owner_browser, marketplace="noon")["expected_payout"]["amount"] == "447.50"


def test_a_statement_counts_on_the_day_it_ends_only(owner_browser):
    """One ends on 14 January, and the other on 31 January."""
    save_month(owner_browser)
    for first, last, payout in [
        ("2026-01-14", "2026-01-14", "570.00"),
        ("2026-01-01", "2026-01-30", "570.00"),
        ("2026-01-15", "2026-01-31", "447.50"),
        ("2026-01-15", "2026-01-30", "0.00"),
    ]:
        days = {"from": first, "to": last}
        assert overview(owner_browser, **days)["expected_payout"]["amount"] == payout, days
        agrees_with_analytics(owner_browser, **days)
        flags = owner_browser.get("/v1/advisor/flags", params=days).json()
        waiting = [flag["count"] for flag in flags if flag["kind"] == "unconfirmed_payout"]
        assert waiting == ([1] if payout != "0.00" else []), days


def test_the_demo_report_with_vat_that_the_marketplace_kept(owner_browser):
    kept = line("Order", "ItemWithheldTax", "MarketplaceFacilitatorVAT-Principal", "-5.00")
    saved(owner_browser, report(SETTLEMENT, [FACTS, *LINES, kept]))
    agrees_with_analytics(owner_browser)
    assert contribution(owner_browser) == ("85.00", "85.71")


# Decisions by hand


IN_CONTRIBUTION = {
    "sale", "refunds", "rebates", "shipping_credits",
    "commission", "fulfilment", "storage", "advertising", "other_fees",
}  # fmt: skip


@pytest.mark.parametrize("what", [name for name in get_args(Classification) if name != "left_out"])
def test_a_decision_counts_where_the_member_put_it(owner_browser, what):
    """100 of sales and 15 of fees, whose VAT is unknown. Then 3.25 by hand, which is 3.10 without VAT."""
    upload, _ = saved(owner_browser, FILE)
    assert contribution(owner_browser) == ("85.00", "85.71")
    done(decide(owner_browser, upload, 7, what=what))
    assert contribution(owner_browser) == (("88.10", "88.96") if what in IN_CONTRIBUTION else ("85.00", "85.71"))
    assert overview(owner_browser)["expected_payout"]["amount"] == "85.75"
    agrees_with_analytics(owner_browser)
    done(reopen(owner_browser, upload, 7))
    assert contribution(owner_browser) == ("85.00", "85.71")


def test_a_typed_amount_counts_too(owner_browser):
    upload, _ = saved(owner_browser, FILE)
    done(decide(owner_browser, upload, 9, what="sale", amount="21.00"))
    assert contribution(owner_browser) == ("105.00", "106.71")
    agrees_with_analytics(owner_browser)


def test_the_same_row_lands_in_the_same_place_by_hand_and_from_the_report():
    assert line_type_of("noon", "shipping_credits") == "adjustment"  # as in lines.py
    assert line_type_of("amazon_ae", "shipping_credits") == "sale"
    assert line_type_of("noon", "left_out") is None


# Status


def test_a_gap_is_a_discrepancy_on_every_figure(owner_browser):
    saved(owner_browser, amazon(facts=STATED | {"total-amount": "600.00"}))
    body = overview(owner_browser)
    assert {body[name]["status"] for name in NAMES} == {"discrepancy"}
    assert body["net_sales_ex_vat"]["reasons"] == ["discrepancy", "held_rows"]
    assert body["net_sales_ex_vat"]["amount"] == "800.00", "Amazon states the VAT on these sales"


def test_without_a_total_nothing_is_matched(owner_browser):
    saved(owner_browser, report(NOON_STATEMENT, [noon("Fee", "", "-10.00", "-0.50", "-10.50")], ","), "noon")
    costs = overview(owner_browser)["marketplace_costs"]
    assert (costs["amount"], costs["status"], costs["reasons"]) == ("10.00", "complete", ["cannot_check"])


def test_a_matched_statement(owner_browser):
    rows = [row for row in AMAZON if row["amount"] in ("1000.00", "50.00")]
    saved(owner_browser, amazon(*rows, facts=FACTS | {"total-amount": "1050.00"}))
    sales = overview(owner_browser)["net_sales_ex_vat"]
    assert (sales["amount"], sales["status"], sales["reasons"]) == ("1000.00", "matched", [])
    # A second statement that nothing can check. Each point keeps the status of its own statement
    noon_fee = noon("Fee", "", "-10.00", "-0.50", "-10.50")
    saved(owner_browser, report(NOON_STATEMENT, [noon_fee], ","), "noon")
    body = overview(owner_browser)
    assert [(point["to"], point["status"]) for point in body["points"]] == [
        ("2026-01-14", "matched"),
        ("2026-01-31", "complete"),
    ]
    assert body["net_sales_ex_vat"]["status"] == "complete"


# What does not count


def test_an_empty_range_is_no_zero_result(owner_browser):
    body = overview(owner_browser)
    assert (body["statements"], body["points"], body["latest_statement_on"]) == (0, [], None)
    assert {body[name]["status"] for name in NAMES} == {"incomplete"}
    assert body["expected_payout"]["reasons"] == ["no_statement"]
    save_month(owner_browser)
    later = overview(owner_browser, **{"from": "2026-02-01", "to": "2026-02-28"})
    assert (later["statements"], later["latest_statement_on"]) == (0, "2026-01-31")


def test_the_same_money_counts_once(owner_browser):
    saved(owner_browser, report(NOON_STATEMENT, [NOON], ","), "noon")
    before = overview(owner_browser)
    saved(owner_browser, report(NOON_NOTED, [transaction("2026-01-31")], ","), "noon")
    assert overview(owner_browser) == before


def test_orders_and_expenses_change_no_figure(owner_browser):
    save_month(owner_browser)
    before = overview(owner_browser)
    saved(owner_browser, report(ORDERS, [ORDER]))
    create(owner_browser, date="2026-01-10")
    after = overview(owner_browser)
    assert {name: after[name]["lowest"] for name in NAMES} == {name: before[name]["lowest"] for name in NAMES}


def test_nobody_sees_another_organization(owner_browser, browser, new_organization):
    save_month(owner_browser)
    new_organization("Other shop", "stranger@example.com")
    stranger = browser()
    stranger.sign_in("stranger@example.com")
    assert overview(stranger)["statements"] == 0
    assert browser().get("/v1/overview", params=JANUARY).status_code == 401


@pytest.mark.parametrize("query", [{"from": "2026-02-01"}, {"from": "x"}, {"marketplace": "ebay"}])
def test_wrong_questions(owner_browser, query):
    assert isinstance(overview(owner_browser, 422, **query)["detail"], str)
