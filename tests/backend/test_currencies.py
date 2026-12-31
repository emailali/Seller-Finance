"""Reports in any currency: found in the files, confirmed by a member, never guessed, never added up with another."""

import csv
import io
from decimal import Decimal as D

import pytest
from app.cells import amount
from app.inspect_worker import currencies_in
from test_analytics import analytics
from test_expenses import create, post
from test_flexible_uploads import account_of, save
from test_held_rows import FILE as HELD_FILE
from test_held_rows import decide, done
from test_identification import NOON_PAYOUTS, SETTLEMENT, identify, inspected, map_columns
from test_importing import preview
from test_payouts import confirm as confirm_payout
from test_payouts import one as payout
from test_products import cost, product
from test_side_lists import RETURNS
from test_uploads import get, refused
from test_validation import FACTS, LINES, report, validate

JANUARY = {"from": "2026-01-01", "to": "2026-01-31"}


def settlement(currency, ref="S-1", rows=LINES) -> bytes:
    return report(SETTLEMENT, [row | {"settlement-id": ref} for row in [FACTS | {"currency": currency}, *rows]])


def ask(person, *files, marketplace="amazon_ae", **answers) -> tuple[str, dict]:
    upload = inspected(person, *files)
    return upload, done(identify(person, upload, account_of(person, marketplace), **answers))


def read(person, *files, **answers) -> tuple[str, dict]:
    upload, found = ask(person, *files, **answers)
    assert found["needs"] is None, found["currency_found"]
    done(map_columns(person, upload))
    done(validate(person, upload))
    return upload, done(preview(person, upload))


def keep(person, *files, **answers) -> str:
    upload, shown = read(person, *files, **answers)
    done(save(person, upload, shown))
    return upload


def change(person, upload, to, instead_of):
    return person.put(f"/v1/uploads/{upload}/currency", json={"currency": to, "instead_of": instead_of})


def net(person, currency=None) -> tuple[str, str]:
    found = analytics(person, **({"currency": currency} if currency else {}))
    return found["currency"], found["figures"]["net_payout"]["amount"]


# 1. A currency that the files name is shown, and saved only after a member confirms it


@pytest.mark.parametrize("code", ["AED", "USD", "GBP", "SAR", "EUR", "JPY"])
def test_a_detected_currency_is_confirmed_and_shown_everywhere(owner_browser, code):
    upload, shown = read(owner_browser, settlement(code))
    assert (shown["currency"], shown["upload"]["currency"], shown["upload"]["currency_found"]) == (code,) * 3
    path, headers = f"/v1/uploads/{upload}/confirm", {"Idempotency-Key": f"confirm-{upload}"}
    body = {"preview_fingerprint": shown["preview_fingerprint"]}
    refused(owner_browser.post(path, json=body, headers=headers), 409, f"The files say {code}. Confirm this currency")
    other = "USD" if code != "USD" else "AED"
    refused(owner_browser.post(path, json=body | {"currency": other}, headers=headers), 409, f"preview is in {code}")
    assert net(owner_browser) == ("AED", "0.00"), "nothing is saved without a yes"
    done(owner_browser.post(path, json=body | {"currency": code}, headers=headers))

    assert net(owner_browser) == (code, "82.50")
    assert done(owner_browser.get("/v1/currencies")) == {
        "current": code, "saved": [{"currency": code, "reports": 1, "expenses": 0}],
    }  # fmt: skip
    for page in ("overview", "payouts", "fees", "products", "reconciliation", "analytics/orders"):
        assert done(owner_browser.get(f"/v1/{page}", params=JANUARY))["currency"] == code, page
    for kind in ("statement-lines", "held-rows", "orders", "payouts", "products"):
        text = owner_browser.get(f"/v1/exports/{kind}", params=JANUARY).content.decode("utf-8-sig")
        header = next(csv.reader(io.StringIO(text)))
        assert {name[-5:] for name in header if name.endswith(")")} == {f"({code})"}, kind


@pytest.mark.parametrize("header", ["Net Payout Amount (USD)", "Net Payout Amount USD", "Net payout amount [usd]"])
def test_a_currency_that_only_the_headers_name(owner_browser, header):
    names = [name for name in NOON_PAYOUTS if name != "Currency"]
    names = [header if "Net Payout" in name else name.replace("AED", "USD") for name in names]
    row = {"Payout ID": "P-1", "Payout Date": "2026-01-31", "Total Sales (USD)": "90", header: "90"}
    _, found = ask(owner_browser, report(names, [row], ","), marketplace="noon")
    assert (found["needs"], found["currency"], found["report_type"]) == (None, "USD", "noon_payout_summary")


def test_a_line_above_the_table_names_the_currency(owner_browser):
    names = [name for name in SETTLEMENT if name != "currency"]
    rows = [[row.get(name, "") for name in names] for row in (FACTS, *LINES)]
    content = (
        b"Statement for Fatima Example. Currency: GBP\n" + "\n".join("\t".join(r) for r in [names, *rows]).encode()
    )
    upload, found = ask(owner_browser, content)
    assert (found["needs"], found["currency"]) == (None, "GBP")
    assert get(owner_browser, upload)["currency_note"] == "Currency: GBP", "without the name in front of it"


# 2. A missing, unclear or mixed currency is asked for, and nothing goes on without an answer


@pytest.mark.parametrize(
    ("files", "found", "codes"),
    [
        ([settlement("")], "missing", []),
        ([settlement("$")], "unclear", ["USD", "AUD", "CAD", "HKD", "NZD", "SGD"]),
        ([settlement("AED"), settlement("USD", "S-2")], "mixed", ["AED", "USD"]),
        ([settlement("AED"), settlement("", "S-2")], "partly", ["AED"]),
        ([settlement("KWD")], "not_possible", ["KWD"]),
        ([settlement("see the note below")], "missing", []),
    ],
)
def test_an_uncertain_currency_stops_the_upload_until_a_member_answers(owner_browser, files, found, codes):
    upload, asked = ask(owner_browser, *files)
    assert (asked["needs"], asked["upload"]["state"], asked["currency"]) == ("currency", "inspected", None)
    assert (asked["currency_found"]["found"], asked["currency_found"]["codes"]) == (found, codes)
    for step in ("map", "validate", "preview"):
        assert owner_browser.post(f"/v1/uploads/{upload}/{step}").status_code == 409, "no way around the question"
    account = account_of(owner_browser, "amazon_ae")
    for wrong in ("KWD", "XXX", "dollars", ""):
        assert identify(owner_browser, upload, account, currency=wrong).status_code == 422
    answer = done(identify(owner_browser, upload, account, currency="usd"))
    assert (answer["needs"], answer["currency"], answer["upload"]["state"]) == (None, "USD", "identified")


def test_a_list_without_amounts_is_not_asked(owner_browser):
    row = {"return-date": "2026-01-10", "order-id": "404-1", "sku": "CUP", "quantity": "1"}
    upload = keep(owner_browser, report(RETURNS, [row]))
    assert get(owner_browser, upload)["currency"] is None
    refused(change(owner_browser, upload, "USD", "AED"), 409, "no amounts")


# 3. Notes of any kind


@pytest.mark.parametrize(
    ("note", "codes"),
    [
        (" aed ", ("AED",)), ("U.A.E. Dirhams", ("AED",)), ("د.إ", ("AED",)), ("درهم", ("AED",)), ("€", ("EUR",)),
        ("US Dollars!", ("USD",)), ("Amounts in GBP (£)", ("GBP",)), ("ريال سعودي", None), ("$", None),
        ("AED / USD", ("AED", "USD")), ("", ()), ("   ", ()), ("n/a", ()), ("???", ()), ("🙂", ()), ("\x00\ufeff", ()),
        ("as agreed by phone", ()), ("all top sellers", ()), ("x" * 100_000, ()), ("(" * 5_000, ()),
    ],
)  # fmt: skip
def test_no_note_is_an_error(note, codes):
    found = currencies_in(note)
    assert len(found) > 1 if codes is None else found == codes


@pytest.mark.parametrize("note", ["see the note below", "???", "🙂", "TBC", "n.a.", "=cmd()", "x" * 300])
def test_a_note_that_names_no_currency_holds_no_row_and_is_shown(owner_browser, note):
    rows = [LINES[0] | {"currency": note}, *LINES[1:]]
    upload, shown = read(owner_browser, settlement("AED", rows=rows))
    assert (shown["rows"]["held_for_review"], shown["currency"]) == (0, "AED")
    assert "currency_unread" in [item["code"] for item in shown["file_notes"]]
    kept = shown["upload"]
    assert kept["currency_note_is_unread"] is True
    assert note[:100] in kept["currency_note"], "as printed, next to the code and never in its place"
    done(save(owner_browser, upload, shown))
    assert net(owner_browser) == ("AED", "82.50")


def test_a_note_keeps_no_address_and_no_phone_number(owner_browser):
    rows = [LINES[0] | {"currency": "ask fatima@example.com or +971 50 123 4567"}, *LINES[1:]]
    upload, _ = read(owner_browser, settlement("AED", rows=rows))
    note = get(owner_browser, upload)["currency_note"]
    assert "example.com" not in note and "123" not in note and "ask" in note


# 4. Two currencies are never added up


def test_a_mixed_file_never_adds_up_two_currencies(owner_browser):
    dollars = {"currency": "USD", "settlement-id": "S-2"}
    rows = [FACTS | {"currency": "AED"}, *LINES, LINES[0] | dollars, LINES[0] | {"amount": "$ 7.00"}]
    _, shown = read(owner_browser, report(SETTLEMENT, rows), currency="AED")
    held = {row["reason"]: (row["rows"], row["amount"]) for row in shown["held_for_review"]["reasons"]}
    assert held == {"unsupported_currency": (2, "0.00")}, "their amounts are in no sum, not even of the held rows"
    assert sum(D(total["amount"]) for total in shown["converted"]["totals"]) == D("82.50")


def test_each_currency_has_pages_of_its_own(owner_browser):
    keep(owner_browser, settlement("AED"))
    keep(owner_browser, settlement("USD", "S-2"))
    assert net(owner_browser) == ("USD", "82.50"), "the one that was saved last"
    assert net(owner_browser, "AED") == ("AED", "82.50") and net(owner_browser, "GBP") == ("GBP", "0.00")
    saved = done(owner_browser.get("/v1/currencies"))["saved"]
    assert [(item["currency"], item["reports"]) for item in saved] == [("USD", 1), ("AED", 1)]
    for path in ("payouts", "overview", "analytics", "fees"):
        texts = [str(done(owner_browser.get(f"/v1/{path}", params=JANUARY | {"currency": c}))) for c in ("AED", "USD")]
        assert "165.00" not in texts[0] + texts[1], path
    assert [item["payout_ref"] for item in done(owner_browser.get("/v1/payouts", params=JANUARY))["payouts"]] == ["S-2"]
    assert owner_browser.get("/v1/overview", params=JANUARY | {"currency": "Dirham"}).status_code == 422


def test_costs_and_expenses_stay_with_their_currency(owner_browser):
    keep(owner_browser, settlement("USD"))
    one = product(owner_browser, "CUP")
    cost(owner_browser, one, "40.00")  # in AED, so it says nothing about a sale in dollars
    assert product(owner_browser, "CUP")["costs"] == []
    cost(owner_browser, one, "11.00", currency="USD")
    assert [item["unit_cost"] for item in product(owner_browser, "CUP")["costs"]] == ["11.00"]

    create(owner_browser, amount="10.00")
    create(owner_browser, amount="7.00", currency="USD")
    totals = {}
    for code in ("AED", "USD"):
        body = done(owner_browser.get("/v1/expenses", params={"currency": code}))
        totals[code] = body["totals"]["actual_operating_total"], {item["currency"] for item in body["expenses"]}
    assert totals == {"AED": ("10.00", {"AED"}), "USD": ("7.00", {"USD"})}
    assert post(owner_browser, currency=None).status_code == 422, "nothing is taken to be AED"


# 5. Changing it later


def test_a_correction_moves_the_report_and_counts_nothing_twice(owner_browser, owner):
    upload = keep(owner_browser, settlement("AED"))
    confirm_payout(owner_browser, payout(owner_browser))
    before = owner.execute("select id::text, amount_inc_vat, currency from app.statement_lines order by id").fetchall()
    refused(change(owner_browser, upload, "GBP", "USD"), 409, "changed this currency meanwhile")
    assert done(change(owner_browser, upload, "USD", "AED"))["currency"] == "USD"
    assert done(change(owner_browser, upload, "USD", "AED"))["currency"] == "USD", "a retry"
    assert (net(owner_browser, "AED"), net(owner_browser, "USD")) == (("AED", "0.00"), ("USD", "82.50"))
    assert payout(owner_browser)["confirmation"] is None, "what the bank received in AED is no amount in USD"
    after = owner.execute("select id::text, amount_inc_vat, currency from app.statement_lines order by id").fetchall()
    assert before == after, "no saved row is touched"
    done(change(owner_browser, upload, "AED", "USD"))
    assert net(owner_browser) == ("AED", "82.50") and payout(owner_browser)["confirmation"]
    events = owner.execute(
        "select details from app.audit_events where entity_id = %s"
        " and event_type = 'upload.currency_changed' order by created_at",
        [upload],
    )
    assert [row[0] for row in events] == [{"from": "AED", "to": "USD"}, {"from": "USD", "to": "AED"}]


def test_a_rebuild_in_another_currency_replaces_and_does_not_add(owner_browser):
    first = keep(owner_browser, settlement("AED"))
    upload, shown = read(owner_browser, settlement("AED"), replace=True, currency="USD")
    assert (shown["currency"], shown["upload"]["currency_found"]) == ("USD", "AED")
    assert shown["rows"]["held_for_review"] == 0, "the member corrected what every row says"
    assert (shown["rebuild"]["prior_currencies"], shown["rebuild"]["changes_nothing"]) == (["AED"], False)
    done(save(owner_browser, upload, shown))
    assert (net(owner_browser, "AED"), net(owner_browser, "USD")) == (("AED", "0.00"), ("USD", "82.50"))
    refused(change(owner_browser, upload, "KWD", "USD"), 422)
    assert get(owner_browser, first)["currency"] == "AED"


def test_an_amount_typed_in_one_currency_is_not_carried_into_another(owner_browser):
    first = keep(owner_browser, HELD_FILE)
    done(decide(owner_browser, first, 9, what="sale", amount="20.00"))
    _, same = read(owner_browser, HELD_FILE, replace=True)
    assert [item["fate"] for item in same["decisions"]] == ["kept"]
    _, other = read(owner_browser, HELD_FILE, replace=True, currency="USD")
    assert [item["fate"] for item in other["decisions"]] == ["cannot_be_kept"]


def test_who_may_change_a_currency(owner_browser, join, browser, new_organization):
    upload = keep(owner_browser, settlement("AED"))
    new_organization("Other shop", "stranger@example.com")
    stranger = browser()
    stranger.sign_in("stranger@example.com")
    refused(change(join("viewer"), upload, "USD", "AED"), 403)
    refused(change(stranger, upload, "USD", "AED"), 404)
    assert change(join("accountant"), upload, "USD", "AED").status_code == 200


def test_an_amount_with_a_sign_of_its_own():
    assert amount("US$ 1,200.50", ["USD"]) == D("1200.50")
