"""Held rows can be cleared in two ways: a member says what they are, or the same file is read again.

A row without a readable amount is never "resolved" by a label alone, a decision outlives a rebuild unless the member
sees a conflict and gives it up, and an import that changes nothing is not saved twice.
"""

import uuid
from decimal import Decimal as D

import pytest
from app import lines
from test_analytics import analytics, deductions
from test_cleanup import cleanup, make_older, store  # noqa: F401
from test_identification import NOON_NOTED, NOON_PAYOUTS, ORDERS, SETTLEMENT, add_account, identify, inspected
from test_importing import confirm, previewed, rows, saved
from test_uploads import refused, stored
from test_validation import FACTS, LINES, line, report

pytestmark = pytest.mark.usefixtures("held_as_before")

ODD = line("Order", "ItemPrice", "Eid Surprise", "3.25")
OTHER = line("Order", "ItemFees", "Gift Bag Fee", "-2.00", order_id="404-2")
BAD = line("Order", "ItemPrice", "Principal", "n/a", order_id="404-3")
FILE = report(SETTLEMENT, [FACTS, *LINES, ODD, OTHER, BAD])  # rows 7, 8 and 9 are held. 82.50 is converted


def held(person, upload, expected=200) -> dict:
    response = person.get(f"/v1/uploads/{upload}/held-rows")
    assert response.status_code == expected, response.text
    return response.json()


def row(person, upload, number) -> dict:
    return next(item for item in held(person, upload)["rows"] if item["row_number"] == number)


def decide(person, upload, *numbers, what="other_fees", **more):
    ids = [row(person, upload, number)["id"] for number in numbers]
    return person.post(f"/v1/uploads/{upload}/held-rows/decide", json={"row_ids": ids, "classification": what} | more)


def done(response) -> dict:
    assert response.status_code == 200, response.text
    return response.json()


def reopen(person, upload, *numbers):
    ids = [row(person, upload, number)["id"] for number in numbers]
    return person.post(f"/v1/uploads/{upload}/held-rows/reopen", json={"row_ids": ids})


def statement(person) -> dict:
    (found,) = [item for item in analytics(person)["statements"] if item["is_counted"]]
    return found


@pytest.fixture
def newer_rules(monkeypatch):
    """The app learns a label that it did not know when the file was saved."""

    def learn(kind="sale"):
        monkeypatch.setitem(lines._AMAZON_PRICES, "eidsurprise", kind)

    return learn


def events(owner, kind) -> list:
    return owner.execute(
        "select entity_id, details from app.audit_events where event_type = %s order by created_at desc limit 20",
        [kind],
    ).fetchall()


# By hand


def test_what_can_be_done_about_each_row(owner_browser):
    upload, _ = saved(owner_browser, FILE)
    body = held(owner_browser, upload)
    assert (body["can_change"], body["waiting"], body["decided"]) == (True, 3, 0)
    assert [(r["row_number"], r["reason"], r["amount"], r["action"]) for r in body["rows"]] == [
        (7, "unknown_line_type", "3.25", "classify"),
        (8, "unknown_line_type", "-2.00", "classify"),
        (9, "unreadable_amount", None, "adjust"),
    ]
    assert {"left_out", "sale", "unmapped"} <= set(body["rows"][0]["choices"])


def test_a_classified_row_counts_where_the_member_put_it(owner_browser, owner):
    upload, before = saved(owner_browser, FILE)
    old = statement(owner_browser)
    lines_before = rows(owner, "statement_lines", upload, "row_number, amount_inc_vat")
    done(decide(owner_browser, upload, 8, what="commission"))
    body = analytics(owner_browser)
    now = statement(owner_browser)
    assert (old["net_payout"], now["net_payout"]) == ("82.50", "80.50")
    assert deductions(body)["commission"] == "17.00", "15.00 of the report and 2.00 by hand"
    assert (now["held_rows"], now["manual_rows"], now["manual_amount"], now["typed_amount"]) == (2, 1, "-2.00", "0.00")
    assert now["difference"] == old["difference"], "the amount was read before and after, so the check is the same"
    assert body["figures"]["by_hand"] == {
        "rows": 1, "amount": "-2.00", "typed_rows": 0, "typed_amount": "0.00", "rebuilt_statements": 0,
    }  # fmt: skip
    assert body["figures"]["vat"]["fees_without_vat_facts"] == "17.00", "nobody knows the VAT of a decided row"
    assert rows(owner, "statement_lines", upload, "row_number, amount_inc_vat") == lines_before
    assert owner_browser.get(f"/v1/uploads/{upload}/result").json() == before, "the saved result is history"
    done(reopen(owner_browser, upload, 8))
    assert statement(owner_browser) == old


@pytest.mark.parametrize(
    ("what", "gross", "vat_on_sales"),
    [("sale", "103.25", "5.00"), ("vat_on_sales", "100.00", "8.25"), ("reimbursements", "100.00", "5.00")],
)
def test_each_meaning_keeps_the_sum_of_the_payout(owner_browser, what, gross, vat_on_sales):
    upload, _ = saved(owner_browser, FILE)
    done(decide(owner_browser, upload, 7, what=what))
    body = analytics(owner_browser)
    figures = body["figures"]
    assert (figures["net_payout"]["amount"], figures["gross_sales"]["amount"]) == ("85.75", gross)
    assert figures["vat"]["on_sales"] == vat_on_sales
    left = D(gross) + D(body["vat_on_sales_in_payout"]) - sum(D(item["amount"]) for item in body["deductions"])
    assert left == D("85.75")


def test_a_row_without_an_amount_is_not_resolved_by_a_label(owner_browser, owner):
    upload, _ = saved(owner_browser, FILE)
    refused(decide(owner_browser, upload, 9, what="sale"), 409, "cannot be accepted as it is")
    refused(decide(owner_browser, upload, 7, 9, what="sale"), 409, "cannot be accepted as it is")
    assert held(owner_browser, upload)["waiting"] == 3, "all or none"
    refused(decide(owner_browser, upload, 9, what="sale", amount="0"), 422, "must not be zero")
    refused(decide(owner_browser, upload, 9, what="left_out", amount="5.00"), 422, "needs no amount")
    assert held(owner_browser, upload)["waiting"] == 3
    refused(decide(owner_browser, upload, 7, 8, what="sale", amount="1.00"), 409, "one row")


def test_a_manual_adjustment_counts_and_never_makes_a_check_pass(owner_browser):
    stated = FACTS | {"total-amount": "92.50"}  # 82.50, and 10.00 that cannot be read
    upload, _ = saved(owner_browser, report(SETTLEMENT, [stated, *LINES, BAD]))
    assert (statement(owner_browser)["balance"], statement(owner_browser)["difference"]) == ("failed", "-10.00")
    body = done(decide(owner_browser, upload, 7, what="sale", amount="10.00"))
    assert body["rows"][0]["decision"]["kind"] == "adjustment" and body["rows"][0]["amount"] is None
    now = statement(owner_browser)
    assert (now["net_payout"], now["typed_amount"], now["held_rows"]) == ("92.50", "10.00", 0)
    assert (now["balance"], now["difference"]) == ("failed", "-10.00"), "a typed amount is no evidence"


def test_a_double_row_can_be_left_out(owner_browser):
    second = report(SETTLEMENT, [FACTS | {"total-amount": ""}, LINES[0]])
    upload, _ = saved(owner_browser, [report(SETTLEMENT, [FACTS, *LINES]), second])
    (double,) = held(owner_browser, upload)["rows"]
    assert double["reason"] == "duplicate_row" and double["choices"][-1] == "left_out"
    before = statement(owner_browser)
    done(decide(owner_browser, upload, double["row_number"], what="left_out"))
    now = statement(owner_browser)
    assert (now["net_payout"], now["held_amount"], now["manual_amount"]) == (before["net_payout"], "0.00", "0.00")
    assert (before["balance"], now["balance"]) == ("failed", "passed")


def test_the_same_decision_twice_and_another_one(owner_browser, owner):
    upload, _ = saved(owner_browser, FILE)
    first = done(decide(owner_browser, upload, 7, 8))
    assert first["decided"] == 2
    assert done(decide(owner_browser, upload, 7, 8)) == first
    refused(decide(owner_browser, upload, 7, what="sale"), 409, "Take it back first")
    ids = {uuid.UUID(item["id"]) for item in first["rows"]}
    logged = [details for entity, details in events(owner, "held_row.classified") if entity in ids]
    assert logged == [{"classification": "other_fees"}] * 2, "codes only, and no amount"
    done(reopen(owner_browser, upload, 7))
    done(reopen(owner_browser, upload, 7))
    assert len([1 for entity, _ in events(owner, "held_row.reopened") if entity in ids]) == 1


def test_who_may_decide(owner_browser, join, browser, new_organization):
    upload, _ = saved(owner_browser, FILE)
    new_organization("Other shop", "stranger@example.com")
    stranger = browser()
    stranger.sign_in("stranger@example.com")
    accountant, viewer = join("accountant"), join("viewer")
    body = held(viewer, upload)
    ids = {"row_ids": [body["rows"][0]["id"]]}
    held(stranger, upload, 404)
    for person, status in ((viewer, 403), (stranger, 404)):
        refused(person.post(f"/v1/uploads/{upload}/held-rows/decide", json=ids | {"classification": "sale"}), status)
        refused(person.post(f"/v1/uploads/{upload}/held-rows/reopen", json=ids), status)
    assert held(owner_browser, upload) == body
    assert done(decide(accountant, upload, 7))["decided"] == 1


def test_rows_of_one_upload_only(owner_browser):
    upload, _ = saved(owner_browser, FILE)
    other, _ = saved(
        owner_browser,
        report(
            SETTLEMENT,
            [
                FACTS | {"settlement-id": "S-2"},
                ODD | {"settlement-id": "S-2"},
                *[item | {"settlement-id": "S-2"} for item in LINES],
            ],
        ),
    )
    foreign = held(owner_browser, other)["rows"][0]["id"]
    body = {"row_ids": [foreign], "classification": "sale"}
    refused(owner_browser.post(f"/v1/uploads/{upload}/held-rows/decide", json=body), 404, "not found in this upload")


def test_rows_that_belong_to_no_statement_need_the_file(owner_browser):
    order = {
        "amazon-order-id": "404-1", "purchase-date": "2026-01-05", "order-status": "Shipped", "sku": "CUP",
        "quantity": "1", "currency": "AED", "item-price": "50.00", "item-tax": "0",
    }  # fmt: skip
    upload, _ = saved(owner_browser, report(ORDERS, [order, order | {"amazon-order-id": "404-2", "item-price": "n/a"}]))
    (item,) = held(owner_browser, upload)["rows"]
    assert (item["action"], item["choices"]) == ("upload_again", ["left_out"])
    refused(decide(owner_browser, upload, 3, what="sale"), 409, "can only be skipped")


# From the same file


def test_a_rebuild_reads_the_file_with_the_rules_of_today(owner_browser, owner, raw_folder, newer_rules):
    first, _ = saved(owner_browser, FILE)
    newer_rules()
    upload, shown = previewed(owner_browser, FILE)
    rebuild = shown["rebuild"]
    assert rebuild["replaced_uploads"] == [first] and rebuild["changes_nothing"] is False
    assert rebuild["prior"] == {
        "converted_rows": 4, "converted_amount": "82.50", "waiting_rows": 3, "waiting_amount": "1.25",
        "manual_rows": 0, "manual_amount": "0.00",
    }  # fmt: skip
    assert rebuild["rebuilt"] == {
        "converted_rows": 5, "converted_amount": "85.75", "waiting_rows": 2, "waiting_amount": "-2.00",
        "manual_rows": 0, "manual_amount": "0.00",
    }  # fmt: skip
    assert statement(owner_browser)["net_payout"] == "82.50", "nothing changes before the member confirms"
    result = done(confirm(owner_browser, upload, shown["preview_fingerprint"]))
    assert result["rebuild"] == rebuild and result["replaced"]["statements"][0]["statement_ref"] == "S-1"
    now = statement(owner_browser)
    assert (now["net_payout"], now["held_rows"], now["is_rebuilt"], now["upload_id"]) == ("85.75", 2, True, upload)
    assert stored(raw_folder) == [], "the file is deleted again"
    assert len(rows(owner, "statement_lines", first, "row_number, component")) == 4, "the earlier import is kept"
    assert events(owner, "upload.rebuilt")[0] == (uuid.UUID(upload), {"replaced_upload": first})
    assert held(owner_browser, first)["can_change"] is False
    refused(decide(owner_browser, first, 7), 409, "newer import replaced")


def test_the_same_reading_is_not_saved_twice(owner_browser):
    first, _ = saved(owner_browser, FILE)
    upload, shown = previewed(owner_browser, FILE)
    assert shown["rebuild"]["changes_nothing"] is True
    refused(confirm(owner_browser, upload, shown["preview_fingerprint"]), 409, "exactly as before")
    assert statement(owner_browser)["upload_id"] == first


def try_again(person, *files, **more) -> dict:
    accounts = person.get("/v1/marketplace-accounts").json()
    response = identify(person, inspected(person, *files), more.get("account") or accounts[0]["id"])
    assert response.status_code == 200, response.text
    return response.json()


def test_a_file_without_waiting_rows_is_refused(owner_browser):
    whole = report(SETTLEMENT, [FACTS, *LINES])
    saved(owner_browser, whole)
    body = try_again(owner_browser, whole)
    assert (body["needs"], body["upload"]["state"], body["upload"]["failure_code"]) == ("replace", "inspected", None)
    assert "none of its rows waits" in body["files"][0]["problem"]["detail"]


def test_a_file_whose_rows_were_all_decided_is_refused(owner_browser):
    content = report(SETTLEMENT, [FACTS, *LINES, ODD])
    upload, _ = saved(owner_browser, content)
    done(decide(owner_browser, upload, 7))
    assert "none of its rows waits" in try_again(owner_browser, content)["files"][0]["problem"]["detail"]


def test_an_old_file_cannot_push_out_a_newer_one(owner_browser):
    saved(owner_browser, FILE)
    saved(owner_browser, report(SETTLEMENT, [FACTS, *LINES, OTHER]))
    assert "newer file has replaced" in try_again(owner_browser, FILE)["files"][0]["problem"]["detail"]


def test_a_rebuild_needs_the_same_account_and_all_the_files(owner_browser):
    second = report(SETTLEMENT, [FACTS | {"settlement-id": "S-2"}, LINES[0] | {"settlement-id": "S-2"}])
    saved(owner_browser, [FILE, second])
    other = add_account(owner_browser, name="Second shop")
    problem = try_again(owner_browser, FILE, second, account=other)["files"][0]["problem"]
    assert "another marketplace account" in problem["detail"]
    first_account = next(a["id"] for a in owner_browser.get("/v1/marketplace-accounts").json() if a["id"] != other)
    problem = try_again(owner_browser, FILE, account=first_account)["files"][0]["problem"]
    assert "upload all of them at once" in problem["detail"]
    assert try_again(owner_browser, FILE, second, account=first_account)["upload"]["state"] == "identified"


def test_an_export_without_statement_numbers_can_be_rebuilt(owner_browser):
    """Its rows would otherwise look as if they were saved already, because their days are in the earlier import."""

    def row(kind, sales, total):
        return {
            "Reference Nr": "R-1", "Transaction Date": "2026-01-10", "Transaction Type": kind, "Currency": "AED",
            "Net Proceeds": sales, "Total": total,
        }  # fmt: skip

    content = report(NOON_NOTED, [row("Order", "100", "100"), row("Balance Transfer", "85", "85")], ",")
    saved(owner_browser, content, "noon")
    _, shown = previewed(owner_browser, content, "noon")
    assert shown["rows"] == {"read": 2, "converted": 1, "ignored": {}, "held_for_review": 1}
    assert shown["rebuild"]["changes_nothing"] is True


# Decisions and rebuilds together


def test_a_decision_outlives_a_rebuild(owner_browser, owner, newer_rules):
    first, _ = saved(owner_browser, FILE)
    done(decide(owner_browser, first, 8, what="commission"))
    done(decide(owner_browser, first, 9, what="sale", amount="20.00"))
    newer_rules()
    upload, shown = previewed(owner_browser, FILE)
    assert [(d["row_number"], d["fate"], d["follows_report"]) for d in shown["decisions"]] == [
        (8, "kept", False), (9, "kept", False),
    ]  # fmt: skip
    assert (shown["rebuild"]["rebuilt"]["waiting_rows"], shown["rebuild"]["rebuilt"]["manual_rows"]) == (0, 2)
    assert shown["rebuild"]["prior"]["manual_amount"] == shown["rebuild"]["rebuilt"]["manual_amount"] == "18.00"
    done(confirm(owner_browser, upload, shown["preview_fingerprint"]))
    now = statement(owner_browser)
    assert (now["net_payout"], now["manual_rows"], now["typed_amount"]) == ("103.75", 2, "20.00")
    body = held(owner_browser, upload)
    assert [r["decision"]["is_carried"] for r in body["rows"]] == [True, True]
    assert held(owner_browser, first)["decided"] == 2, "the earlier state is kept too"
    done(reopen(owner_browser, upload, 8))
    assert statement(owner_browser)["net_payout"] == "105.75"


def test_a_reading_that_agrees_takes_over(owner_browser, newer_rules):
    first, _ = saved(owner_browser, FILE)
    done(decide(owner_browser, first, 7, what="sale"))
    before = statement(owner_browser)
    newer_rules()
    upload, shown = previewed(owner_browser, FILE)
    (decision,) = shown["decisions"]
    assert (decision["fate"], decision["follows_report"]) == ("no_longer_needed", True)
    done(confirm(owner_browser, upload, shown["preview_fingerprint"]))
    now = statement(owner_browser)
    assert (now["net_payout"], now["manual_rows"]) == (before["net_payout"], 0), "it counts once"


def conflict(person, newer_rules) -> tuple[str, str, dict]:
    first, _ = saved(person, FILE)
    done(decide(person, first, 7, what="reimbursements"))
    newer_rules()
    upload, shown = previewed(person, FILE)
    (decision,) = shown["decisions"]
    assert decision["fate"] == "conflict"
    assert decision["report"] == [{"classification": "sale", "amount": "3.25"}]
    return first, upload, shown


def test_in_a_conflict_the_decision_stays_by_default(owner_browser, owner, newer_rules):
    first, upload, shown = conflict(owner_browser, newer_rules)
    assert shown["rows"]["converted"] == 4 and shown["rows"]["held_for_review"] == 3
    assert shown["rebuild"]["changes_nothing"] is False
    done(confirm(owner_browser, upload, shown["preview_fingerprint"]))
    body = analytics(owner_browser)
    assert deductions(body)["reimbursements"] == "-3.25"
    assert body["figures"]["gross_sales"]["amount"] == "100.00"
    assert statement(owner_browser)["net_payout"] == "85.75"
    assert row(owner_browser, upload, 7)["reason"] == "member_decision"
    # Again the same file: the conflict is shown again, and keeping the decision would save nothing new
    again, shown = previewed(owner_browser, FILE)
    assert shown["decisions"][0]["fate"] == "conflict" and shown["rebuild"]["changes_nothing"] is True
    refused(confirm(owner_browser, again, shown["preview_fingerprint"]), 409, "exactly as before")
    assert held(owner_browser, first)["decided"] == 1


def use_report(person, upload, shown, *ids):
    return person.post(
        f"/v1/uploads/{upload}/confirm",
        json={
            "preview_fingerprint": shown["preview_fingerprint"],
            "use_report": list(ids),
            "currency": shown["currency"],
        },
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )


def test_in_a_conflict_the_member_can_choose_the_report(owner_browser, owner, newer_rules):
    _, upload, shown = conflict(owner_browser, newer_rules)
    decision = shown["decisions"][0]["decision_id"]
    refused(use_report(owner_browser, upload, shown, str(uuid.uuid4())), 409, "not about this preview")
    result = done(use_report(owner_browser, upload, shown, decision))
    assert result["decisions"][0]["follows_report"] is True
    assert result["rows"]["converted"] == 5
    body = analytics(owner_browser)
    assert body["figures"]["gross_sales"]["amount"] == "103.25"
    assert "reimbursements" not in deductions(body)
    assert statement(owner_browser)["manual_rows"] == 0
    ended = [entity for entity, _ in events(owner, "held_row.decision_ended")]
    assert uuid.UUID(decision) in ended


def test_a_decision_after_the_preview_stops_the_save(owner_browser, newer_rules):
    first, _ = saved(owner_browser, FILE)
    newer_rules()
    upload, shown = previewed(owner_browser, FILE)
    done(decide(owner_browser, first, 7, what="reimbursements"))
    refused(confirm(owner_browser, upload, shown["preview_fingerprint"]), 409, "no longer the same")
    assert statement(owner_browser)["manual_rows"] == 1


@pytest.mark.parametrize(("typed", "fate"), [("20.00", "no_longer_needed"), ("25.00", "conflict")])
def test_a_typed_amount_meets_one_that_can_be_read_now(owner_browser, monkeypatch, typed, fate):
    first, _ = saved(owner_browser, FILE)
    done(decide(owner_browser, first, 9, what="sale", amount=typed))
    real = lines.amount
    monkeypatch.setattr(lines, "amount", lambda cell, *more: D(20) if cell == "n/a" else real(cell, *more))
    upload, shown = previewed(owner_browser, FILE)
    assert [d["fate"] for d in shown["decisions"]] == [fate]
    done(confirm(owner_browser, upload, shown["preview_fingerprint"]))
    now = statement(owner_browser)
    assert D(now["net_payout"]) == D("82.50") + D(typed)
    assert now["typed_amount"] == ("0.00" if fate == "no_longer_needed" else typed)


def test_another_file_with_the_same_statement_keeps_the_decisions(owner_browser):
    first, _ = saved(owner_browser, FILE)
    done(decide(owner_browser, first, 7, what="sale"))
    done(decide(owner_browser, first, 8, what="commission"))
    corrected = report(SETTLEMENT, [FACTS, OTHER, *LINES, line("Order", "ItemFees", "Commission", "-1.00")])
    upload, shown = previewed(owner_browser, corrected)
    assert shown["rebuild"] is None, "it is another file"
    assert [(d["row_number"], d["fate"]) for d in shown["decisions"]] == [(7, "cannot_be_kept"), (8, "kept")]
    done(confirm(owner_browser, upload, shown["preview_fingerprint"]))
    (item,) = held(owner_browser, upload)["rows"]
    assert (item["row_number"], item["decision"]["classification"]) == (3, "commission")


def test_two_rows_with_the_same_facts_are_not_guessed(owner_browser):
    first, _ = saved(owner_browser, FILE)
    done(decide(owner_browser, first, 8, what="commission"))
    twice = [OTHER, OTHER | {"amount-description": "Gift Box Fee"}]
    _, shown = previewed(owner_browser, report(SETTLEMENT, [FACTS, *LINES, *twice]))
    assert [d["fate"] for d in shown["decisions"]] == ["cannot_be_kept"]


def test_payout_lists_have_nothing_to_classify(owner_browser):
    listed = {
        "Payout ID": "P-1", "Payout Date": "2026-01-31", "Currency": "AED", "Total Sales (AED)": "1.00",
        "Net Payout Amount (AED)": "1.00",
    }  # fmt: skip
    twice = report(NOON_PAYOUTS, [listed, listed], ",")
    upload, _ = saved(owner_browser, twice, "noon")
    assert {item["action"] for item in held(owner_browser, upload)["rows"]} == {"upload_again"}


def test_a_rebuild_that_is_left_open_is_deleted_after_a_day(
    owner_browser,
    cleanup,  # noqa: F811
    owner,
    raw_folder,
    newer_rules,
):
    """The 24-hour deletion treats it like any other upload, and what was saved stays."""
    saved(owner_browser, FILE)
    newer_rules()
    upload, _ = previewed(owner_browser, FILE)
    assert len(stored(raw_folder)) == 1
    make_older(owner, upload)
    cleanup.run_once()
    assert stored(raw_folder) == []
    assert owner_browser.get(f"/v1/uploads/{upload}").json()["state"] == "expired"
    assert statement(owner_browser)["net_payout"] == "82.50"
