"""Taking a saved report back to save it again, and clearing the history. Nothing counts twice or crosses shops."""

import csv
import io
import zipfile

from app.raw_files import RawFilesUnavailable
from test_currencies import keep, net, read, settlement
from test_expenses import create
from test_flexible_uploads import account_of, save
from test_held_rows import FILE as HELD_FILE
from test_held_rows import decide, done
from test_identification import add_account, identify, inspected
from test_noon_month import NOVEMBER, month, read_all, save_all
from test_payouts import confirm as confirm_payout
from test_payouts import one as payout
from test_products import cost, product
from test_uploads import get, refused

JANUARY = {"from": "2026-01-01", "to": "2026-01-31"}


def reset(person, upload, was_saved=True):
    return person.post(f"/v1/uploads/{upload}/reset", json={"was_saved": was_saved})


def history(person, account=None) -> dict:
    return done(person.get("/v1/saved-history", params={"marketplace_account_id": account} if account else {}))


def clear(person, account=None, **more):
    seen = history(person, account)["uploads"]
    body = {"marketplace_account_id": account, "uploads": seen, "confirm": "CLEAR"} | more
    return person.post("/v1/saved-history/clear", json=body)


def lines_of(person, **range_) -> int:
    text = person.get("/v1/exports/statement-lines", params=JANUARY | range_).text
    return len(list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"), newline=""))))


def states(person) -> list[str]:
    return [upload["state"] for upload in done(person.get("/v1/uploads"))["uploads"]]


# 1. Reset a saved report


def test_a_saved_report_is_taken_back_and_saved_again_without_counting_twice(owner_browser, owner):
    first = keep(owner_browser, settlement("AED"))
    confirm_payout(owner_browser, payout(owner_browser))
    rows = lines_of(owner_browser)
    assert net(owner_browser) == ("AED", "82.50") and rows

    assert done(reset(owner_browser, first))["state"] == "reset"
    assert done(reset(owner_browser, first))["state"] == "reset", "a retry changes nothing"
    assert net(owner_browser) == ("AED", "0.00")
    assert lines_of(owner_browser) == 0
    assert done(owner_browser.get("/v1/payouts", params=JANUARY))["payouts"] == []
    assert done(owner_browser.get("/v1/currencies"))["saved"] == []

    again, shown = read(owner_browser, settlement("AED"))
    assert (shown["rebuild"], shown["replaces"]["statements"]) == (None, []), "the file counts as new"
    done(save(owner_browser, again, shown))
    assert net(owner_browser) == ("AED", "82.50")
    assert lines_of(owner_browser) == rows
    assert payout(owner_browser)["confirmation"], "what arrived at the bank belongs to the payout, not to one upload"
    assert sorted(states(owner_browser)) == ["processed", "reset"]
    kept = owner.execute("select count(*) from app.statements where upload_batch_id = %s", [first]).fetchone()[0]
    assert kept == 1, "the first rows stay for the audit trail"


def test_a_month_is_taken_back_and_the_month_check_follows(owner_browser):
    previews = read_all(owner_browser)
    save_all(owner_browser, previews)
    before, figures = month(owner_browser), done(owner_browser.get("/v1/analytics", params=NOVEMBER))
    assert before["state"] == "matches"
    detail = previews.pop("noon_statement_detail")[0]
    done(reset(owner_browser, detail))
    assert month(owner_browser)["state"] != "matches"
    for upload, _ in previews.values():
        done(reset(owner_browser, upload))
    assert month(owner_browser)["state"] == "empty"
    assert set(states(owner_browser)) == {"reset"}

    save_all(owner_browser, read_all(owner_browser))
    after = month(owner_browser)
    assert [after[name] for name in ("state", "problems", "arrived_amount")] == ["matches", 0, before["arrived_amount"]]
    assert done(owner_browser.get("/v1/analytics", params=NOVEMBER))["figures"] == figures["figures"]


def test_a_report_that_was_taken_back_can_no_longer_be_changed(owner_browser):
    upload = keep(owner_browser, HELD_FILE)
    done(decide(owner_browser, upload, 9, what="sale", amount="20.00"))
    done(reset(owner_browser, upload))
    held = done(owner_browser.get(f"/v1/uploads/{upload}/held-rows"))
    assert held["can_change"] is False
    row = held["rows"][0]["id"]
    refused(owner_browser.post(f"/v1/uploads/{upload}/held-rows/reopen", json={"row_ids": [row]}), 409)
    refused(owner_browser.get(f"/v1/uploads/{upload}/result"), 409)
    refused(owner_browser.put(f"/v1/uploads/{upload}/currency", json={"currency": "USD", "instead_of": "AED"}), 409)
    refused(owner_browser.post(f"/v1/uploads/{upload}/cancel"), 409)
    _, shown = read(owner_browser, HELD_FILE)
    assert shown["decisions"] == [], "a clean start"


# 2. Reset one that is not saved yet


def test_a_draft_goes_back_to_its_files(owner_browser):
    upload, shown = read(owner_browser, settlement("AED"), currency="USD")
    assert shown["currency"] == "USD"
    back = done(reset(owner_browser, upload, was_saved=False))
    empty = ("marketplace_account_id", "report_type", "currency", "currency_found", "currency_note")
    assert back["state"] == "inspected" and [back[name] for name in empty] == [None] * 5
    assert all(file["raw_deleted_at"] is None for file in back["files"])
    assert done(reset(owner_browser, upload, was_saved=False)) == back, "a retry"
    # The preview from before the reset saves nothing
    refused(save(owner_browser, upload, shown), 409)

    found = done(identify(owner_browser, upload, account_of(owner_browser, "amazon_ae")))
    assert found["currency"] == "AED", "what was said before is forgotten"
    for step in ("map", "validate"):
        done(owner_browser.post(f"/v1/uploads/{upload}/{step}"))
    done(save(owner_browser, upload, done(owner_browser.post(f"/v1/uploads/{upload}/preview"))))
    assert net(owner_browser) == ("AED", "82.50")


def test_reset_says_no_to_what_the_person_did_not_see(owner_browser):
    upload, shown = read(owner_browser, settlement("AED"))
    refused(reset(owner_browser, upload, was_saved=True), 409, "changed meanwhile")
    done(save(owner_browser, upload, shown))
    refused(reset(owner_browser, upload, was_saved=False), 409, "changed meanwhile")
    assert net(owner_browser) == ("AED", "82.50")
    cancelled = inspected(owner_browser, settlement("AED"))
    done(owner_browser.post(f"/v1/uploads/{cancelled}/cancel"))
    refused(reset(owner_browser, cancelled, was_saved=False), 409, "has ended")


# 3. Clear the history


def test_clearing_deletes_the_reports_and_leaves_the_rest(owner_browser, owner):
    upload = keep(owner_browser, HELD_FILE)
    done(decide(owner_browser, upload, 9, what="sale", amount="20.00"))
    confirm_payout(owner_browser, payout(owner_browser))
    cost(owner_browser, product(owner_browser, "CUP", **JANUARY))
    create(owner_browser)
    draft = inspected(owner_browser, settlement("AED", ref="S-9"))
    ended = inspected(owner_browser, settlement("AED", ref="S-8"))
    done(owner_browser.post(f"/v1/uploads/{ended}/cancel"))
    shop = done(owner_browser.get("/v1/marketplace-accounts"))
    seen = history(owner_browser)
    assert seen == {
        "marketplace_account_id": None, "uploads": 2, "saved_reports": 1, "decisions": 1, "confirmed_payouts": 1,
    }  # fmt: skip
    organization = owner.execute("select organization_id from app.upload_batches where id = %s", [upload]).fetchone()[0]

    assert done(clear(owner_browser)) == seen
    assert net(owner_browser, "AED") == ("AED", "0.00")
    assert [one["id"] for one in done(owner_browser.get("/v1/uploads"))["uploads"]] == [draft]
    assert owner_browser.get(f"/v1/uploads/{upload}").status_code == 404
    assert len(done(owner_browser.get("/v1/expenses"))["expenses"]) == 1
    assert done(owner_browser.get("/v1/marketplace-accounts")) == shop
    left = {
        table: owner.execute(
            f"select count(*) from app.{table} where organization_id = %s", [organization]
        ).fetchone()[0]
        for table in (
            "statements", "statement_lines", "order_lines", "side_records", "payouts", "payout_confirmations",
            "quarantined_lines", "held_row_decisions", "calculation_runs", "product_costs", "upload_batches",
        )
    }  # fmt: skip
    assert left == dict.fromkeys(left, 0) | {"product_costs": 1, "upload_batches": 1}
    event = owner.execute(
        "select details from app.audit_events where organization_id = %s and event_type = 'history.cleared'",
        [organization],
    ).fetchall()
    assert event == [({"uploads": "2", "saved_reports": "1", "decisions": "1", "confirmed_payouts": "1"},)]
    names = zipfile.ZipFile(io.BytesIO(owner_browser.get("/v1/exports/everything").content)).namelist()
    assert "expenses.csv" in names


def test_the_same_files_can_be_saved_and_rebuilt_after_clearing(owner_browser):
    keep(owner_browser, settlement("AED"))
    done(clear(owner_browser))
    assert done(clear(owner_browser))["uploads"] == 0, "a retry finds nothing left"
    keep(owner_browser, settlement("AED"))
    assert net(owner_browser) == ("AED", "82.50")
    rebuilt, shown = read(owner_browser, settlement("AED"), replace=True)
    assert shown["rebuild"]["changes_nothing"] is True
    done(save(owner_browser, rebuilt, shown, rebuild_anyway=True))
    assert net(owner_browser) == ("AED", "82.50")


def test_only_one_account_is_cleared(owner_browser):
    first = account_of(owner_browser, "amazon_ae")
    keep(owner_browser, HELD_FILE)
    second = add_account(owner_browser, name="Second shop")
    done(
        decide(
            owner_browser, done(owner_browser.get("/v1/uploads"))["uploads"][0]["id"], 9, what="sale", amount="20.00"
        )
    )
    # The report moves to the other account and takes its decision along
    moved = inspected(owner_browser, HELD_FILE)
    assert done(identify(owner_browser, moved, second, replace=True))["needs"] is None
    for step in ("map", "validate"):
        done(owner_browser.post(f"/v1/uploads/{moved}/{step}"))
    done(save(owner_browser, moved, done(owner_browser.post(f"/v1/uploads/{moved}/preview"))))
    before = net(owner_browser)
    held = done(owner_browser.get(f"/v1/uploads/{moved}/held-rows"))

    assert done(clear(owner_browser, first))["uploads"] == 1
    assert net(owner_browser) == before
    after = done(owner_browser.get(f"/v1/uploads/{moved}/held-rows"))
    assert (after["waiting"], after["decided"]) == (held["waiting"], held["decided"]), "its decision still counts"
    assert history(owner_browser, second)["uploads"] == 1


def test_clearing_needs_the_word_the_scope_and_the_right_number(owner_browser):
    keep(owner_browser, settlement("AED"))
    refused(clear(owner_browser, confirm="clear"), 422)
    refused(clear(owner_browser, uploads=7), 409, "Nothing was deleted")
    refused(owner_browser.post("/v1/saved-history/clear", json={"uploads": 1, "confirm": "CLEAR"}), 422)
    assert net(owner_browser) == ("AED", "82.50")


# 4. Who may do it, and to what


def test_nobody_reaches_another_shop(owner_browser, join, browser, new_organization):
    upload = keep(owner_browser, settlement("AED"))
    account = account_of(owner_browser, "amazon_ae")
    new_organization("Other shop", "stranger@example.com")
    stranger = browser()
    stranger.sign_in("stranger@example.com")
    refused(reset(stranger, upload), 404)
    body = {"marketplace_account_id": account, "uploads": 1, "confirm": "CLEAR"}
    refused(stranger.post("/v1/saved-history/clear", json=body), 404)
    refused(stranger.get("/v1/saved-history", params={"marketplace_account_id": account}), 404)
    assert done(clear(stranger))["uploads"] == 0

    viewer, accountant = join("viewer"), join("accountant")
    refused(reset(viewer, upload), 403)
    for person in (viewer, accountant):
        refused(person.post("/v1/saved-history/clear", json=body), 403)
    assert get(owner_browser, upload)["state"] == "processed"
    assert net(owner_browser) == ("AED", "82.50")
    assert reset(accountant, upload).status_code == 200


def test_a_raw_file_that_cannot_be_deleted_stops_the_clearing(owner_browser, api, monkeypatch):
    upload = inspected(owner_browser, settlement("AED"))

    def down(*_):
        raise RawFilesUnavailable

    with monkeypatch.context() as broken:
        broken.setattr(api.state.raw_files, "delete", down)
        owner_browser.post(f"/v1/uploads/{upload}/cancel")
        refused(clear(owner_browser), 503, "nothing was cleared")
        assert get(owner_browser, upload)["state"] == "cancelled"
    assert done(clear(owner_browser))["uploads"] == 1
