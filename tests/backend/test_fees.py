"""Fees and refunds (Day 25). The figures were worked out by hand, and all of them are invented."""

from decimal import Decimal as D

import pytest
from test_analytics import JANUARY, analytics
from test_held_rows import decide, done, reopen
from test_identification import NOON_STATEMENT, SETTLEMENT
from test_importing import saved
from test_lifecycle import STATEMENT
from test_profit_errors import amazon, save_month
from test_validation import FACTS, line, noon, report

pytestmark = pytest.mark.usefixtures("held_as_before")


def fees(person, expected=200, **query):
    response = person.get("/v1/fees", params=JANUARY | query)
    assert response.status_code == expected, response.text
    return response.json()


def sales(*rates, sku="CUP", sold="200.00", first=1):
    """One order for each commission, each with a price of its own."""
    return [
        row
        for number, charged in enumerate(rates, first)
        for row in (
            line("Order", "ItemPrice", "Principal", sold, order_id=f"404-{number}", sku=sku),
            line("Order", "ItemFees", "Commission", f"-{charged}", order_id=f"404-{number}", sku=sku),
        )
    ]


def settlement(*rows, total="1.00"):
    return report(SETTLEMENT, [FACTS | {"total-amount": total}, *rows])


def test_the_month_by_hand(owner_browser):
    save_month(owner_browser)
    body = fees(owner_browser)
    assert {key: body[key] for key in ("gross_sales", "fees", "fees_percent", "charged", "given_back")} == {
        "gross_sales": "1500.00", "fees": "240.00", "fees_percent": "16.0", "charged": "260.00", "given_back": "20.00",
    }  # fmt: skip
    assert (body["refunds"], body["refunds_percent"], body["vat_on_fees"]) == ("200.00", "13.3", "2.50")
    assert [
        (n["group"], n["marketplace"], n["name"], n["charged"], n["given_back"], n["amount"], n["lines"])
        for n in body["names"]
    ] == [
        ("commission", "amazon_ae", "Commission", "150.00", "20.00", "130.00", 2),
        ("fulfilment", "amazon_ae", "FBAPerUnitFulfillmentFee", "60.00", "0.00", "60.00", 1),
        ("commission", "noon", "Referral fee", "50.00", "0.00", "50.00", 1),
    ]
    (refund,) = body["refunded_products"]
    assert (refund["sku"], refund["items"], refund["sold"], refund["refunded"], refund["fees_given_back"]) == (
        "CUP", 1, "1000.00", "200.00", "20.00",
    )  # fmt: skip
    assert refund["percent_of_sales"] == "20.0"


def agrees_with_analytics(person, **query):
    here, there = fees(person, **query), analytics(person, **query)
    shown = {one["key"]: one["amount"] for one in there["deductions"]}
    for group in here["groups"]:
        assert group["amount"] == shown[group["key"]]
        assert D(group["amount"]) == sum(D(n["amount"]) for n in here["names"] if n["group"] == group["key"])
        assert D(group["amount"]) == sum(D(point["groups"][group["key"]]) for point in here["points"])
    assert here["fees_percent"] == there["figures"]["fee_drag"]["percent"]
    assert here["gross_sales"] == there["figures"]["gross_sales"]["amount"]
    assert here["refunds"] == shown["refunds"]
    assert D(here["refunds"]) == sum(D(one["refunded"]) for one in here["refunded_products"])
    assert D(here["fees"]) == D(here["charged"]) - D(here["given_back"])
    return here


@pytest.mark.parametrize("marketplace", ["all", "amazon_ae", "noon"])
def test_it_is_the_same_money_as_in_analytics(owner_browser, marketplace):
    save_month(owner_browser)
    agrees_with_analytics(owner_browser, marketplace=marketplace)


def test_a_fee_that_a_member_explained(owner_browser):
    upload, _ = saved(owner_browser, amazon())
    done(decide(owner_browser, upload, 11, what="advertising"))
    body = agrees_with_analytics(owner_browser)
    (named,) = [n for n in body["names"] if n["is_by_hand"]]
    assert (named["group"], named["name"], named["charged"], named["given_back"]) == (
        "advertising",
        None,
        "0.00",
        "3.25",
    )


def test_a_decision_that_was_taken_back_counts_nowhere(owner_browser):
    upload, _ = saved(owner_browser, amazon())
    done(decide(owner_browser, upload, 11, what="advertising"))
    done(reopen(owner_browser, upload, 11))
    assert [n for n in agrees_with_analytics(owner_browser)["names"] if n["is_by_hand"]] == []


def test_a_refund_two_weeks_after_the_sale(owner_browser):
    """What the first statement gave back belongs to that statement."""
    credit = line("Order", "ItemFees", "Commission", "7.00")
    saved(owner_browser, settlement(line("Order", "ItemPrice", "Principal", "200.00"), credit))
    later = FACTS | {
        "settlement-id": "S-2", "settlement-start-date": "01.02.2026 00:00:00 UTC", "total-amount": "-90.00",
        "settlement-end-date": "14.02.2026 00:00:00 UTC", "deposit-date": "16.02.2026 00:00:00 UTC",
    }  # fmt: skip
    rows = [
        line("Refund", "ItemPrice", "Principal", "-100.00", settlement_id="S-2", posted_date="05.02.2026"),
        line("Refund", "ItemFees", "Commission", "10.00", settlement_id="S-2", posted_date="05.02.2026"),
    ]
    saved(owner_browser, report(SETTLEMENT, [later, *rows]))
    (row,) = agrees_with_analytics(owner_browser, **{"from": "2026-02-01", "to": "2026-02-28"})["refunded_products"]
    assert (row["refunded"], row["fees_given_back"], row["sold"]) == ("100.00", "10.00", "0.00")


def test_a_refund_that_names_no_order(owner_browser):
    rows = [*sales("30.00"), line("Refund", "ItemPrice", "Principal", "-20.00", order_id="", sku="")]
    saved(owner_browser, settlement(*rows))
    (row,) = agrees_with_analytics(owner_browser)["refunded_products"]
    assert (row["account"], row["sku"], row["refunded"]) == (None, None, "20.00")


def test_a_commission_that_is_not_the_usual_one(owner_browser):
    saved(owner_browser, settlement(*sales("30.00", "30.00", "30.00", "34.00", "28.00", "31.98")))
    body = fees(owner_browser)
    assert [(u["order_ref"], u["percent"], u["usual_percent"], u["difference"]) for u in body["unusual"]] == [
        ("404-4", "17.0", "15.0", "4.00"),
        ("404-5", "14.0", "15.0", "-2.00"),
    ], "0.99 points is too little to tell"
    assert (body["unusual_total"], body["unusual_above"], body["compared_items"]) == (2, "4.00", 6)


@pytest.mark.parametrize(
    "rows",
    [
        sales("30.00", "60.00"),  # two cannot tell which one is usual
        [*sales("30.00", "30.00"), *sales("60.00", sku="LAMP", first=3)],  # another product
        [*sales("30.00", "30.00", "60.00"), line("Refund", "ItemPrice", "Principal", "-9.00", order_id="404-3")],
        [*sales("30.00", "30.00", "60.00"), line("Order", "ItemPrice", "Eid Surprise", "3.25", order_id="404-3")],
        sales("0.30", "0.30", "0.60", sold="2.00"),  # 15 points, and only 0.30
    ],
)
def test_what_is_not_compared(owner_browser, rows):
    saved(owner_browser, settlement(*rows))
    assert fees(owner_browser)["unusual"] == []


def test_two_shops_are_not_compared(owner_browser):
    saved(owner_browser, settlement(*sales("30.00", "30.00", "30.00")))
    more = [noon("Order", "200.00", "-60.00", "", "140.00", **{"Order Nr": "NAE1"})]
    saved(owner_browser, report(NOON_STATEMENT, more, ","), "noon")
    body = fees(owner_browser)
    assert (body["unusual"], body["compared_items"]) == ([], 3)


def test_only_the_range(owner_browser):
    saved(owner_browser, STATEMENT)
    body = fees(owner_browser, **{"from": "2026-02-01", "to": "2026-02-28"})
    assert (body["statements"], body["fees"], body["fees_percent"], body["names"]) == (0, "0.00", None, [])
    assert (body["refunded_products"], body["points"], body["latest_statement_on"]) == ([], [], "2026-01-14")
    fees(owner_browser, 422, **{"from": "2026-02-28", "to": "2026-02-01"})


def test_nobody_sees_the_fees_of_another_organization(owner_browser, browser, new_organization):
    save_month(owner_browser)
    new_organization("Other shop", "stranger@example.com")
    stranger = browser()
    stranger.sign_in("stranger@example.com")
    assert (fees(stranger)["statements"], fees(stranger)["names"]) == (0, [])
