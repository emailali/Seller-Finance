"""Payouts, and what a member says that the bank received (Day 24)."""

import threading

import pytest
from test_analytics import JANUARY, analytics
from test_flags import by_kind
from test_held_rows import FILE, ODD
from test_identification import NOON_NOTED, NOON_PAYOUTS, NOON_STATEMENT, SETTLEMENT
from test_importing import saved, transaction
from test_profit_errors import AMAZON, NOON, NOON_LISTED, amazon, save_month
from test_side_lists import SCHEDULE
from test_validation import FACTS, LINES, report

pytestmark = pytest.mark.usefixtures("held_as_before")


def payouts(person, expected=200, **query):
    response = person.get("/v1/payouts", params=JANUARY | query)
    assert response.status_code == expected, response.text
    return response.json()


def one(person, ref="S-1", **query):
    (found,) = [payout for payout in payouts(person, **query)["payouts"] if payout["payout_ref"] == ref]
    return found


def confirm(person, payout, amount=None, expected=201, day="2026-01-16", more=None):
    body = {
        "account_id": payout["account_id"], "payout_ref": payout["payout_ref"],
        "bank_amount": amount or payout["expected"], "received_on": day, "expected": payout["expected"],
        "currency": "AED",
    } | (more or {})  # fmt: skip
    response = person.post("/v1/payouts/confirm", json=body)
    assert response.status_code == expected, response.text
    return response.json()


def take_back(person, payout, expected=204):
    name = {"account_id": payout["account_id"], "payout_ref": payout["payout_ref"], "currency": "AED"}
    response = person.post("/v1/payouts/take-back", json=name)
    assert response.status_code == expected, response.text


BALANCED = report(SETTLEMENT, [FACTS, *LINES])


def test_the_month_by_hand(owner_browser):
    save_month(owner_browser)
    body = payouts(owner_browser)
    assert [
        (p["payout_ref"], p["origin"], p["expected"], p["expected_from"], p["net_payout"], p["listed"], p["paid_on"])
        for p in body["payouts"]
    ] == [
        ("P-1", "statement", "447.50", "list", "447.50", "447.50", "2026-01-31"),
        ("S-1", "statement", "573.25", "statement", "570.00", None, "2026-01-16"),
    ], "Noon's list and its statement are one deposit"
    amazon_payout = body["payouts"][1]
    assert (amazon_payout["held_rows"], amazon_payout["held_amount"]) == (1, "3.25")
    assert (amazon_payout["report_check"], amazon_payout["reserve_held"]) == ("passed", "80.00")
    assert body["totals"] == {
        "expected": "1020.75", "payouts": 2, "confirmed": 0, "received": None, "difference": None,
        "waiting": 2, "waiting_amount": "1020.75", "listed_only": 0, "listed_only_amount": "0.00",
        "reserve_held": "80.00", "reserve_released": "0.00",
    }  # fmt: skip


def test_a_deposit_that_matches(owner_browser):
    saved(owner_browser, BALANCED)
    answer = confirm(owner_browser, one(owner_browser))
    assert answer["state"] == "confirmed" and answer == one(owner_browser)
    assert (answer["confirmation"]["bank_amount"], answer["confirmation"]["difference"]) == ("82.50", "0.00")
    totals = payouts(owner_browser)["totals"]
    assert (totals["confirmed"], totals["received"], totals["difference"], totals["waiting"]) == (
        1, "82.50", "0.00", 0,
    )  # fmt: skip
    body = analytics(owner_browser)
    assert body["figures"]["bank"] == {
        "confirmed_statements": 1, "statements": 1, "amount": "82.50", "difference": "0.00",
    }  # fmt: skip
    assert (body["statements"][0]["bank"], body["statements"][0]["bank_amount"]) == ("passed", "82.50")
    assert by_kind(owner_browser).keys().isdisjoint({"unconfirmed_payout", "bank_mismatch", "statement_mismatch"})


def test_a_deposit_that_differs_changes_no_figure_and_is_flagged(owner_browser):
    saved(owner_browser, BALANCED)
    before = analytics(owner_browser)["figures"]["net_payout"]["amount"]
    answer = confirm(owner_browser, one(owner_browser), "80.00")
    assert (answer["state"], answer["confirmation"]["difference"], answer["expected"]) == ("differs", "-2.50", "82.50")
    after = analytics(owner_browser)
    assert after["figures"]["net_payout"]["amount"] == before
    assert after["health"]["state"] == "discrepancy"
    found = by_kind(owner_browser)
    assert (found["bank_mismatch"]["count"], found["bank_mismatch"]["amount"]) == (1, "2.50")
    assert found["bank_mismatch"]["names"] == ["S-1"]
    assert "statement_mismatch" not in found, "the report itself is in order"


def test_taking_it_back_keeps_the_history(owner_browser, owner):
    saved(owner_browser, BALANCED)
    payout = one(owner_browser)
    confirm(owner_browser, payout, "80.00")
    confirm(owner_browser, payout, "82.50", expected=409)
    take_back(owner_browser, payout)
    take_back(owner_browser, payout)
    again = one(owner_browser)
    assert (again["state"], again["confirmation"]) == ("waiting", None)
    assert [(row["bank_amount"], row["received_on"]) for row in again["taken_back"]] == [("80.00", "2026-01-16")]
    assert confirm(owner_browser, again)["state"] == "confirmed"
    events = owner.execute(
        """select e.event_type from app.audit_events e
           join app.marketplace_accounts a on a.organization_id = e.organization_id
           where a.id = %s and e.event_type like 'payout.%%' order by e.created_at""",
        [payout["account_id"]],
    ).fetchall()
    assert [row[0] for row in events] == ["payout.confirmed", "payout.confirmation_taken_back", "payout.confirmed"]


def test_sending_it_twice_saves_it_once(owner_browser):
    saved(owner_browser, BALANCED)
    payout = one(owner_browser)
    first = confirm(owner_browser, payout)
    assert confirm(owner_browser, payout, expected=200) == first
    confirm(owner_browser, payout, day="2026-01-17", expected=409)


def test_two_people_at_the_same_time(owner_browser, owner):
    saved(owner_browser, BALANCED)
    payout = one(owner_browser)
    found = []

    def send(amount):
        body = {
            "account_id": payout["account_id"], "payout_ref": "S-1", "bank_amount": amount,
            "received_on": "2026-01-16", "expected": "82.50", "currency": "AED",
        }  # fmt: skip
        found.append(owner_browser.post("/v1/payouts/confirm", json=body).status_code)

    threads = [threading.Thread(target=send, args=[amount]) for amount in ("82.50", "80.00", "81.00", "79.00")]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert sorted(found) == [201, 409, 409, 409]
    live = owner.execute(
        "select count(*) from app.payout_confirmations where marketplace_account_id = %s and voided_at is null",
        [payout["account_id"]],
    ).fetchone()
    assert live == (1,)


def test_a_rebuild_keeps_the_confirmation(owner_browser):
    """The new import states its payout under a new id, and the number stays the same."""
    saved(owner_browser, FILE)
    payout = one(owner_browser)
    confirm(owner_browser, payout)
    saved(owner_browser, report(SETTLEMENT, [FACTS, *LINES, ODD]))
    after = one(owner_browser)
    assert after["upload_id"] != payout["upload_id"]
    assert (after["state"], after["confirmation"]["bank_amount"]) == ("confirmed", payout["expected"])


def test_a_newer_report_with_another_total(owner_browser):
    saved(owner_browser, BALANCED)
    old = one(owner_browser)
    confirm(owner_browser, old)
    more = [row | ({"amount": "110.00"} if row["amount"] == "100.00" else {}) for row in LINES]
    saved(owner_browser, report(SETTLEMENT, [FACTS | {"total-amount": "92.50"}, *more]))
    now = one(owner_browser)
    assert (now["expected"], now["state"], now["confirmation"]["difference"]) == ("92.50", "differs", "-10.00")
    take_back(owner_browser, now)
    confirm(owner_browser, old, expected=409)  # the page of somebody who did not reload
    assert confirm(owner_browser, now)["state"] == "confirmed"


def test_noon_without_its_list_of_payouts(owner_browser):
    """No report states a total, so the sum of the rows is what the bank should have. The list then agrees or not."""
    saved(owner_browser, report(NOON_STATEMENT, [NOON], ","), "noon")
    payout = one(owner_browser, "P-1")
    assert (payout["expected"], payout["expected_from"], payout["report_check"]) == (
        "447.50", "worked_out", "not_possible",
    )  # fmt: skip
    confirm(owner_browser, payout, day="2026-02-01")
    assert analytics(owner_browser)["health"]["state"] == "matched"
    listed = NOON_LISTED | {"Total Sales (AED)": "440.00", "Net Payout Amount (AED)": "440.00"}
    saved(owner_browser, report(NOON_PAYOUTS, [listed], ","), "noon")
    now = one(owner_browser, "P-1")
    assert (now["expected"], now["expected_from"], now["report_check"], now["state"]) == (
        "440.00", "list", "failed", "differs",
    )  # fmt: skip


def test_a_payout_that_only_stands_on_the_list(owner_browser):
    saved(owner_browser, report(NOON_PAYOUTS, [NOON_LISTED], ","), "noon")
    body = payouts(owner_browser)
    (payout,) = body["payouts"]
    assert (payout["origin"], payout["expected"], payout["net_payout"]) == ("list", "447.50", None)
    totals = body["totals"]
    assert (totals["expected"], totals["waiting"], totals["listed_only"], totals["listed_only_amount"]) == (
        "0.00", 0, 1, "447.50",
    )  # fmt: skip
    assert "unconfirmed_payout" not in by_kind(owner_browser)
    assert confirm(owner_browser, payout, day="2026-02-01")["state"] == "confirmed"
    saved(owner_browser, report(NOON_STATEMENT, [NOON], ","), "noon")
    assert one(owner_browser, "P-1")["origin"] == "statement"
    assert one(owner_browser, "P-1")["state"] == "confirmed", "the same deposit, now with its statement"


def test_the_payouts_of_a_transactions_export(owner_browser):
    rows = [transaction("2026-01-01", ref="T-1"), transaction("2026-01-20", "Payment", "-60", "T-2")]
    saved(owner_browser, report(NOON_NOTED, rows, ","), "noon")
    (payout,) = payouts(owner_browser)["payouts"]
    assert (payout["origin"], payout["payout_ref"], payout["expected"]) == ("export", "T-2", "60.00")
    assert by_kind(owner_browser)["unconfirmed_payout"]["count"] == 1
    confirm(owner_browser, payout, day="2026-02-01")
    assert "unconfirmed_payout" not in by_kind(owner_browser)


def test_nothing_is_due(owner_browser):
    facts = FACTS | {"total-amount": "-15.00"}
    saved(owner_browser, report(SETTLEMENT, [facts, *(row for row in LINES if row["amount"] == "-15.00")]))
    assert one(owner_browser)["state"] == "no_deposit_due"
    assert payouts(owner_browser)["totals"]["waiting"] == 0
    assert "unconfirmed_payout" not in by_kind(owner_browser)


def test_a_payout_of_exactly_nothing_is_not_waited_for(owner_browser):
    rows = [row for row in LINES if row["amount"] == "-15.00"]
    saved(owner_browser, report(SETTLEMENT, [FACTS | {"total-amount": "0.00"}, *rows, rows[0] | {"amount": "15.00"}]))
    assert (one(owner_browser)["expected"], one(owner_browser)["state"]) == ("0.00", "no_deposit_due")


def test_a_reserve_that_came_back(owner_browser):
    back = LINES[3] | {"amount-description": "Previous Reserve Amount Balance", "amount": "20.00"}
    saved(owner_browser, report(SETTLEMENT, [FACTS | {"total-amount": "102.50"}, *LINES, back]))
    page = payouts(owner_browser)
    for found in (page["totals"], page["payouts"][0]):
        assert (found["reserve_held"], found["reserve_released"]) == ("7.50", "20.00")


def test_a_schedule_is_shown_apart_and_only_as_it_is_now(owner_browser):
    def schedule(status):
        row = dict(zip(SCHEDULE, ("S-9", "2026-02-01", "Payout", status, "500", "AED"), strict=True))
        saved(owner_browser, report(SCHEDULE, [row], ","))

    saved(owner_browser, BALANCED)
    schedule("Scheduled")
    before = payouts(owner_browser)
    assert [(p["record_ref"], p["state"], p["amount"]) for p in before["planned"]] == [("S-9", "pending", "500.00")]
    assert (before["totals"]["payouts"], before["totals"]["expected"]) == (1, "82.50"), "a plan is in no total"
    schedule("Paid")
    february = payouts(owner_browser, **{"from": "2026-02-01", "to": "2026-02-28"})
    assert [(p["state"], february["planned_total"]) for p in february["planned"]] == [("done", 1)]
    assert payouts(owner_browser)["planned"] == []


def test_the_day_of_the_deposit_is_today_at_the_latest(owner_browser, owner):
    saved(owner_browser, BALANCED)
    today, tomorrow = owner.execute("select app.uae_today()::text, (app.uae_today() + 1)::text").fetchone()
    confirm(owner_browser, one(owner_browser), day=tomorrow, expected=422)
    confirm(owner_browser, one(owner_browser), day=today)


def test_the_page_agrees_with_analytics(owner_browser):
    save_month(owner_browser)
    confirm(owner_browser, one(owner_browser), "573.00")
    confirm(owner_browser, one(owner_browser, "P-1"), day="2026-02-01")
    for marketplace in ("all", "amazon_ae", "noon"):
        here = payouts(owner_browser, marketplace=marketplace)
        there = analytics(owner_browser, marketplace=marketplace)["figures"]["bank"]
        assert (here["totals"]["received"], here["totals"]["difference"]) == (there["amount"], there["difference"])
        assert sum(p["state"] == "differs" for p in here["payouts"]) == (marketplace != "noon")


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"bank_amount": "-1.00"}, 422),
        ({"bank_amount": 82.5}, 422),
        ({"received_on": "2999-01-01"}, 422),
        ({"payout_ref": "S-2"}, 404),
        ({"payout_ref": " "}, 422),
        ({"account_id": "00000000-0000-4000-8000-000000000000"}, 404),
        ({"expected": "82.49"}, 409),
        ({"iban": "AE00"}, 422),
    ],
)
def test_what_is_refused(owner_browser, change, status):
    saved(owner_browser, BALANCED)
    confirm(owner_browser, one(owner_browser), expected=status, more=change)
    assert one(owner_browser)["state"] == "waiting"


def test_a_range_without_statements(owner_browser):
    saved(owner_browser, BALANCED)
    body = payouts(owner_browser, **{"from": "2026-02-01", "to": "2026-02-28"})
    assert (body["payouts"], body["latest_statement_on"]) == ([], "2026-01-14")


def test_amounts_below_a_fils(owner_browser):
    rows = [row for row in AMAZON if row["amount"] == "1000.00"]
    saved(
        owner_browser, amazon(*(row | {"amount": "10.005"} for row in rows), facts=FACTS | {"total-amount": "10.005"})
    )
    payout = one(owner_browser)
    assert payout["expected"] == "10.01"
    assert confirm(owner_browser, payout)["state"] == "confirmed"
    assert analytics(owner_browser)["statements"][0]["bank"] == "passed"


def test_another_organization_and_a_viewer(owner_browser, browser, new_organization, join):
    saved(owner_browser, BALANCED)
    payout = one(owner_browser)
    confirm(owner_browser, payout)
    viewer = join("viewer")
    assert one(viewer)["state"] == "confirmed"
    take_back(viewer, payout, expected=403)
    confirm(viewer, payout, expected=403)
    new_organization("Other shop", "stranger@example.com")
    other = browser()
    other.sign_in("stranger@example.com")
    assert payouts(other)["payouts"] == []
    confirm(other, payout, expected=404)
    take_back(other, payout)
    assert one(owner_browser)["state"] == "confirmed"
