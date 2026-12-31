"""The figures of the Analytics page, against figures that were worked out by hand."""

import uuid
from datetime import date
from decimal import Decimal as D

import pytest
from app.analytics import Source, build, choose, percent, previous_range
from app.balance import Totals, check
from test_balance import ORDER
from test_identification import NOON_NOTED, NOON_PAYOUTS, NOON_STATEMENT, ORDERS, SETTLEMENT
from test_importing import saved, transaction
from test_validation import DEMO, FACTS, LINES, line, noon, report

pytestmark = pytest.mark.usefixtures("held_as_before")

JANUARY = {"from": "2026-01-01", "to": "2026-01-31"}


def analytics(person, expected=200, **query):
    response = person.get("/v1/analytics", params=JANUARY | query)
    assert response.status_code == expected, response.text
    return response.json()


def deductions(body):
    return {item["key"]: item["amount"] for item in body["deductions"] if item["amount"] != "0.00"}


# Without the database


@pytest.mark.parametrize(
    ("start", "end", "before"),
    [
        ((2026, 3, 1), (2026, 3, 31), ((2026, 2, 1), (2026, 2, 28))),
        ((2026, 3, 1), (2026, 3, 30), ((2026, 2, 1), (2026, 2, 28))),
        ((2026, 12, 1), (2026, 12, 24), ((2026, 11, 1), (2026, 11, 24))),
        ((2026, 1, 1), (2026, 1, 31), ((2025, 12, 1), (2025, 12, 31))),
        ((2026, 1, 10), (2026, 1, 19), ((2025, 12, 31), (2026, 1, 9))),
        ((2026, 1, 10), (2026, 1, 10), ((2026, 1, 9), (2026, 1, 9))),
        ((2026, 1, 1), (2026, 2, 28), ((2025, 11, 3), (2025, 12, 31))),
    ],
)
def test_the_range_to_compare_with(start, end, before):
    assert previous_range(date(*start), date(*end)) == (date(*before[0]), date(*before[1]))


def test_percentages():
    assert percent(D("52.50"), D(190)) == "27.6"
    assert percent(D("0.25"), D(100)) == "0.3", "half goes up"
    assert percent(D("-0.01"), D(100)) == "0.0", "and there is no minus zero"
    assert percent(D(1), D(0)) is None and percent(D(1), D(-5)) is None


ACCOUNT = uuid.uuid4()


def source(kind="noon_statement_report", start=1, end=31, account=ACCOUNT, month=1, **more):
    return Source(
        id=uuid.uuid4(), upload_id=uuid.uuid4(), ref="S", marketplace="noon", account_id=account, account="Shop",
        kind=kind, start=date(2026, month, start), end=date(2026, month, end), **more,
    )  # fmt: skip


def test_reports_with_the_same_money_count_once():
    transactions = source("noon_transactions")
    detail = source("noon_statement_detail", 25, 31)
    second = source("noon_statement_detail", 25, 31)
    earlier = source("noon_transactions", 1, 24)
    elsewhere = source("noon_transactions", account=uuid.uuid4())
    listed = source("noon_payout_summary")
    choose([transactions, detail, second, earlier, elsewhere, listed])
    found = [s.not_counted for s in (transactions, detail, second, earlier, elsewhere, listed)]
    assert found == ["same_money", None, None, None, None, "payout_list"]


def test_a_held_row_of_a_list_of_payouts_is_no_missing_payout():
    listed = source("noon_payout_summary", held_rows=1, held=D("3496.38"))
    listed.id = None
    choose([listed])
    held = build((date(2026, 1, 1), date(2026, 1, 31)), "all", "AED", [listed], []).figures.held
    assert (listed.not_counted, held.rows, held.amount) == ("payout_list", 1, D(0))


def test_an_estimated_vat_marks_only_the_vat():
    one = source(stated=None)
    one.add("sale", "Net proceeds", D(100), D(5), False)
    one.add("fee", "Referral fee including VAT", D("-10.50"), D("-0.50"), True)
    one.checks = check(Totals(D("89.50"), stated=D("89.50")))
    figures = build((date(2026, 1, 1), date(2026, 1, 31)), "all", "AED", [one], []).figures
    assert (figures.vat.status, figures.vat.on_sales, figures.vat.on_fees) == ("estimated", D(5), D("0.50"))
    assert figures.net_payout.status == "matched"


def test_many_end_dates_become_months():
    days = [source(end=day, month=month) for month in (1, 3, 5, 7) for day in range(1, 32)]
    body = build((date(2026, 1, 1), date(2026, 12, 31)), "all", "AED", days, [])
    assert body.points_are_months
    assert [(p.from_.month, p.to.day, p.statements) for p in body.points] == [(m, 31, 31) for m in (1, 3, 5, 7)]


# From files to the answer


def test_an_empty_organization(owner_browser):
    body = analytics(owner_browser)
    assert body["health"] == {
        "state": "empty", "statements": 0, "balances": {"passed": 0, "failed": 0, "not_possible": 0},
        "held_rows": 0, "uploads_waiting": 0, "last_saved_at": None,
    }  # fmt: skip
    figures = body["figures"]
    assert figures["net_payout"] == {
        "amount": "0.00", "previous": None, "change_percent": None, "status": "incomplete",
    }  # fmt: skip
    assert figures["fee_drag"]["percent"] is figures["held"]["percent"] is None
    assert body["points"] == body["statements"] == [] and body["latest_statement_on"] is None


def test_a_settlement_that_balances(owner_browser):
    saved(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    body = analytics(owner_browser)
    figures = body["figures"]
    assert (figures["gross_sales"]["amount"], figures["net_payout"]["amount"]) == ("100.00", "82.50")
    assert figures["net_payout"]["status"] == "matched"
    assert figures["fee_drag"]["percent"] == "15.0"
    assert deductions(body) == {"commission": "15.00", "reserve_held": "7.50"}
    assert body["vat_on_sales_in_payout"] == "5.00"  # 100 + 5 - 15 - 7.50 = 82.50
    vat = figures["vat"]
    assert (vat["on_sales"], vat["on_fees"], vat["fees_without_vat_facts"]) == ("5.00", "0.00", "15.00")
    assert (vat["sales_without_vat_facts"], vat["lines_without_vat_facts"], vat["status"]) == ("0.00", 1, "incomplete")
    assert body["health"]["state"] == "matched"
    (point,) = body["points"]
    assert (point["from"], point["to"], point["net_payout"], point["balance"]) == (
        "2026-01-14", "2026-01-14", "82.50", "passed",
    )  # fmt: skip
    (row,) = body["statements"]
    assert (row["balance"], row["stated_payout"], row["difference"], row["is_counted"]) == (
        "passed", "82.50", "0.00", True,
    )  # fmt: skip


def test_held_rows_are_shown_and_never_in_the_payout(owner_browser):
    odd = line("Order", "ItemPrice", "Eid Surprise", "3.25")
    saved(owner_browser, report(SETTLEMENT, [FACTS | {"total-amount": "85.75"}, *LINES, odd]))
    body = analytics(owner_browser)
    figures = body["figures"]
    assert figures["net_payout"] == {
        "amount": "82.50", "previous": None, "change_percent": None, "status": "incomplete",
    }  # fmt: skip
    held = figures["held"]
    assert (held["rows"], held["rows_read"], held["percent"], held["amount"]) == (1, 5, "20.0", "3.25")
    assert body["health"]["state"] == "held_rows"
    (row,) = body["statements"]
    assert (row["balance"], row["held_rows"], row["converted_rows"]) == ("passed", 1, 4), "it balances with that row"


def test_a_gap_is_a_discrepancy(owner_browser):
    saved(owner_browser, report(SETTLEMENT, [FACTS | {"total-amount": "83.00"}, *LINES]))
    body = analytics(owner_browser)
    assert body["health"]["state"] == "discrepancy"
    assert body["figures"]["net_payout"]["status"] == "discrepancy"
    assert body["statements"][0]["difference"] == "-0.50"


def test_a_statement_without_a_total_cannot_be_checked(owner_browser):
    saved(owner_browser, DEMO)
    body = analytics(owner_browser, **{"from": "2026-12-01", "to": "2026-12-24"})
    assert body["health"]["state"] == "cannot_check"
    assert body["figures"]["fee_drag"]["percent"] == "27.6"  # 52.50 of 190
    assert deductions(body) == {"commission": "28.50", "fulfilment": "24.00"}
    assert (body["points"][0]["balance"], body["points"][0]["to"]) == ("not_possible", "2026-12-14")
    earlier = analytics(owner_browser)
    assert (earlier["health"]["state"], earlier["latest_statement_on"]) == ("empty", "2026-12-14")


def test_rows_without_a_statement_number_are_not_lost(owner_browser):
    other = {"settlement-id": "S-9", "currency": "AED", "posted-date": "05.01.2024"}
    rows = [row | {"settlement-id": "a+b", "currency": "USD"} for row in LINES]
    saved(owner_browser, report(SETTLEMENT, [*rows, LINES[0] | other]), currency="AED")
    everything = {"from": "2026-01-01", "to": "2100-12-31"}
    body = analytics(owner_browser, **everything)
    assert (body["health"]["state"], body["health"]["statements"]) == ("held_rows", 0), "S-9 is in another range"
    held = body["figures"]["held"]
    assert (held["rows"], held["percent"], held["amount"]) == (4, "100.0", "0.00"), "dollars are no dirhams"
    assert body["figures"]["net_payout"]["amount"] == "0.00"
    (row,) = body["statements"]
    assert (row["id"], row["not_counted"], row["is_counted"]) == (None, "no_statement", False)


def test_a_newer_import_replaces_the_older_one(owner_browser):
    saved(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    more = line("Order", "ItemFees", "Commission", "-2.50")
    saved(owner_browser, report(SETTLEMENT, [FACTS | {"total-amount": "80.00"}, *LINES, more]))
    body = analytics(owner_browser)
    assert (body["figures"]["net_payout"]["amount"], body["statements_total"]) == ("80.00", 1)


def test_the_change_since_the_month_before(owner_browser):
    dates = {"settlement-start-date": "01.12.2025", "settlement-end-date": "14.12.2025", "deposit-date": "16.12.2025"}
    old = FACTS | dates | {"settlement-id": "S-0", "total-amount": "50.00"}
    rows = [line("Order", "ItemPrice", "Principal", "50.00", **{"settlement-id": "S-0", "posted-date": "05.12.2025"})]
    saved(owner_browser, report(SETTLEMENT, [old, *rows]))
    saved(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    figures = analytics(owner_browser)["figures"]
    assert figures["net_payout"]["previous"] == "50.00"
    assert figures["net_payout"]["change_percent"] == "65.0"
    assert (figures["gross_sales"]["change_percent"], figures["fee_drag"]["previous"]) == ("100.0", "0.0")


def test_noon_is_checked_against_its_list_of_payouts(owner_browser):
    rows = [noon("Order", "100.00", "-10.00", "-0.50", "89.50")]
    saved(owner_browser, report(NOON_STATEMENT, rows, ","), "noon")
    assert analytics(owner_browser)["health"]["state"] == "cannot_check"
    listed = {
        "Payout ID": "P-1",
        "Payout Date": "2026-01-31",
        "Currency": "AED",
        "Total Sales (AED)": "89.50",
        "Net Payout Amount (AED)": "89.50",
    }
    saved(owner_browser, report(NOON_PAYOUTS, [listed], ","), "noon")
    body = analytics(owner_browser)
    assert (body["health"]["state"], body["figures"]["net_payout"]["amount"]) == ("matched", "89.50")
    assert deductions(body) == {"commission": "10.00", "vat_on_fees": "0.50"}
    vat = body["figures"]["vat"]
    assert (vat["on_fees"], vat["sales_without_vat_facts"], vat["fees_without_vat_facts"]) == ("0.50", "100.00", "0.00")
    by_kind = {row["report_type"]: row for row in body["statements"]}
    assert by_kind["noon_payout_summary"]["not_counted"] == "payout_list"
    assert by_kind["noon_statement_report"]["payout_list"] == "passed"

    saved(owner_browser, report(NOON_NOTED, [transaction("2026-01-05")], ","), "noon")
    # The export covers one day, the 5th, and the statement only the 31st, so both count
    assert analytics(owner_browser)["figures"]["net_payout"]["amount"] == "179.50"


def test_an_orders_report_is_no_payout(owner_browser):
    saved(owner_browser, report(ORDERS, [ORDER, ORDER | {"amazon-order-id": "A-2", "currency": "USD"}]), currency="AED")
    body = analytics(owner_browser)
    assert (body["figures"]["gross_sales"]["amount"], body["figures"]["held"]["amount"]) == ("0.00", "0.00")
    assert (body["figures"]["held"]["rows"], body["figures"]["held"]["percent"]) == (1, "50.0")
    assert [row["not_counted"] for row in body["statements"]] == ["orders"]


def test_the_marketplace_filter(owner_browser):
    saved(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    saved(owner_browser, report(NOON_STATEMENT, [noon("Order", "100.00", "-10.00", "-0.50", "89.50")], ","), "noon")
    nets = [
        analytics(owner_browser, marketplace=m)["figures"]["net_payout"]["amount"] for m in ("all", "amazon_ae", "noon")
    ]
    assert nets == ["172.00", "82.50", "89.50"]


def test_nobody_sees_another_organization(owner_browser, browser, new_organization):
    saved(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    assert analytics(owner_browser)["health"]["state"] == "matched"
    new_organization("Another shop", "other@example.com")
    stranger = browser()
    stranger.sign_in("other@example.com")
    assert analytics(stranger)["health"]["state"] == "empty"


@pytest.mark.parametrize(
    "query",
    [{"from": "2026-02-01"}, {"from": "x"}, {"marketplace": "ebay"}, {"to": "2101-01-01"}, {"from": "1999-01-01"}],
)
def test_wrong_questions(owner_browser, query):
    assert isinstance(analytics(owner_browser, 422, **query)["detail"], str)


def test_both_ends_of_the_range_count(owner_browser):
    """The page asks for a single day when a person picks one point of the trend."""
    saved(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    days = [("2026-01-14", "2026-01-14"), ("2026-01-15", "2026-01-20"), ("2026-01-01", "2026-01-13")]
    counts = [analytics(owner_browser, **{"from": first, "to": last})["statements_total"] for first, last in days]
    assert counts == [1, 0, 0]
