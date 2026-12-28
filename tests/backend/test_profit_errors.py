"""Test Family 2: if we got something wrong, would we notice?

One correct month is worked out by hand. Each test then plants one known error, in the file, in the rules or between
the preview and the save. The named check must fail, or the figures must move by exactly the amounts given here. An
error that changes nothing fails its test.
"""

import ast
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from decimal import FloatOperation
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from app import analytics as analytics_module
from app import cells, importing, lines
from app.engine import SavedLine, bridge, calculate
from app.money import money_context
from app.validation import Book
from app.vat import ZERO
from support import uae_today
from test_analytics import JANUARY, analytics, deductions
from test_expenses import create, deleted, put, restore, totals
from test_identification import NOON_PAYOUTS, NOON_STATEMENT, SETTLEMENT, identify, inspected
from test_importing import confirm, nothing_saved, previewed, saved
from test_uploads import refused
from test_validation import FACTS, line, noon, ready, report, validate

pytestmark = pytest.mark.usefixtures("held_as_before")

SALE = line("Order", "ItemPrice", "Principal", "1000.00")
SALE_VAT = line("Order", "ItemPrice", "Tax", "50.00")
COMMISSION = line("Order", "ItemFees", "Commission", "-150.00")
FULFILMENT = line("Order", "ItemFees", "FBAPerUnitFulfillmentFee", "-60.00")
REFUND = line("Refund", "ItemPrice", "Principal", "-200.00", order_id="404-2")
REFUND_VAT = line("Refund", "ItemPrice", "Tax", "-10.00", order_id="404-2")
COMMISSION_BACK = line("Refund", "ItemFees", "Commission", "20.00", order_id="404-2")
RESERVE = line("other-transaction", "other-transaction", "Current Reserve Amount", "-80.00", order_id="", sku="")
UNKNOWN = line("Order", "ItemPrice", "Eid Surprise", "3.25")
AMAZON = [SALE, SALE_VAT, COMMISSION, FULFILMENT, REFUND, REFUND_VAT, COMMISSION_BACK, RESERVE, UNKNOWN]
STATED = FACTS | {"total-amount": "573.25"}  # 570.00 and the held 3.25
NOON = noon("Order", "500.00", "-50.00", "-2.50", "447.50")
NOON_LISTED = {
    "Payout ID": "P-1",
    "Payout Date": "2026-01-31",
    "Currency": "AED",
    "Total Sales (AED)": "447.50",
    "Net Payout Amount (AED)": "447.50",
}

# By hand. "a..b" is a range, because the VAT of some lines is not known: 150 is between 142.86 and 150 without VAT.
MONTH = {
    "net sales": "1276.19..1300.00",  # 1000 - 200, and Noon's 500 with or without VAT
    "marketplace costs": "230.00..240.95",  # 150 + 60 - 20 with or without VAT, and Noon's 50
    "contribution": "1035.24..1070.00",
    "VAT collected": "40.00..63.81",
    "VAT on fees": "1.55..12.50",
    "reserve held": "80.00",
    "expected payout": "1017.50",  # 570 + 447.50
    "shown gross sales": "1500.00",
    "shown net payout": "1017.50",
    "shown commission": "180.00",
    "shown fulfilment": "60.00",
    "shown refunds": "200.00",
    "shown reserve_held": "80.00",
    "shown vat_on_fees": "2.50",
    "shown VAT on sales": "40.00",
    "held rows": "1",
    "held amount": "3.25",
    "S-1": "passed",
    "P-1": "passed",
}


def amazon(*rows, facts=STATED) -> bytes:
    return report(SETTLEMENT, [facts, *(rows or AMAZON)])


def save_month(person) -> None:
    saved(person, amazon())
    saved(person, report(NOON_STATEMENT, [NOON], ","), "noon")
    saved(person, report(NOON_PAYOUTS, [NOON_LISTED], ","), "noon")


def saved_lines(owner, person) -> list[SavedLine]:
    account = person.get("/v1/marketplace-accounts").json()[0]["id"]
    rows = owner.execute(
        """select a.marketplace, l.line_type, l.amount_inc_vat, l.amount_ex_vat,
                  coalesce(l.vat_source = 'derived', false)
           from app.statement_lines l join app.statements s on s.id = l.statement_id
           join app.marketplace_accounts a on a.id = s.marketplace_account_id
           where s.superseded_at is null
             and s.organization_id = (select organization_id from app.marketplace_accounts where id = %s)""",
        [account],
    )
    return [SavedLine(*row) for row in rows]


def engine_figures(found) -> dict[str, str]:
    names = {
        "net sales": found.net_sales,
        "marketplace costs": found.marketplace_costs,
        "contribution": found.contribution,
        "VAT collected": found.vat_collected,
        "VAT on fees": found.vat_on_fees,
        "reserve held": found.reserve_held,
        "expected payout": found.expected_payout,
    }
    return {
        name: f"{figure.lowest:.2f}" if figure.amount is not None else f"{figure.lowest:.2f}..{figure.highest:.2f}"
        for name, figure in names.items()
    }


def overview_figures(person) -> dict[str, str]:
    body = person.get("/v1/overview", params=JANUARY).json()
    steps = {step["key"]: step for step in body["payout_bridge"]}

    def shown(figure, minus=False) -> str:
        ends = [D(figure["lowest"]), D(figure["highest"])]
        ends = [ZERO - end for end in reversed(ends)] if minus else ends
        return f"{ends[0]:.2f}" if ends[0] == ends[1] else f"{ends[0]:.2f}..{ends[1]:.2f}"

    return {
        "net sales": shown(body["net_sales_ex_vat"]),
        "marketplace costs": shown(body["marketplace_costs"]),
        "contribution": shown(body["contribution_after_marketplace_costs"]),
        "VAT collected": shown(steps["vat_collected"]),
        "VAT on fees": shown(steps["vat_on_fees"], minus=True),
        "reserve held": shown(steps["reserve_held"], minus=True),
        "expected payout": shown(body["expected_payout"]),
    }


def month(owner, person) -> dict[str, str]:
    """Everything that a person or a later day of the plan could read from the saved month."""
    body = analytics(person)
    figures = body["figures"]
    engine = engine_figures(calculate(saved_lines(owner, person)))
    assert overview_figures(person) == engine, "the Overview adds up the same lines"
    counted = [row for row in body["statements"] if row["is_counted"]]
    return (
        engine
        | {f"shown {name}": amount for name, amount in deductions(body).items()}
        | {
            "shown gross sales": figures["gross_sales"]["amount"],
            "shown net payout": figures["net_payout"]["amount"],
            "shown VAT on sales": figures["vat"]["on_sales"],
            "held rows": str(figures["held"]["rows"]),
            "held amount": figures["held"]["amount"],
        }
        | {
            row["statement_ref"]: next((c for c in (row["balance"], row["payout_list"]) if c != "not_possible"), "none")
            for row in counted
        }
    )


def changed(found: dict[str, str], correct: dict[str, str] = MONTH) -> dict[str, tuple[str | None, str | None]]:
    names = correct.keys() | found.keys()
    return {name: (correct.get(name), found.get(name)) for name in names if correct.get(name) != found.get(name)}


def test_the_correct_month(owner_browser, owner):
    save_month(owner_browser)
    assert changed(month(owner, owner_browser)) == {}


# Errors in the file, which the statement's own total must catch


@pytest.mark.parametrize(
    ("rows", "difference"),
    [
        pytest.param([row for row in AMAZON if row is not FULFILMENT], "60.00", id="a fee line is missing"),
        pytest.param([*AMAZON, COMMISSION], "-150.00", id="a line is there twice"),
        pytest.param([REFUND | {"amount": "200.00"} if row is REFUND else row for row in AMAZON], "400.00", id="sign"),
        pytest.param([row for row in AMAZON if row is not UNKNOWN], "-3.25", id="the row to hold is missing"),
        pytest.param([SALE | {"amount": "1000.01"}, *AMAZON[1:]], "0.01", id="one fils"),
    ],
)
def test_an_error_in_the_file_fails_the_statement_balance(owner_browser, rows, difference):
    saved(owner_browser, amazon(*rows))
    body = analytics(owner_browser)
    (statement,) = body["statements"]
    assert (statement["balance"], statement["difference"]) == ("failed", difference)
    assert body["health"]["state"] == body["figures"]["net_payout"]["status"] == "discrepancy"


def test_the_same_file_twice_counts_once(owner_browser, owner):
    save_month(owner_browser)
    accounts = owner_browser.get("/v1/marketplace-accounts").json()
    account = next(one["id"] for one in accounts if one["marketplace"] == "amazon_ae")
    upload = inspected(owner_browser, amazon())  # it has a row that waits, so the app reads it again
    assert identify(owner_browser, upload, account).status_code == 200
    for step in ("map", "validate"):
        assert owner_browser.post(f"/v1/uploads/{upload}/{step}").status_code == 200
    shown = owner_browser.post(f"/v1/uploads/{upload}/preview").json()
    assert shown["rebuild"]["changes_nothing"] is True
    refused(confirm(owner_browser, upload, shown["preview_fingerprint"]), 409, "exactly as before")
    assert changed(month(owner, owner_browser)) == {}
    saved(owner_browser, amazon() + b"\n")  # another file with the same statement takes the place of the first
    assert changed(month(owner, owner_browser)) == {}


# Errors between the preview and the save. They must stop the save


def drop(rows):
    return rows[:3] + rows[4:]


def twice(rows):
    return [*rows, rows[2]]


def with_lines(rows, change):
    return [row | {"lines": [change(*one) for one in row["lines"]]} for row in rows]


def flip(rows):
    return with_lines(rows, lambda kind, amount, *more: [kind, str(-D(amount)) if kind == "refund" else amount, *more])


def as_refund(rows):
    """The total stays right, so only a comparison by kind of line can see it."""
    return with_lines(
        rows, lambda kind, amount, name, vat: ["refund" if name == "Commission" else kind, amount, name, vat]
    )


def lose_the_held_row(rows):
    return [row for row in rows if not row["reason"]]


@pytest.mark.parametrize("plant", [drop, twice, flip, as_refund, lose_the_held_row])
def test_an_error_while_saving_stops_the_save(owner_browser, owner, monkeypatch, plant):
    upload, shown = previewed(owner_browser, amazon())
    correct = Book.kept_rows
    monkeypatch.setattr(importing.Book, "kept_rows", lambda book: iter(plant(list(correct(book)))))
    assert confirm(owner_browser, upload, shown["preview_fingerprint"]).status_code == 500
    nothing_saved(owner, upload)


# Errors in the rules. The total of the statement stays right in most of them, so only the figures can tell


def understood_as(label: str, wrong: str) -> Callable[[pytest.MonkeyPatch], None]:
    def plant(monkeypatch):
        correct = lines.amazon_line_type
        monkeypatch.setattr(
            lines, "amazon_line_type", lambda *keys: wrong if keys[2] == lines.key(label) else correct(*keys)
        )

    return plant


def no_check_of_held_rows(monkeypatch):
    """The gap of a held row then looks like an error of the marketplace."""
    correct = analytics_module.check
    monkeypatch.setattr(analytics_module, "check", lambda totals: correct(replace(totals, held=D(0))))


@pytest.mark.parametrize(
    ("plant", "moves"),
    [
        pytest.param(
            understood_as("Commission", "refund"),
            {
                # 130 leaves the costs and lowers the sales. A refund says nothing about the VAT in it
                "net sales": ("1276.19..1300.00", "1145.24..1177.14"),
                "marketplace costs": ("230.00..240.95", "107.14..110.00"),
                "VAT collected": ("40.00..63.81", "32.86..64.76"),
                "VAT on fees": ("1.55..12.50", "2.50..5.36"),
                "shown commission": ("180.00", "50.00"),
                "shown refunds": ("200.00", "330.00"),
            },
            id="a commission as a refund",
        ),
        pytest.param(
            understood_as("Current Reserve Amount", "fee"),
            {
                "marketplace costs": ("230.00..240.95", "306.19..320.95"),
                "contribution": ("1035.24..1070.00", "955.24..993.81"),
                "VAT on fees": ("1.55..12.50", "1.55..16.31"),
                "reserve held": ("80.00", "0.00"),
                "shown reserve_held": ("80.00", None),
                "shown other_fees": (None, "80.00"),
            },
            id="a reserve as a cost",
        ),
        pytest.param(
            understood_as("Eid Surprise", "sale"),
            {
                "net sales": ("1276.19..1300.00", "1279.29..1303.25"),
                "contribution": ("1035.24..1070.00", "1038.34..1073.25"),
                "VAT collected": ("40.00..63.81", "40.00..63.96"),
                "expected payout": ("1017.50", "1020.75"),
                "shown gross sales": ("1500.00", "1503.25"),
                "shown net payout": ("1017.50", "1020.75"),
                "held rows": ("1", "0"),
                "held amount": ("3.25", "0.00"),
            },
            id="a guess at an unknown label",
        ),
        pytest.param(no_check_of_held_rows, {"S-1": ("passed", "failed")}, id="a held row left out of the balance"),
    ],
)
def test_an_error_in_the_rules_moves_the_figures(owner_browser, owner, monkeypatch, plant, moves):
    plant(monkeypatch)
    save_month(owner_browser)
    assert changed(month(owner, owner_browser)) == moves


# Errors in the calculation, on the lines that were really saved


def as_revenue(line_: SavedLine) -> SavedLine:
    return replace(line_, line_type="sale", amount_ex_vat=line_.amount_inc_vat)


def as_net_fee(line_: SavedLine) -> SavedLine:
    return replace(line_, line_type="fee", amount_ex_vat=line_.amount_inc_vat)


def test_vat_as_revenue_raises_net_sales_by_exactly_the_vat(owner_browser, owner):
    save_month(owner_browser)
    correct = saved_lines(owner, owner_browser)
    wrong = [as_revenue(one) if (one.marketplace, one.line_type) == ("amazon_ae", "vat") else one for one in correct]
    right, found = calculate(correct), calculate(wrong)
    assert found.net_sales.lowest - right.net_sales.lowest == D(40)  # 50 and -10
    assert found.net_sales.highest - right.net_sales.highest == D(40)
    assert right.vat_collected.lowest - found.vat_collected.lowest == D(40)
    assert found.expected_payout == right.expected_payout, "so the balance alone would never show it"


def test_a_reserve_as_a_cost_lowers_the_contribution_by_exactly_the_reserve(owner_browser, owner):
    save_month(owner_browser)
    correct = saved_lines(owner, owner_browser)
    wrong = [as_net_fee(one) if one.line_type == "reserve_held" else one for one in correct]
    right, found = calculate(correct), calculate(wrong)
    assert right.contribution.lowest - found.contribution.lowest == D(80)
    assert right.contribution.highest - found.contribution.highest == D(80)
    assert found.expected_payout == right.expected_payout
    assert found.reserve_held.amount == D(0)


def test_a_step_that_is_missing_from_the_bridge_is_an_error():
    known = [SavedLine("amazon_ae", "sale", D(100), D(100)), SavedLine("amazon_ae", "reserve_held", D(-8), D(-8))]
    found = calculate(known)
    assert bridge(found)[-1][1].amount == D(92)
    with pytest.raises(RuntimeError, match="bridge"):
        bridge(replace(found, reserve_held=replace(found.reserve_held, lowest=D(0), highest=D(0))))


# Errors in time


def test_a_month_that_ends_in_utc_puts_the_payout_in_the_wrong_month(owner_browser, monkeypatch):
    """21:00 on 31 January in UTC is 01:00 on 1 February in the UAE."""
    dates = {"settlement-start-date": "15.01.2026 00:00:00 UTC", "settlement-end-date": "31.01.2026 21:00:00 UTC"}
    at_night = STATED | dates
    february = {"from": "2026-02-01", "to": "2026-02-28"}

    def payouts():
        return [analytics(owner_browser, **q)["figures"]["net_payout"]["amount"] for q in ({}, february)]

    saved(owner_browser, amazon(facts=at_night))
    assert payouts() == ["0.00", "570.00"]
    monkeypatch.setattr(cells, "UAE", ZoneInfo("UTC"))
    other = [row | {"settlement-id": "S-2"} for row in (at_night, *AMAZON)]
    saved(owner_browser, report(SETTLEMENT, other))
    assert payouts() == ["570.00", "570.00"], "the wrong one is in January"


def test_the_database_refuses_a_line_on_its_utc_day(owner_browser, owner, monkeypatch):
    late = [row | {"posted-date": "", "posted-date-time": "31.01.2026 21:00:00 UTC"} for row in AMAZON]
    monkeypatch.setattr(cells, "UAE", ZoneInfo("UTC"))
    upload, shown = previewed(owner_browser, amazon(*late))
    assert confirm(owner_browser, upload, shown["preview_fingerprint"]).status_code == 500
    nothing_saved(owner, upload)


# Errors in expenses


EXPENSES = {
    "actual_operating_total": "300.00",
    "actual_excluded_inventory_total": "1000.00",
    "upcoming_operating_total": "75.00",
    "upcoming_excluded_inventory_total": "0.00",
}


@pytest.fixture
def expenses(owner_browser) -> dict[str, dict]:
    tomorrow = (uae_today() + timedelta(days=1)).isoformat()
    found = {
        "rent": create(owner_browser, amount="300.00"),
        "stock": create(owner_browser, amount="1000.00", category="Other", treatment="excluded_inventory"),
        "cheque": create(owner_browser, amount="75.00", date=tomorrow),
        "mistake": create(owner_browser, amount="40.00"),
    }
    deleted(owner_browser, found["mistake"])
    assert totals(owner_browser) == EXPENSES
    return found


def test_stock_as_an_operating_expense(owner_browser, expenses):
    assert put(owner_browser, expenses["stock"], treatment="operating").status_code == 200
    moved = {"actual_operating_total": ("300.00", "1300.00"), "actual_excluded_inventory_total": ("1000.00", "0.00")}
    assert changed(totals(owner_browser), EXPENSES) == moved


def test_a_scheduled_expense_as_an_actual_one(owner_browser, expenses):
    assert put(owner_browser, expenses["cheque"], date=uae_today().isoformat()).status_code == 200
    moved = {"actual_operating_total": ("300.00", "375.00"), "upcoming_operating_total": ("75.00", "0.00")}
    assert changed(totals(owner_browser), EXPENSES) == moved


def test_a_deleted_expense_that_counts(owner_browser, expenses):
    assert restore(owner_browser, expenses["mistake"]).status_code == 200
    assert changed(totals(owner_browser), EXPENSES) == {"actual_operating_total": ("300.00", "340.00")}


# Product costs come with Day 26. Until then the rule can only be broken by calling something a profit


def test_nothing_is_called_a_profit(api):
    schemas = api.openapi()["components"]["schemas"]
    names = {name for schema in schemas.values() for name in schema.get("properties", {})}
    assert {"net_payout", "gross_sales"} <= names
    assert not [name for name in names if "profit" in name or "cogs" in name]


# Floats


def test_an_amount_that_passes_through_a_float_stops_the_upload(owner_browser, owner, monkeypatch):
    correct = lines.amount
    monkeypatch.setattr(lines, "amount", lambda cell: None if correct(cell) is None else float(correct(cell)))
    upload = ready(owner_browser, amazon())
    assert validate(owner_browser, upload).status_code == 500
    nothing_saved(owner, upload)


@pytest.mark.parametrize("mix", [lambda: D(0.1), lambda: D("0.1") < 0.1, lambda: D("0.1") * 0.1])
def test_a_float_inside_a_calculation_is_an_error(mix):
    with money_context(), pytest.raises((FloatOperation, TypeError)):
        mix()


def test_no_module_that_handles_money_mentions_a_float():
    app = Path(lines.__file__).parent
    found = []
    for name in (
        "analytics balance cells engine expenses flags importing lifecycle lines money overview validation vat".split()
    ):
        tree = ast.parse((app / f"{name}.py").read_text())
        notes = {id(one.annotation) for one in ast.walk(tree) if isinstance(one, ast.arg)}  # such as `seconds: float`
        for node in ast.walk(tree):
            is_name = isinstance(node, ast.Name) and node.id == "float" and id(node) not in notes
            if is_name or (isinstance(node, ast.Constant) and isinstance(node.value, float)):
                found.append(f"{name}.py:{node.lineno}")
    assert found == []
