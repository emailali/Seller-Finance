"""Test Family 1: every dirham that the marketplace reported is accounted for."""

from dataclasses import replace
from decimal import Decimal as D

import pytest
from app import balance
from app.balance import Totals, check, worst
from test_identification import NOON_PAYOUTS, NOON_STATEMENT, ORDERS
from test_importing import FILE, confirm, nothing_saved, previewed, saved
from test_validation import DEMO, noon, report


@pytest.mark.parametrize(
    ("totals", "statement", "listed", "bank", "difference", "overall"),
    [
        (Totals(D("82.50")), "not_possible", "not_possible", "not_possible", None, "not_possible"),
        (Totals(D("82.50"), stated=D("82.50")), "passed", "not_possible", "not_possible", D(0), "passed"),
        (Totals(D("82.50"), stated=D("82.51")), "failed", "not_possible", "not_possible", D("-0.01"), "failed"),
        (Totals(D("80"), held=D("2.50"), stated=D("82.50")), "passed", "not_possible", "not_possible", D(0), "passed"),
        (Totals(D("89.50"), payout_summary=D("89.50")), "not_possible", "passed", "not_possible", D(0), "passed"),
        (Totals(D("89.50"), payout_summary=D("90")), "not_possible", "failed", "not_possible", D("-0.50"), "failed"),
        (Totals(D(10), stated=D(10), payout_summary=D(11)), "passed", "failed", "not_possible", D(0), "failed"),
        (Totals(D(10), stated=D(10), bank=D(10)), "passed", "not_possible", "passed", D(0), "passed"),
        (Totals(D(10), stated=D(10), bank=D(9)), "passed", "not_possible", "failed", D(0), "failed"),
        (Totals(D(9), stated=D(10), bank=D(10)), "failed", "not_possible", "passed", D(-1), "failed"),
        (Totals(D(10), bank=D(10)), "not_possible", "not_possible", "passed", None, "passed"),
        (Totals(D("0.0001"), stated=D(0)), "failed", "not_possible", "not_possible", D("0.0001"), "failed"),
    ],
)
def test_the_checks(totals, statement, listed, bank, difference, overall):
    found = check(totals)
    assert (found.statement, found.payout_summary, found.bank) == (statement, listed, bank)
    assert (found.difference, found.overall) == (difference, overall)


def test_nothing_to_compare_is_never_a_pass():
    assert worst([]) == "not_possible"
    assert worst(["not_possible", "passed"]) == "passed"
    assert worst(["passed", "failed", "not_possible"]) == "failed"


def outcomes(owner, upload):
    return owner.execute(
        "select test_outcomes from app.calculation_runs where upload_batch_id = %s", [upload]
    ).fetchone()[0]


ORDER = dict.fromkeys(ORDERS, "") | {
    "amazon-order-id": "A-1",
    "purchase-date": "2026-01-15",
    "order-status": "Shipped",
    "sku": "SKU-1",
    "quantity": "2",
    "currency": "AED",
    "item-price": "100.00",
}


@pytest.mark.parametrize(
    ("content", "marketplace"),
    [
        (FILE, "amazon_ae"),
        (DEMO, "amazon_ae"),
        (report(ORDERS, [ORDER, ORDER | {"amazon-order-id": "A-2", "sku": ""}]), "amazon_ae"),
        (report(NOON_STATEMENT, [noon("Order", "100.00", "-10.00", "-0.50", "89.50")], ","), "noon"),
        (report(NOON_PAYOUTS, [{"Payout ID": "P-1", "Payout Date": "2026-02-02", "Currency": "AED",
                                "Total Sales (AED)": "89.50", "Net Payout Amount (AED)": "89.50"}], ","), "noon"),
    ],
)  # fmt: skip
def test_what_was_saved_is_read_back_and_compared(owner_browser, owner, content, marketplace):
    upload, _ = saved(owner_browser, content, marketplace)
    found = outcomes(owner, upload)
    assert found.pop("statement_balance") is not None
    assert set(found.values()) == {"passed"} and len(found) == 5


@pytest.mark.parametrize(
    "change",
    [
        {"lines": {"sale": (1, D("100.01"))}},
        {"held": (2, D("3.25"))},
        {"held": (1, D("3.26"))},
        {"orders": (1, D(0))},
        {"converted": 3},
    ],
)
def test_a_save_that_differs_from_the_preview_is_undone(owner_browser, owner, monkeypatch, change):
    upload, shown = previewed(owner_browser)
    exact = balance.Book.exact
    monkeypatch.setattr(balance.Book, "exact", lambda book: replace(exact(book), **change))
    assert confirm(owner_browser, upload, shown["preview_fingerprint"]).status_code == 500
    nothing_saved(owner, upload)
    monkeypatch.undo()
