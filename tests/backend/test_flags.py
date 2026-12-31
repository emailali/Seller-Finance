"""Every flag has a case in which it must appear, with its number, and one in which it must not."""

import pytest
from app import lines
from test_analytics import JANUARY, analytics
from test_held_rows import FILE, decide, done, reopen
from test_identification import NOON_STATEMENT, ORDERS, SETTLEMENT
from test_importing import saved
from test_lifecycle import PAID, STATEMENT, orders_of, printed
from test_overview import NAMES, overview
from test_profit_errors import save_month
from test_side_lists import NOON_ORDERS, RETURNS
from test_validation import FACTS, LINES, line, noon, report

pytestmark = pytest.mark.usefixtures("held_as_before")


def flags(person, expected=200, everything=False, **query):
    response = person.get("/v1/advisor/flags", params=({} if everything else JANUARY) | query)
    assert response.status_code == expected, response.text
    return response.json()


def by_kind(person, **query) -> dict[str, dict]:
    found = flags(person, **query)
    kinds = [flag["kind"] for flag in found]
    assert len(kinds) == len(set(kinds)), kinds
    return dict(zip(kinds, found, strict=True))


def test_an_empty_organization_has_none(owner_browser):
    assert flags(owner_browser) == flags(owner_browser, everything=True) == []


def test_the_month_by_hand(owner_browser):
    save_month(owner_browser)
    found = flags(owner_browser)
    assert [(f["kind"], f["status"], f["count"], f["other_count"], f["amount"], f["names"]) for f in found] == [
        ("quarantined_lines", "incomplete", 1, 0, "3.25", ["S-1"]),
        ("vat_unknown", "incomplete", 4, 0, None, []),  # three fees of Amazon and the sale of Noon
        ("needs_orders_export", "incomplete", 3, 0, None, []),
        ("buyer_paid_unknown", "incomplete", 1, 0, None, []),
        ("missing_cogs", "incomplete", 2, 0, None, ["CUP"]),  # the same code in two shops
        ("unconfirmed_payout", "incomplete", 2, 0, "1020.75", []),  # 573.25 and 447.50 as the reports state them
        ("live_checks", "estimated", 6, 0, None, []),
    ]
    vat = analytics(owner_browser)["figures"]["vat"]
    assert vat["lines_without_vat_facts"] == 4
    targets = {flag["kind"]: flag["target"] for flag in found}
    assert (targets["missing_cogs"], targets["unconfirmed_payout"]) == ("products", "payouts")


def test_a_gap_and_a_missing_total(owner_browser):
    saved(owner_browser, report(SETTLEMENT, [FACTS | {"total-amount": "90.00"}, *LINES]))
    other = [
        FACTS | {"settlement-id": "S-2", "total-amount": "75.00"},
        *(row | {"settlement-id": "S-2"} for row in LINES),
    ]
    saved(owner_browser, report(SETTLEMENT, other))
    saved(owner_browser, report(NOON_STATEMENT, [noon("Order", "50.00", "", "", "50.00")], ","), "noon")
    found = by_kind(owner_browser)
    gap = found["statement_mismatch"]
    assert (gap["status"], gap["count"], sorted(gap["names"])) == ("discrepancy", 2, ["S-1", "S-2"])
    assert gap["amount"] == "15.00", "7.50 too little and 7.50 too much are not nothing"
    assert (found["cannot_check"]["count"], found["cannot_check"]["names"]) == (1, ["P-1"])
    assert flags(owner_browser)[0]["kind"] == "statement_mismatch", "the most serious first"


def test_orders_that_no_export_or_statement_explains(owner_browser):
    saved(owner_browser, STATEMENT)
    saved(owner_browser, report(ORDERS, [printed("404-1"), printed("404-2", price="200"), printed("404-9", day="02")]))
    strip = orders_of(owner_browser)["strip"]
    found = by_kind(owner_browser)
    assert found["needs_orders_export"]["count"] == 1 == sum(row["needs_orders_export"] for row in strip["matches"])
    assert "unverified_orders" not in found, "12 days after the sale it still waits for its payout"
    later = FACTS | {
        "settlement-id": "S-2", "settlement-start-date": "20.01.2026 00:00:00 UTC", "total-amount": "10.00",
        "settlement-end-date": "02.02.2026 00:00:00 UTC", "deposit-date": "",
    }  # fmt: skip
    sale = line("Order", "ItemPrice", "Principal", "10.00", order_id="404-7", posted_date="01.02.2026")
    saved(owner_browser, report(SETTLEMENT, [later, sale | {"settlement-id": "S-2"}]))
    strip = orders_of(owner_browser)["strip"]
    unverified = next(row["items"] for row in strip["stages"] if row["stage"] == "unverified")
    assert by_kind(owner_browser)["unverified_orders"]["count"] == unverified == 1, "31 days after the sale"


def test_amazon_says_what_the_buyer_paid(owner_browser):
    saved(owner_browser, STATEMENT)
    assert "buyer_paid_unknown" not in by_kind(owner_browser)


def test_decisions_by_hand_and_their_conflicts(owner_browser, monkeypatch):
    file = report(SETTLEMENT, [*PAID, line("Order", "ItemPrice", "Riddle", "1.00", order_id="404-3", sku="M-1")])
    upload, _ = saved(owner_browser, file)
    done(decide(owner_browser, upload, 7, what="other_fees"))
    found = by_kind(owner_browser)
    assert (found["decided_by_hand"]["count"], found["decided_by_hand"]["amount"]) == (1, "3.25")
    assert found["quarantined_lines"]["count"] == 1 and "decision_conflicts" not in found
    monkeypatch.setitem(lines._AMAZON_PRICES, "eidsurprise", "sale")
    newest, _ = saved(owner_browser, file)
    found = by_kind(owner_browser)
    assert (found["decision_conflicts"]["count"], found["decided_by_hand"]["count"]) == (1, 1)
    done(reopen(owner_browser, newest, 7))
    found = by_kind(owner_browser)
    assert found["quarantined_lines"]["count"] == 2, "taken back, so the row waits like any other"
    assert found.keys().isdisjoint({"decision_conflicts", "decided_by_hand"})


def test_a_typed_amount_is_told_apart(owner_browser):
    upload, _ = saved(owner_browser, FILE)
    assert by_kind(owner_browser)["quarantined_lines"]["other_count"] == 1, "a row without a readable amount"
    done(decide(owner_browser, upload, 9, what="sale", amount="21.00"))
    assert by_kind(owner_browser)["decided_by_hand"]["other_count"] == 1


def test_the_two_reports_whose_headers_are_a_guess(owner_browser):
    row = {
        "Order Nr": "N1", "Item Nr": "1", "Partner SKU": "CUP", "Order Date": "2026-01-05", "Status": "Delivered",
        "Offer Price": "50.00", "Currency": "AED",
    }  # fmt: skip
    saved(owner_browser, report(NOON_ORDERS, [row], ","), "noon")
    assert [flag["check"] for flag in flags(owner_browser) if flag["kind"] == "header_check"] == ["noon_orders_layout"]
    back = {"return-date": "2026-01-20", "order-id": "404-1", "sku": "M-1", "quantity": "1"}
    saved(owner_browser, report(RETURNS, [back]))
    checks = {flag["check"] for flag in flags(owner_browser) if flag["kind"] == "header_check"}
    assert checks == {"noon_orders_layout", "amazon_side_layouts"}
    assert {flag["check"] for flag in flags(owner_browser, marketplace="noon")} == {None, "noon_orders_layout"}


# Test Family 2: remove a product cost


@pytest.fixture
def costs(owner_browser, owner):
    """One shop, one product, and a cost from the first of January."""
    saved(owner_browser, STATEMENT)
    account = owner_browser.get("/v1/marketplace-accounts").json()[0]["id"]
    ((organization, member),) = owner.execute(
        """select a.organization_id, m.user_id from app.marketplace_accounts a
           join app.organization_members m on m.organization_id = a.organization_id
           where a.id = %s and m.role = 'owner'""",
        [account],
    ).fetchall()

    def one(query, *values):
        return owner.execute(query, values).fetchone()[0]

    product = one("insert into app.products (organization_id, sku) values (%s, 'CUP') returning id", organization)
    one(
        """insert into app.product_listings (organization_id, marketplace_account_id, marketplace_sku, product_id)
           values (%s, %s, 'M-1', %s) returning id""",
        organization, account, product,
    )  # fmt: skip

    def add(first: str):
        return one(
            """insert into app.product_costs (organization_id, product_id, unit_cost, currency, effective_from, created_by)
               values (%s, %s, 40, 'AED', %s, %s) returning id""",
            organization, product, first, member,
        )  # fmt: skip

    def remove(cost):
        owner.execute("update app.product_costs set voided_at = now(), voided_by = %s where id = %s", [member, cost])

    return add, remove


def test_a_product_cost_that_is_removed(owner_browser, costs):
    add, remove = costs
    assert by_kind(owner_browser)["missing_cogs"]["names"] == ["M-1"]
    before = overview(owner_browser)
    cost = add("2026-01-01")
    assert "missing_cogs" not in by_kind(owner_browser)
    remove(cost)
    missing = by_kind(owner_browser)["missing_cogs"]
    assert (missing["count"], missing["names"], missing["amount"]) == (1, ["M-1"], None)
    assert overview(owner_browser) == before, "the contribution is before product costs, with and without them"


def test_a_cost_from_after_the_sale_does_not_count(owner_browser, costs):
    add, _ = costs
    add("2026-01-06")
    assert by_kind(owner_browser)["missing_cogs"]["count"] == 1, "the sale is of 5 January"


def test_a_product_that_was_not_sold_in_the_range_needs_no_cost(owner_browser):
    """Its sale is on the statement of January, and only its refund on the one of February."""
    saved(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    facts = FACTS | {
        "settlement-id": "S-2", "settlement-start-date": "15.01.2026 00:00:00 UTC", "total-amount": "-20.00",
        "settlement-end-date": "02.02.2026 00:00:00 UTC", "deposit-date": "",
    }  # fmt: skip
    refund = line("Refund", "ItemPrice", "Principal", "-20.00") | {"settlement-id": "S-2"}
    saved(owner_browser, report(SETTLEMENT, [facts, refund]))
    february = by_kind(owner_browser, **{"from": "2026-02-01", "to": "2026-02-28"})
    assert february["needs_orders_export"]["count"] == 1, "the order itself is in the range"
    assert "missing_cogs" not in february
    assert by_kind(owner_browser)["missing_cogs"]["names"] == ["CUP"]


def test_a_line_that_names_no_product(owner_browser):
    saved(owner_browser, report(SETTLEMENT, [FACTS, *(row | {"sku": ""} for row in LINES)]))
    missing = by_kind(owner_browser)["missing_cogs"]
    assert (missing["count"], missing["other_count"], missing["names"]) == (0, 1, [])


# What it is about


def test_the_range_and_everything(owner_browser):
    save_month(owner_browser)
    february = {"from": "2026-02-01", "to": "2026-02-28"}
    assert flags(owner_browser, **february) == []
    assert flags(owner_browser, everything=True) == flags(owner_browser)
    assert {flag["kind"] for flag in flags(owner_browser, marketplace="noon")}.isdisjoint({"quarantined_lines"})


def test_flags_change_no_figure(owner_browser):
    save_month(owner_browser)
    before = [overview(owner_browser)[name] for name in NAMES]
    flags(owner_browser)
    assert [overview(owner_browser)[name] for name in NAMES] == before


def test_nobody_sees_the_flags_of_another_organization(owner_browser, browser, new_organization):
    save_month(owner_browser)
    new_organization("Other shop", "stranger@example.com")
    stranger = browser()
    stranger.sign_in("stranger@example.com")
    assert flags(stranger, everything=True) == []
    assert browser().get("/v1/advisor/flags").status_code == 401


@pytest.mark.parametrize("query", [{"from": "2026-01-01"}, {"to": "2026-01-31"}, {"marketplace": "ebay"}])
def test_wrong_questions(owner_browser, query):
    assert isinstance(flags(owner_browser, 422, everything=True, **query)["detail"], str)
