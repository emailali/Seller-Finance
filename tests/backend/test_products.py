"""Products and their costs (Day 26). The figures were worked out by hand, and all of them are invented."""

import threading
import uuid

import pytest
from test_analytics import JANUARY
from test_flags import by_kind
from test_held_rows import decide, done
from test_identification import NOON_STATEMENT, ORDERS, SETTLEMENT
from test_importing import saved
from test_lifecycle import STATEMENT, printed
from test_overview import overview
from test_profit_errors import save_month
from test_validation import FACTS, line, noon, report

pytestmark = pytest.mark.usefixtures("held_as_before")


def products(person, expected=200, **query):
    response = person.get("/v1/products", params=JANUARY | query)
    assert response.status_code == expected, response.text
    return response.json()


def product(person, sku="M-1", marketplace="amazon_ae", **query):
    (found,) = [
        one for one in products(person, **query)["products"]
        if any((code["sku"], code["marketplace"]) == (sku, marketplace) for code in one["listings"])
    ]  # fmt: skip
    return found


def code_of(one, place=0):
    return {name: one["listings"][place][name] for name in ("account_id", "sku")}


def cost(person, one, amount="40.00", day="2026-01-01", replaces=None, expected=201, **more):
    body = code_of(one) | {"unit_cost": amount, "effective_from": day, "replaces": replaces, "currency": "AED"} | more
    response = person.post("/v1/products/costs", json=body)
    assert response.status_code == expected, response.text
    return response.json()


def take_back(person, saved_cost, expected=204):
    response = person.post(f"/v1/products/costs/{saved_cost}/take-back")
    assert response.status_code == expected, response.text


def join(person, one, to, expected=204):
    response = person.post("/v1/products/join", json=code_of(one) | {"to": to and code_of(to)})
    assert response.status_code == expected, response.text


def shown(known):
    if known is None:
        return None
    assert (known["amount"] is None) == (known["lowest"] != known["highest"])
    return known["amount"] or f"{known['lowest']}..{known['highest']}"


@pytest.fixture
def january(owner_browser):
    """Three sold orders of M-1. The export has the first two of them, with one unit each."""
    saved(owner_browser, STATEMENT)
    saved(owner_browser, report(ORDERS, [printed("404-1"), printed("404-2", price="200")]))
    return owner_browser


def with_the_third_order(person):
    saved(person, report(ORDERS, [printed("404-3", price="60", quantity="2")]))


def test_the_month_by_hand(january):
    """No line tells its VAT. Sales of 360.00 are 342.86 to 360.00 without it, and the refund of 50.00 is 47.62 to
    50.00. The commission of 15.00 is 14.29 to 15.00, and the storage fee of 30.00, which names no product, is 28.57 to
    30.00. Lowest: 342.86 - 50.00 - 15.00 = 277.86. Highest: 360.00 - 47.62 - 14.29 = 298.09."""
    with_the_third_order(january)
    one = product(january)
    assert (one["sold_items"], one["units"], one["cost_state"]) == (3, 4, "no_cost")
    assert (shown(one["net_sales"]), shown(one["contribution"])) == ("292.86..312.38", "277.86..298.09")
    assert (one["contribution_after_product_costs"], one["product_costs"], one["costs"]) == (None, "0.00", [])
    cost(january, one)
    body = products(january)
    (one,) = body["products"]
    assert (one["cost_state"], one["product_costs"]) == ("known", "160.00")
    assert shown(one["contribution_after_product_costs"]) == "117.86..138.09"
    totals = body["totals"]
    assert (shown(totals["contribution"]), shown(totals["not_by_product"])) == ("247.86..269.52", "-30.00..-28.57")
    assert (totals["product_costs"], shown(totals["contribution_after_product_costs"])) == ("160.00", "87.86..109.52")
    assert totals["contribution"]["lowest"] == overview(january)["contribution_after_marketplace_costs"]["lowest"]


def test_units_that_no_export_states_are_not_guessed(january):
    cost(january, product(january))
    body = products(january)
    (one,) = body["products"]
    assert (one["cost_state"], one["units"], one["items_without_quantity"]) == ("partly", 2, 1)
    assert (one["product_costs"], one["contribution_after_product_costs"]) == ("80.00", None)
    totals = body["totals"]
    assert (totals["items_without_quantity"], totals["contribution_after_product_costs"]) == (1, None)
    assert by_kind(january)["needs_orders_export"]["count"] == 1


def test_a_cost_clears_the_flag_and_removing_it_brings_it_back(january):
    """Test Family 2: remove a product cost."""
    before = overview(january)
    assert by_kind(january)["missing_cogs"]["names"] == ["M-1"]
    saved_cost = cost(january, product(january))
    assert "missing_cogs" not in by_kind(january)
    take_back(january, saved_cost["id"])
    take_back(january, saved_cost["id"])
    missing = by_kind(january)["missing_cogs"]
    assert (missing["count"], missing["target"]) == (1, "products")
    assert product(january)["cost_state"] == "no_cost"
    assert overview(january) == before, "the contribution is before product costs"


def test_the_cost_of_the_day_of_the_sale(january):
    """The orders are of 5 January."""
    with_the_third_order(january)
    one = product(january)
    cost(january, one, "40.00", "2026-01-06")
    assert product(january)["cost_state"] == "no_cost"
    cost(january, one, "10.00", "2026-01-05")
    cost(january, one, "99.00", "2025-12-01")
    one = product(january)
    assert (one["cost_state"], one["product_costs"]) == ("known", "40.00"), "4 units at 10.00"
    assert [row["effective_from"] for row in one["costs"]] == ["2026-01-06", "2026-01-05", "2025-12-01"]


def test_the_day_of_the_order_counts_and_not_the_day_it_was_posted(owner_browser):
    row = line("Order", "ItemPrice", "Principal", "100.00", sku="M-1", posted_date="09.01.2026")
    saved(owner_browser, report(SETTLEMENT, [FACTS | {"total-amount": "100.00"}, row]))
    saved(owner_browser, report(ORDERS, [printed("404-1")]))
    one = product(owner_browser)
    cost(owner_browser, one, "10.00", "2026-01-05")
    cost(owner_browser, one, "40.00", "2026-01-08")
    assert product(owner_browser)["product_costs"] == "10.00"


def test_a_correction(january, owner):
    one = product(january)
    first = cost(january, one)
    assert cost(january, one, expected=200) == first
    cost(january, one, "41.00", expected=409)
    second = cost(january, one, "41.00", replaces=first["id"])
    cost(january, one, "42.00", replaces=first["id"], expected=409)
    assert [row["id"] for row in product(january)["costs"]] == [second["id"]]
    rows = owner.execute(
        """select unit_cost::text, voided_at is null from app.product_costs where product_id =
             (select product_id from app.product_costs where id = %s) order by created_at""",
        [second["id"]],
    ).fetchall()
    assert rows == [("40.0000", False), ("41.0000", True)]


def test_a_sale_on_two_statements_costs_once(owner_browser):
    """One order of two units is settled in January and February. Its cost belongs to January, where it starts."""
    rows = [line("Order", "ItemPrice", "Principal", "50.00", sku="M-1", order_id="404-1")]
    saved(owner_browser, report(SETTLEMENT, [FACTS | {"total-amount": "50.00"}, *rows]))
    facts = FACTS | {
        "settlement-id": "S-2", "settlement-start-date": "15.01.2026 00:00:00 UTC", "total-amount": "50.00",
        "settlement-end-date": "02.02.2026 00:00:00 UTC", "deposit-date": "",
    }  # fmt: skip
    saved(owner_browser, report(SETTLEMENT, [facts, *(row | {"settlement-id": "S-2"} for row in rows)]))
    saved(owner_browser, report(ORDERS, [printed("404-1", quantity="2")]))
    cost(owner_browser, product(owner_browser), "10.00")
    ranges = [{}, {"from": "2026-02-01", "to": "2026-02-28"}, {"to": "2026-02-28"}]
    assert [product(owner_browser, **days)["product_costs"] for days in ranges] == ["20.00", "0.00", "20.00"]
    february = product(owner_browser, **ranges[1])
    assert (february["cost_state"], february["items_counted_earlier"]) == ("counted_earlier", 1)
    assert products(owner_browser, **ranges[1])["totals"]["items_counted_earlier"] == 1
    assert product(owner_browser)["items_counted_earlier"] == 0


def test_joining_two_shops(owner_browser):
    save_month(owner_browser)
    mine, other = product(owner_browser, "CUP"), product(owner_browser, "CUP", "noon")
    assert (mine["same_code_as"]["marketplace"], other["same_code_as"]["marketplace"]) == ("noon", "amazon_ae")
    cost(owner_browser, mine)
    assert product(owner_browser, "CUP", "noon")["cost_state"] == "no_cost", "the same code is only a suggestion"
    join(owner_browser, other, mine)
    both = product(owner_browser, "CUP", "noon")
    assert [code["marketplace"] for code in both["listings"]] == ["amazon_ae", "noon"]
    assert (both["same_code_as"], both["cost_state"], both["sold_items"]) == (None, "no_quantity", 2)
    assert shown(both["net_sales"]) == "1276.19..1300.00"
    assert "missing_cogs" not in by_kind(owner_browser)
    join(owner_browser, other, None)
    assert by_kind(owner_browser)["missing_cogs"]["count"] == 1
    assert product(owner_browser, "CUP", "noon")["costs"] == []


def test_costs_are_not_lost_by_joining(owner_browser):
    save_month(owner_browser)
    mine, other = product(owner_browser, "CUP"), product(owner_browser, "CUP", "noon")
    cost(owner_browser, mine)
    second = cost(owner_browser, other, "30.00")
    join(owner_browser, other, mine, expected=409)
    take_back(owner_browser, second["id"])
    join(owner_browser, other, mine)
    join(owner_browser, other, mine)
    join(owner_browser, mine, mine, expected=422)


def test_two_shops_with_one_code_have_costs_of_their_own(owner_browser):
    save_month(owner_browser)
    for shop, amount in (("amazon_ae", "40.00"), ("noon", "30.00")):
        cost(owner_browser, product(owner_browser, "CUP", shop), amount)
    assert [product(owner_browser, "CUP", shop)["costs"][0]["unit_cost"] for shop in ("amazon_ae", "noon")] == [
        "40.00", "30.00",
    ]  # fmt: skip


def test_two_people_at_the_same_time(january, owner):
    one = product(january)
    found = []

    def send(amount):
        body = code_of(one) | {"unit_cost": amount, "effective_from": "2026-01-01", "currency": "AED"}
        found.append(january.post("/v1/products/costs", json=body).status_code)

    threads = [threading.Thread(target=send, args=[f"{amount}.00"]) for amount in (1, 2, 3, 4)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert sorted(found) == [201, 409, 409, 409]
    assert len(product(january)["costs"]) == 1


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"unit_cost": "-1.00"}, 422),
        ({"unit_cost": 4.5}, 422),
        ({"unit_cost": "1.005"}, 422),
        ({"effective_from": "1999-12-31"}, 422),
        ({"effective_from": "2999-01-01"}, 422),
        ({"sku": "NOT-MINE"}, 404),
        ({"sku": " "}, 422),
        ({"account_id": str(uuid.uuid4())}, 404),
        ({"supplier": "x"}, 422),
    ],
)
def test_what_is_refused(january, change, status):
    cost(january, product(january), expected=status, **change)
    assert product(january)["costs"] == []


def test_a_product_that_costs_nothing_is_a_known_cost(january):
    with_the_third_order(january)
    cost(january, product(january), "0.00")
    one = product(january)
    assert (one["cost_state"], one["product_costs"]) == ("known", "0.00")
    assert one["contribution_after_product_costs"] == one["contribution"]


def test_a_second_code_of_the_same_shop_is_not_suggested(owner_browser):
    """The mug of Amazon is the cup of Noon here. The Noon code "MUG" then belongs to something else."""
    rows = [line("Order", "ItemPrice", "Principal", "50.00", sku=sku) for sku in ("CUP", "MUG")]
    saved(owner_browser, report(SETTLEMENT, [FACTS | {"total-amount": "100.00"}, *rows]))
    sales = [
        noon("Order", "50.00", "-5.00", "-0.25", "44.75", **{"Partner SKU": sku, "Order Nr": sku})
        for sku in ("CUP", "MUG")
    ]
    saved(owner_browser, report(NOON_STATEMENT, sales, ","), "noon")
    join(owner_browser, product(owner_browser, "CUP", "noon"), product(owner_browser, "MUG"))
    assert product(owner_browser, "MUG")["same_code_as"] is None


def test_sales_that_name_no_product(owner_browser):
    rows = [line("Order", "ItemPrice", "Principal", "100.00", sku="")]
    saved(owner_browser, report(SETTLEMENT, [FACTS | {"total-amount": "100.00"}, *rows]))
    body = products(owner_browser)
    assert (body["products"], body["totals"]["items_without_product"]) == ([], 1)
    assert shown(body["totals"]["not_by_product"]) == shown(body["totals"]["contribution"])
    assert body["totals"]["contribution_after_product_costs"] is None


def test_an_empty_range(january):
    body = products(january, **{"from": "2026-03-01", "to": "2026-03-31"})
    assert (body["statements"], body["products"], body["latest_statement_on"]) == (0, [], "2026-01-14")
    assert body["totals"]["contribution_after_product_costs"] is None


def test_the_parts_add_up_with_a_decision_by_hand(owner_browser):
    upload, _ = saved(owner_browser, STATEMENT)
    done(decide(owner_browser, upload, 7, what="commission"))
    saved(owner_browser, report(NOON_STATEMENT, [noon("Order", "50.00", "-5.00", "-0.25", "44.75")], ","), "noon")
    body, whole = products(owner_browser), overview(owner_browser)["contribution_after_marketplace_costs"]
    for end in ("lowest", "highest"):
        assert body["totals"]["contribution"][end] == whole[end]
    assert shown(body["totals"]["not_by_product"]) == "-30.00..-28.57", "the storage fee, and nothing else"


def test_another_organization_and_a_viewer(january, join_member, browser, new_organization):
    one = product(january)
    saved_cost = cost(january, one)
    viewer = join_member("viewer")
    assert products(viewer)["can_change"] is False and products(january)["can_change"] is True
    cost(viewer, one, "1.00", expected=403)
    take_back(viewer, saved_cost["id"], expected=403)
    join(viewer, one, None, expected=403)
    new_organization("Other shop", "stranger@example.com")
    other = browser()
    other.sign_in("stranger@example.com")
    assert products(other)["products"] == []
    cost(other, one, expected=404)
    take_back(other, saved_cost["id"], expected=404)
    join(other, one, None, expected=404)
    assert product(january)["costs"] == [saved_cost]


@pytest.fixture
def join_member(request):
    return request.getfixturevalue("join")
