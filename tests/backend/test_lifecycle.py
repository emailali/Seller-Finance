"""Where the money of an order stands. The figures were worked out by hand, and all of them are invented."""

import uuid
from datetime import date
from decimal import Decimal as D

import pytest
from app import lines
from app.lifecycle import HeldRow, LineRow, OrderRow, SideRow, assemble, charged_of, match_of, plain, stage_of, step_of
from test_analytics import analytics
from test_held_rows import decide, done, reopen
from test_identification import NOON_STATEMENT, ORDERS, SETTLEMENT
from test_importing import saved
from test_side_lists import REFUNDS, RETURNS, SCHEDULE, refund
from test_validation import FACTS, line, noon, report

pytestmark = pytest.mark.usefixtures("held_as_before")

JANUARY = {"from": "2026-01-01", "to": "2026-01-31"}
A, B = uuid.uuid4(), uuid.uuid4()
S1, S2 = uuid.uuid4(), uuid.uuid4()


def order(ref="404-1", sku="M-1", price="100", day=5, account=A, **more):
    values = {"other_sku": None, "status": "shipped", "shipping": None, "discount": None} | more
    return OrderRow(account, ref, sku, quantity=1, sold_on=date(2026, 1, day), price=D(price), **values)


def paid(ref="404-1", sku="M-1", amount="100", step="sale", day=6, account=A, statement=S1):
    posted = date(2026, 1, day) if day else None
    return LineRow(account, statement, ref, sku, step, D(amount), posted, posted)


def side(kind="refund", state="pending", ref="404-1", sku="M-1", amount="-100", other=None):
    return SideRow(A, ref, sku, other, kind, state, date(2026, 1, 20), amount and D(amount))


def shown(items):
    return sorted((item.sku or "", match_of(item), sorted(item.reasons)) for item in items)


# Matching, without the database


@pytest.mark.parametrize(
    ("orders", "lines", "expected"),
    [
        ([order()], [paid()], [("M-1", "exact", [])]),
        ([order()], [paid("4041")], [("M-1", "probable", ["order_number_written_differently"])]),
        ([order()], [paid(sku="m 1")], [("M-1", "probable", ["product_code_written_differently"])]),
        ([order(other_sku="B0X")], [paid(sku="B0X")], [("M-1", "probable", ["other_product_code"])]),
        ([order()], [paid(sku=None)], [("M-1", "probable", ["product_not_named"])]),
        ([order()], [paid(day=1)], [("M-1", "probable", ["dates_far_apart"])]),
        ([order()], [paid(day=None)], [("M-1", "exact", [])]),
        ([], [paid()], [("M-1", "unmatched", ["no_orders_export"])]),
        ([], [paid(), paid(sku=None, step="commission", amount="-9")], [("M-1", "unmatched", ["no_orders_export"])]),
        ([order()], [], [("M-1", "unmatched", ["not_on_a_statement"])]),
        (
            [order()],
            [paid(sku="M-2")],
            [("M-1", "unmatched", ["not_on_a_statement"]), ("M-2", "unmatched", ["product_not_in_order"])],
        ),
        # Both products could be meant, so the line stands apart
        (
            [order(), order(sku="M-2")],
            [paid(), paid(sku="M-2"), paid(sku=None, step="fulfilment", amount="-5")],
            [("", "probable", ["product_not_named"]), ("M-1", "exact", []), ("M-2", "exact", [])],
        ),
        # Two codes that differ only in a sign are two products
        (
            [order(sku="M-1"), order(sku="M1")],
            [paid(sku="M.1")],
            [
                ("M-1", "unmatched", ["not_on_a_statement"]),
                ("M.1", "unmatched", ["product_not_in_order"]),
                ("M1", "unmatched", ["not_on_a_statement"]),
            ],
        ),
        # The same amount and day are no reason to match
        (
            [order("404-2")],
            [paid("404-3")],
            [("M-1", "unmatched", ["no_orders_export"]), ("M-1", "unmatched", ["not_on_a_statement"])],
        ),
        # Nor is the same order number of another account
        (
            [order(account=B)],
            [paid()],
            [("M-1", "unmatched", ["no_orders_export"]), ("M-1", "unmatched", ["not_on_a_statement"])],
        ),
    ],
)
def test_matching(orders, lines, expected):
    items = assemble(orders, lines, [], [])
    assert shown(items) == expected
    assert sum(item.amount() for item in items) == sum(row.amount for row in lines), "no line is lost or counted twice"


def test_the_order_of_the_rows_changes_nothing():
    orders = [order(), order(sku="M-2", other_sku="B0X"), order("404-9")]
    lines = [paid(), paid(sku="B0X"), paid(sku=None, amount="-3", step="commission"), paid("404-8")]
    held = [HeldRow(A, S1, "404-1", "M-2", False, 1, D(5))]
    once = assemble(orders, lines, held, [side(sku=None)])
    again = assemble(orders[::-1], lines[::-1], held, [side(sku=None)])
    assert shown(once) == shown(again)
    assert sorted(item.amount() for item in once) == sorted(item.amount() for item in again)


@pytest.mark.parametrize(
    ("orders", "lines", "sides", "last", "stage"),
    [
        ([order()], [paid()], [], 31, ("settled", None)),
        ([order()], [paid(), paid(step="refunds", amount="-40")], [side()], 31, ("refunded", None)),
        ([order()], [paid()], [side()], 31, ("refund_pending", "refund_requested")),
        ([order()], [paid()], [side(sku=None)], 31, ("refund_pending", "refund_requested")),
        ([order()], [paid()], [side(state="done")], 31, ("refund_pending", "refund_not_on_a_statement")),
        ([order()], [paid()], [side(state="unknown")], 31, ("refund_pending", "refund_status_unknown")),
        ([order()], [paid()], [side(state="rejected")], 31, ("settled", None)),
        ([order()], [paid()], [side("return", "done", amount=None)], 31, ("refund_pending", "item_returned")),
        ([order(status="returning")], [paid()], [], 31, ("refund_pending", "item_returned")),
        ([order()], [], [], 31, ("awaiting_payout", None)),
        ([order(day=1)], [], [], 31, ("awaiting_payout", None)),  # 30 days
        ([order(day=1)], [], [], 32, ("unverified", "missing_from_statements")),
        ([order()], [], [], None, ("unverified", "no_statement_saved")),
        ([], [], [side("reimbursement", "done", amount="5")], 31, ("unverified", "only_on_a_list")),
    ],
)
def test_stages(orders, lines, sides, last, stage):
    (item,) = assemble(orders, lines, [], sides)
    last_day = last and date.fromordinal(date(2025, 12, 31).toordinal() + last)
    assert stage_of(item, last_day) == stage


def test_a_held_row_alone_proves_nothing():
    (item,) = assemble([], [], [HeldRow(A, S1, "404-1", None, False, 1, D(9))], [])
    assert (stage_of(item, date(2026, 1, 31)), item.amount()) == (("unverified", "only_held_rows"), D(0))


def test_what_the_buyer_was_charged():
    lines = [paid(), paid(step="shipping_credits", amount="10"), paid(step="vat_on_sales", amount="5.50")]
    (item,) = assemble([], [*lines, paid(step="rebates", amount="-8"), paid(step="commission", amount="-15")], [], [])
    found = charged_of(item, "amazon_ae")
    assert (found.products, found.shipping, found.vat, found.seller_discounts) == (D(100), D(10), D("5.50"), D(8))
    assert (found.buyer_paid, found.marketplace_paid) == (D("107.50"), D(0))
    lines = [paid(), paid(step="marketplace_paid", amount="12")]
    (item,) = assemble([], lines, [], [])
    found = charged_of(item, "noon")
    assert (found.marketplace_paid, found.buyer_paid) == (D(12), None), "Noon does not say what the buyer paid"
    (item,) = assemble([order(shipping=D(12), discount=D(20))], [], [], [])
    assert charged_of(item, "amazon_ae").buyer_paid == D(92)
    (item,) = assemble([order(shipping=D(12))], [], [], [])
    assert charged_of(item, "amazon_ae").buyer_paid is None, "the report does not say whether there was a discount"


def test_a_subsidy_is_told_from_an_adjustment():
    assert step_of("noon", "adjustment", "Noon promotion", D(5)) == "marketplace_paid"
    assert step_of("noon", "adjustment", "Non-order subsidy", D(5)) == "marketplace_paid"
    assert step_of("noon", "adjustment", "Other", D(5)) == "adjustments"
    assert plain("403-8821901_X") == "4038821901x"


# From the uploads to the answer


def orders_of(person, expected=200, **query):
    response = person.get("/v1/analytics/orders", params=JANUARY | query)
    assert response.status_code == expected, response.text
    return response.json()


def printed(ref, sku="M-1", price="100", day="05", status="Shipped", **more):
    row = {"amazon-order-id": ref, "purchase-date": f"2026-01-{day}T08:00:00+00:00", "order-status": status}
    return row | {"sku": sku, "quantity": "1", "currency": "AED", "item-price": price} | more


PAID = [
    FACTS | {"total-amount": "185.00"},
    line("Order", "ItemPrice", "Principal", "100.00", order_id="404-1", sku="M-1"),
    line("Order", "ItemFees", "Commission", "-15.00", order_id="404-1", sku="M-1"),
    line("Order", "ItemPrice", "Principal", "200.00", order_id="404-2", sku="M-1"),
    line("Refund", "ItemPrice", "Principal", "-50.00", order_id="404-2", sku="M-1"),
    line("Order", "ItemPrice", "Eid Surprise", "3.25", order_id="404-2", sku="M-1"),  # held
    line("Order", "ItemPrice", "Principal", "60.00", order_id="404-3", sku="M-1"),
    line("other-transaction", "other-transaction", "Storage Fee", "-30.00", order_id="", sku=""),
    line("other-transaction", "other-transaction", "Current Reserve Amount", "-80.00", order_id="", sku=""),
]
STATEMENT = report(SETTLEMENT, PAID)


@pytest.fixture
def january(owner_browser):
    upload, _ = saved(owner_browser, STATEMENT)
    rows = [printed("404-1"), printed("404-2", price="200"), printed("404-4", price="70", day="10")]
    saved(owner_browser, report(ORDERS, rows))
    return upload


def stages(body):
    return {row["stage"]: (row["items"], row["net_in_range"]) for row in body["strip"]["stages"]}


def test_the_strip_adds_up_to_the_net_payout(owner_browser, january):
    body = orders_of(owner_browser)
    strip = body["strip"]
    assert stages(body) == {
        "settled": (2, "145.00"),
        "refunded": (1, "150.00"),
        "refund_pending": (0, "0.00"),
        "awaiting_payout": (1, "0.00"),
        "unverified": (0, "0.00"),
    }
    assert (strip["without_order"], strip["reserve_held"], strip["net_payout"]) == ("-110.00", "80.00", "185.00")
    assert strip["net_payout"] == analytics(owner_browser)["figures"]["net_payout"]["amount"]
    waiting = next(row for row in strip["stages"] if row["stage"] == "awaiting_payout")
    assert waiting["order_price"] == "70.00", "a price before fees, and in no payout"
    assert [(row["match"], row["items"], row["needs_orders_export"]) for row in strip["matches"]] == [
        ("exact", 2, 0),
        ("probable", 0, 0),
        ("unmatched", 2, 1),
    ]
    by_ref = {item["order_ref"]: item for item in body["items"]}
    assert [item["order_ref"] for item in body["items"]] == ["404-4", "404-1", "404-2", "404-3"], "the newest first"
    two = by_ref["404-2"]
    assert (two["is_partly_refunded"], two["held_rows"], two["held_amount"]) == (True, 1, "3.25")
    assert (two["net_total"], two["refund_total"]) == ("150.00", "-50.00"), "the held amount is in neither"
    assert by_ref["404-3"]["order_price"] is None


def test_filters_change_the_list_and_not_the_strip(owner_browser, january):
    everything = orders_of(owner_browser)
    statement = everything["items"][1]["statements"][0]["id"]
    for query, refs in (
        ({"stage": "refunded"}, ["404-2"]),
        ({"match": "unmatched"}, ["404-4", "404-3"]),
        ({"statement_id": statement}, ["404-1", "404-2", "404-3"]),
        ({"q": "404-1"}, ["404-1"]),
        ({"q": "m-1", "stage": "settled"}, ["404-1", "404-3"]),
        ({"offset": 3}, ["404-3"]),
        ({"marketplace": "noon"}, []),
    ):
        body = orders_of(owner_browser, **query)
        assert [item["order_ref"] for item in body["items"]] == refs, query
        if query.get("marketplace") != "noon":
            assert body["strip"] == everything["strip"]
    for wrong in ({"stage": "paid"}, {"offset": -1}, {"from": "2026-02-01"}):
        orders_of(owner_browser, 422, **wrong)


def test_money_of_another_month_is_not_in_this_one(owner_browser, january):
    late = [
        FACTS | {"settlement-id": "S-2", "settlement-start-date": "2026-02-01", "settlement-end-date": "2026-02-14"},
        line("Refund", "ItemPrice", "Principal", "-60.00", order_id="404-3", sku="M-1")
        | {"settlement-id": "S-2", "posted-date": "2026-02-03", "posted-date-time": ""},
    ]
    saved(owner_browser, report(SETTLEMENT, [late[0] | {"total-amount": "-60.00"}, late[1]]))
    body = orders_of(owner_browser)
    three = next(item for item in body["items"] if item["order_ref"] == "404-3")
    assert (three["stage"], three["net_in_range"], three["net_total"]) == ("refunded", "60.00", "0.00")
    assert [link["is_in_range"] for link in three["statements"]] == [True, False]
    assert body["strip"]["net_payout"] == analytics(owner_browser)["figures"]["net_payout"]["amount"] == "185.00"


def test_pending_refunds_returns_and_reserves(owner_browser, january):
    saved(owner_browser, report(REFUNDS, [refund("R-1", amount="100")], ","))
    returned = {"return-date": "2026-01-22", "order-id": "404-3", "sku": "M-1", "quantity": "1", "reason": "DEFECTIVE"}
    saved(owner_browser, report(RETURNS, [returned]))
    plan = {"Settlement ID": "S-9", "Scheduled Date": "2026-03-01", "Type": "Reserve", "Status": "Held", "Amount": "80"}
    saved(owner_browser, report(SCHEDULE, [plan | {"Currency": "AED"}], ","))
    body = orders_of(owner_browser)
    found = {item["order_ref"]: (item["stage"], item["stage_reason"]) for item in body["items"]}
    assert found["404-1"] == ("refund_pending", "refund_requested")
    assert found["404-3"] == ("refund_pending", "item_returned")
    pending = next(row for row in body["strip"]["stages"] if row["stage"] == "refund_pending")
    assert (pending["items"], pending["net_in_range"], pending["refund_requested"]) == (2, "145.00", "-100.00")
    assert body["strip"]["net_payout"] == "185.00", "a request takes nothing from a payout"
    lists = [(row["kind"], row["state"], row["amount"]) for row in body["strip"]["lists"]]
    assert lists == [("return", "done", "0.00"), ("refund", "pending", "-100.00"), ("reserve", "pending", "80.00")]


def test_a_decision_by_hand_is_a_step_of_its_own(owner_browser, january):
    done(decide(owner_browser, january, 7, what="other_fees"))
    account = orders_of(owner_browser)["items"][0]["account_id"]
    detail = owner_browser.get(f"/v1/analytics/orders/{account}/404-2").json()
    (item,) = detail["items"]
    steps = {row["step"]: (row["amount"], row["manual_amount"]) for row in item["steps"]}
    assert steps == {"sale": ("200.00", "0.00"), "refunds": ("-50.00", "0.00"), "other_fees": ("3.25", "3.25")}
    assert (item["manual_rows"], item["held_rows"]) == (1, 0)
    (held,) = detail["held_rows"]
    assert (held["decision"], held["decided_amount"], held["is_adjustment"]) == ("other_fees", "3.25", False)
    body = orders_of(owner_browser)
    assert body["strip"]["net_payout"] == analytics(owner_browser)["figures"]["net_payout"]["amount"] == "188.25"
    done(reopen(owner_browser, january, 7))
    assert orders_of(owner_browser)["strip"]["net_payout"] == "185.00"


def test_a_decision_kept_against_the_report_has_a_mark(owner_browser, monkeypatch):
    # The last row still waits, or the same file would be refused
    file = report(SETTLEMENT, [*PAID, line("Order", "ItemPrice", "Riddle", "1.00", order_id="404-3", sku="M-1")])
    upload, _ = saved(owner_browser, file)
    done(decide(owner_browser, upload, 7, what="other_fees"))
    monkeypatch.setitem(lines._AMAZON_PRICES, "eidsurprise", "sale")  # the app learns the label
    _, result = saved(owner_browser, file)
    assert [decision["fate"] for decision in result["decisions"]] == ["conflict"]
    body = orders_of(owner_browser)
    item = next(item for item in body["items"] if item["order_ref"] == "404-2")
    assert (item["has_conflict"], item["manual_rows"]) == (True, 1)
    assert (item["held_rows"], item["held_amount"]) == (0, "0.00"), "nothing waits, because a member decided"
    assert item["net_total"] == "153.25", "the decision counts once, and the reading of the report does not"
    assert body["strip"]["net_payout"] == analytics(owner_browser)["figures"]["net_payout"]["amount"] == "188.25"


def test_one_order_in_full(owner_browser, january):
    saved(owner_browser, report(REFUNDS, [refund("R-1", "Denied", **{"Order ID": "4042"})], ","))
    account = orders_of(owner_browser)["items"][0]["account_id"]
    detail = owner_browser.get(f"/v1/analytics/orders/{account}/404-2").json()
    assert (detail["order_ref"], detail["marketplace"]) == ("404-2", "amazon_ae")
    (statement,) = detail["statements"]
    assert (statement["statement_ref"], statement["amount"], statement["bank"]) == ("S-1", "150.00", "not_possible")
    assert statement["is_bank_confirmed"] is False
    assert [(row["kind"], row["state"], row["record_ref"]) for row in detail["records"]] == [
        ("refund", "rejected", "R-1")
    ]
    assert [(row["reason"], row["amount"], row["decision"]) for row in detail["held_rows"]] == [
        ("unknown_line_type", "3.25", None)
    ]
    assert owner_browser.get(f"/v1/analytics/orders/{account}/404-99").status_code == 404
    assert owner_browser.get(f"/v1/analytics/orders/{uuid.uuid4()}/404-2").status_code == 404
    assert owner_browser.get(f"/v1/analytics/orders/{account}/--").status_code == 404


def test_nobody_else_sees_an_order(owner_browser, january, browser, new_organization):
    account = orders_of(owner_browser)["items"][0]["account_id"]
    new_organization("Other shop", "stranger@example.com")
    stranger = browser()
    stranger.sign_in("stranger@example.com")
    assert orders_of(stranger)["items"] == []
    assert stranger.get(f"/v1/analytics/orders/{account}/404-1").status_code == 404


def test_a_noon_statement_without_orders_waits_in_the_unmatched_bucket(owner_browser):
    rows = [noon("Order", "100.00", "-10.00", "-0.50", "89.50"), noon("Order", "50.00", "", "", "50.00")]
    saved(owner_browser, report(NOON_STATEMENT, rows, ","), "noon")
    body = orders_of(owner_browser, marketplace="noon")
    unmatched = next(row for row in body["strip"]["matches"] if row["match"] == "unmatched")
    assert unmatched["needs_orders_export"] == unmatched["items"] > 0
    assert unmatched["net_in_range"] == body["strip"]["net_payout"] == "139.50"


def test_a_newer_statement_moves_the_order_on(owner_browser):
    saved(owner_browser, report(ORDERS, [printed("404-1")]))
    (item,) = orders_of(owner_browser)["items"]
    assert (item["stage"], item["stage_reason"]) == ("unverified", "no_statement_saved")
    saved(owner_browser, STATEMENT)
    found = {item["order_ref"]: item["stage"] for item in orders_of(owner_browser)["items"]}
    assert found["404-1"] == "settled"
