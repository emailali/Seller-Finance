"""Files that differ from what the app expects: other names, layouts, dates and signs, damaged rows, helper files, and
what a member can say about them. No file may fail, and no row may be held, because of what the app does not know."""

import json
from decimal import Decimal as D
from pathlib import Path

import pytest
from test_analytics import analytics, deductions
from test_held_rows import decide, done, held
from test_identification import NOON_STATEMENT, SETTLEMENT, add_account, identify, inspected, map_columns, mappings
from test_importing import confirm, preview, rows, saved
from test_inspection import pack, parts
from test_uploads import refused, stored
from test_validation import FACTS, LINES, line, noon, report, validate

FILES = Path(__file__).parents[1] / "fixtures" / "uploads"
DECEMBER = {"from": "2026-12-01", "to": "2026-12-31"}


def file(name) -> bytes:
    return (FILES / name).read_bytes()


def account_of(person, marketplace="noon") -> str:
    accounts = person.get("/v1/marketplace-accounts").json()
    return next((a["id"] for a in accounts if a["marketplace"] == marketplace), None) or add_account(
        person, marketplace
    )


def read(person, *files, marketplace="noon", file_type="csv", period=None, **answers) -> tuple[str, dict, dict]:
    """The upload, what Identify said and the preview. Every row must be accounted for."""
    upload = inspected(person, *files, file_type=file_type)
    found = done(identify(person, upload, account_of(person, marketplace), **answers))
    assert found["upload"]["state"] == "identified", found["needs"]
    done(map_columns(person, upload))
    done(validate(person, upload))
    path = f"/v1/uploads/{upload}/preview"
    shown = done(person.post(path, json={"period": period}) if period else preview(person, upload))
    count = shown["rows"]
    assert count["read"] == count["converted"] + sum(count["ignored"].values()) + count["held_for_review"]
    return upload, found, shown


def save(person, upload, shown, **more):
    return person.post(
        f"/v1/uploads/{upload}/confirm",
        json={"preview_fingerprint": shown["preview_fingerprint"], "currency": shown["currency"]} | more,
        headers={"Idempotency-Key": f"{upload}-{len(json.dumps(more))}"},
    )


def reasons(shown) -> list:
    return [(item["row_number"], item["reason"], item["amount"]) for item in shown["held_for_review"]["items"]]


def totals(shown) -> dict:
    return {item["line_type"]: item["amount"] for item in shown["converted"]["totals"]}


# The sample files


def test_a_noon_export_with_other_names_and_mixed_signs(owner_browser):
    """Two lines of text on top, day before month, "AED 1,200.00", "(120.00)", and one row with fees above zero."""
    upload, found, shown = read(owner_browser, file("noon_transactions_renamed.csv"))
    fields = {column["header"]: column["field"] for column in found["files"][0]["sheets"][0]["columns"]}
    assert fields["Txn Date"] == "posted_on" and fields["VAT on commission"] == "fee_vat"
    assert fields["Remarks"] is None
    # 1200 + 100 + 100 sold. 120 + 10 + 10 commission. 6 + 0.50 + 0.50 of VAT
    assert totals(shown) == {"sale": "1400.00", "fee": "-140.00", "vat": "-7.00", "unmapped": "20.50"}
    # The file has no column for the fulfilment, so 5.50 more than its columns add up to is no error of that row
    labels = {item["label"]: item["amount"] for item in shown["converted"]["unmapped_labels"]}
    assert labels == {"Loyalty Bonus": "15.00", "Not in the columns that were read": "5.50"}
    assert reasons(shown) == [(8, "unreadable_amount", None)]
    (item,) = shown["held_for_review"]["items"]
    assert (item["order_ref"], item["posted_on"], item["action"]) == ("NAE-1005", "2026-12-09", "adjust")
    (statement,) = shown["converted"]["statements"]
    assert (statement["period_start"], statement["period_end"]) == ("2026-12-05", "2026-12-08")
    done(save(owner_browser, upload, shown))
    body = analytics(owner_browser, **DECEMBER)
    assert body["figures"]["net_payout"]["amount"] == "1273.50"
    assert deductions(body)["unmapped"] == "-20.50", "in the payout, and in no other figure"


def test_noon_orders_as_tabs_with_a_serial_date(owner_browser, owner):
    upload, _, shown = read(owner_browser, file("noon_orders.tsv"), file_type="csv")
    assert (shown["report_type"], shown["held_for_review"]["rows"]) == ("noon_orders", 0)
    done(save(owner_browser, upload, shown))
    kept = rows(owner, "order_lines", upload, "order_ref, marketplace_sku, order_status, sold_on::text")
    assert kept == [
        ("NAE-1001", "MUG-01", "shipped", "2026-12-05"),
        ("NAE-1002", None, "shipped", "2026-12-06"),
        ("NAE-1009", "MUG-01", "unknown", "2026-12-06"),
    ]


def test_a_tax_invoice(owner_browser):
    _, _, shown = read(owner_browser, file("uae_fee_tax_invoice.csv"))
    (record,) = shown["converted"]["side_records"]
    assert (record["kind"], record["rows"], record["amount"]) == ("fee_invoice", 2, "126.00")  # 136.50 - 10.50
    assert reasons(shown) == [(4, "amounts_do_not_add_up", "99.00")]


def test_a_bank_statement_shows_deposits_only(owner_browser, owner):
    upload = inspected(owner_browser, file("bank_statement.csv"))
    assert done(identify(owner_browser, upload, account_of(owner_browser)))["needs"] == "currency"
    upload, _, shown = read(owner_browser, file("bank_statement.csv"), currency="AED")
    (record,) = shown["converted"]["side_records"]
    assert (record["kind"], record["amount"], shown["rows"]["ignored"]) == ("bank_credit", "1163.50", {"no_deposit": 1})
    done(save(owner_browser, upload, shown))
    assert "OFFICE RENT" not in str(owner.execute("select r::text from app.side_records r").fetchall())
    figures = analytics(owner_browser, **DECEMBER)["figures"]
    assert figures["net_payout"]["amount"] == "0.00", "a deposit is proof of a payout, and no payout of its own"


def test_a_damaged_settlement(owner_browser):
    _, _, shown = read(owner_browser, file("amazon_settlement_cut_off.csv"), marketplace="amazon_ae")
    assert totals(shown) == {"sale": "100.00", "fee": "-15.00"}
    assert reasons(shown) == [(4, "unreadable_amount", None), (6, "broken_row", None)]
    assert shown["converted"]["statements"][0]["statement_ref"] == "994810221"


def test_a_helper_file_does_not_stop_the_others(owner_browser, raw_folder):
    upload, found, shown = read(owner_browser, file("helper_summary.csv"), file("noon_transactions_renamed.csv"))
    assert [f["problem"] and f["problem"]["code"] for f in found["files"]] == ["unknown_report", None]
    assert shown["rows"]["converted"] == 4
    done(save(owner_browser, upload, shown))
    assert stored(raw_folder) == []


# Columns that a member matches

ODD_NAMES = b"When,What,Thing,How much\n2026-12-05,sold,MUG,100.00\n2026-12-06,taken,MUG,-15.00\n"
MATCHED = {"1": "posted_on", "2": "line_type", "3": "marketplace_sku", "4": "net_amount"}


def by_hand(person, upload, columns=MATCHED, kind="noon_transactions"):
    file_id = person.get(f"/v1/uploads/{upload}").json()["files"][0]["id"]
    return {
        "report_type": kind,
        "currency": "AED",
        "sheets": [{"file_id": file_id, "sheet_number": 1, "columns": columns}],
    }


def test_columns_matched_by_hand_are_remembered(owner_browser, owner):
    account = account_of(owner_browser)
    upload = inspected(owner_browser, ODD_NAMES)
    asked = done(identify(owner_browser, upload, account))
    assert (asked["needs"], asked["upload"]["state"]) == ("columns", "inspected")
    assert [c["looks_like"] for c in asked["files"][0]["sheets"][0]["columns"]] == ["date", "text", "text", "amount"]
    matched = by_hand(owner_browser, upload)
    without = by_hand(owner_browser, upload, {"1": "posted_on"})
    refused(identify(owner_browser, upload, account, **without), 422, "cannot do without")
    refused(identify(owner_browser, upload, account, **by_hand(owner_browser, upload, {"4": "iban"})), 422)
    found = done(identify(owner_browser, upload, account, **matched))
    assert (found["needs"], found["report_type"]) == (None, "noon_transactions")
    done(map_columns(owner_browser, upload))
    shown = done(validate(owner_browser, upload))
    assert (totals(shown), shown["held_for_review"]["rows"]) == ({"unmapped": "85.00"}, 0)
    kept = str(mappings(owner, account))
    assert "How much" not in kept and "how-much" not in kept, "never the names of the file"

    again = inspected(owner_browser, ODD_NAMES.replace(b"100.00", b"200.00"))
    assert done(identify(owner_browser, again, account, currency="AED"))["report_type"] == "noon_transactions"
    other = add_account(owner_browser, "noon", "Second shop")
    third = inspected(owner_browser, ODD_NAMES.replace(b"100.00", b"300.00"))
    assert done(identify(owner_browser, third, other))["needs"] == "columns", "remembered for one account"


def test_a_match_of_one_shop_is_unknown_to_another(owner_browser, browser, new_organization):
    upload = inspected(owner_browser, ODD_NAMES)
    account = account_of(owner_browser)
    done(identify(owner_browser, upload, account, **by_hand(owner_browser, upload)))
    done(map_columns(owner_browser, upload))
    new_organization("Other shop", "stranger@example.com")
    stranger = browser()
    stranger.sign_in("stranger@example.com")
    theirs = inspected(stranger, ODD_NAMES)
    assert done(identify(stranger, theirs, account_of(stranger)))["needs"] == "columns"


def test_the_only_column_of_dates_is_the_date(owner_browser):
    names = [
        "Partner SKU" if name == "sku" else "When it was" if name == "posted-date" else name for name in SETTLEMENT
    ]
    names = [name for name in names if name != "posted-date-time"]
    content = report(names, [row | {"When it was": row["posted-date"], "currency": "AED"} for row in LINES])
    _, _, shown = read(owner_browser, content, marketplace="amazon_ae")
    assert shown["converted"]["statements"][0]["period_start"] == "2026-01-05"


# Tabs


def sheet(headers, *lines) -> str:
    def cells(values):
        return "<row>" + "".join(f'<c t="inlineStr"><is><t>{v}</t></is></c>' for v in values) + "</row>"

    return "".join(map(cells, [headers, *lines]))


def test_a_summary_tab_is_left_out_until_a_member_asks(owner_browser):
    lines = [[row.get(name, "") for name in SETTLEMENT] for row in (FACTS, *LINES)]
    held_lines = [[(row | {"settlement-id": "S-2", "currency": "AED"}).get(n, "") for n in SETTLEMENT] for row in LINES]
    book = pack(parts({"Anomalies": sheet(SETTLEMENT, *held_lines), "Data": sheet(SETTLEMENT, *lines)}))
    upload, _, shown = read(owner_browser, book, marketplace="amazon_ae", file_type="xlsx")
    assert [s["statement_ref"] for s in shown["converted"]["statements"]] == ["S-1"]
    assert [(s["sheet"], s["sheet_number"], s["rows"]) for s in shown["unused_sheets"]] == [("Anomalies", 1, 5)]
    owner_browser.post(f"/v1/uploads/{upload}/cancel")

    upload = inspected(owner_browser, book, file_type="xlsx")
    file_id = owner_browser.get(f"/v1/uploads/{upload}").json()["files"][0]["id"]
    choice = [{"file_id": file_id, "sheet_number": n, "is_used": n == 1} for n in (1, 2)]
    done(identify(owner_browser, upload, account_of(owner_browser, "amazon_ae"), sheets=choice))
    done(map_columns(owner_browser, upload))
    shown = done(validate(owner_browser, upload))
    assert [s["statement_ref"] for s in shown["converted"]["statements"]] == ["S-2"]


# Dates


def test_a_member_can_say_that_the_month_comes_first(owner_browser):
    content = b"Date,Order Nr,Type,Commission,Net Amount,Currency\n02/12/2026,N1,Order,-1.00,9.00,AED\n"
    _, _, shown = read(owner_browser, content)
    assert [note["code"] for note in shown["file_notes"]] == ["day_first"]
    assert shown["converted"]["statements"][0]["period_start"] == "2026-12-02"
    _, _, shown = read(owner_browser, content, month_first=True)
    assert shown["converted"]["statements"][0]["period_start"] == "2026-02-12"
    assert [note["code"] for note in shown["file_notes"]] == ["month_first"]


def test_rows_without_any_date_ask_for_the_period(owner_browser):
    content = b"Order Nr,Type,Commission,Net Amount,Currency\nN1,Order,-1.00,9.00,AED\n"
    upload, _, shown = read(owner_browser, content)
    assert (shown["needs_period"], shown["preview_fingerprint"]) == (True, None)
    backwards = {"period": ["2026-12-31", "2026-12-01"]}
    refused(owner_browser.post(f"/v1/uploads/{upload}/preview", json=backwards), 422, "must not be after")
    shown = done(owner_browser.post(f"/v1/uploads/{upload}/preview", json={"period": ["2026-12-01", "2026-12-31"]}))
    assert shown["needs_period"] is False
    done(save(owner_browser, upload, shown))
    assert analytics(owner_browser, **DECEMBER)["figures"]["net_payout"]["amount"] == "9.00"


# Saved before


def test_replace_and_rebuild_anyway(owner_browser):
    whole = report(SETTLEMENT, [FACTS, *LINES])
    first, _ = saved(owner_browser, whole)
    account = account_of(owner_browser, "amazon_ae")
    upload = inspected(owner_browser, whole)
    assert done(identify(owner_browser, upload, account))["needs"] == "replace"
    assert done(identify(owner_browser, upload, account, replace=True))["upload"]["state"] == "identified"
    done(map_columns(owner_browser, upload))
    done(validate(owner_browser, upload))
    shown = done(preview(owner_browser, upload))
    assert (shown["can_repeat"], shown["rebuild"]["changes_nothing"]) == (True, True)
    done(confirm(owner_browser, upload, shown["preview_fingerprint"]))
    body = analytics(owner_browser)
    assert body["figures"]["net_payout"]["amount"] == "82.50", "replaced, and never counted twice"
    assert [row["upload_id"] for row in body["statements"] if row["is_counted"]] == [upload]
    assert first != upload


def test_a_reading_without_changes_is_saved_only_on_request(owner_browser):
    waiting = report(SETTLEMENT, [FACTS, *LINES, BAD])
    first, _ = saved(owner_browser, waiting)
    upload, _, shown = read(owner_browser, waiting, marketplace="amazon_ae")
    refused(confirm(owner_browser, upload, shown["preview_fingerprint"]), 409, "exactly as before")
    done(save(owner_browser, upload, shown, rebuild_anyway=True))
    (row,) = [row for row in analytics(owner_browser)["statements"] if row["is_counted"]]
    assert (row["upload_id"], row["net_payout"]) == (upload, "82.50")


def test_a_file_saved_to_the_wrong_account_can_be_moved(owner_browser):
    whole = report(SETTLEMENT, [FACTS, *LINES])
    saved(owner_browser, whole)
    right = add_account(owner_browser, name="Second shop")
    upload = inspected(owner_browser, whole)
    assert done(identify(owner_browser, upload, right))["needs"] == "replace"
    done(identify(owner_browser, upload, right, replace=True))
    done(map_columns(owner_browser, upload))
    done(validate(owner_browser, upload))
    done(save(owner_browser, upload, done(preview(owner_browser, upload))))
    assert analytics(owner_browser)["figures"]["net_payout"]["amount"] == "82.50"


# Decisions about held rows and unknown labels, before anything is saved

BAD = line("Order", "ItemPrice", "Principal", "n/a", order_id="404-3")
ODD = line("Order", "ItemFees", "Gift Bag Fee", "-2.00")
OTHER = line("Order", "ItemPrice", "Principal", "9.00", marketplace_name="Amazon.sa")
MIXED = report([*SETTLEMENT, *(["marketplace-name"] if "marketplace-name" not in SETTLEMENT else [])],
               [FACTS | {"total-amount": "90.50"}, *LINES, ODD, BAD, OTHER])  # fmt: skip


def test_decisions_in_the_preview(owner_browser):
    upload, _, shown = read(owner_browser, MIXED, marketplace="amazon_ae")
    items = {item["row_number"]: item for item in shown["held_for_review"]["items"]}
    assert {number: item["action"] for number, item in items.items()} == {8: "adjust", 9: "skip_only"}
    before = totals(shown)
    assert before["unmapped"] == "-2.00"

    def of(number, what, **more):
        place = {name: items[number][name] for name in ("file_id", "sheet_number", "row_number")}
        return place | {"classification": what} | more

    refused(save(owner_browser, upload, shown, rows=[of(8, "sale")]), 409, "cannot be accepted as it is")
    refused(save(owner_browser, upload, shown, rows=[of(9, "sale")]), 409, "can only be skipped")
    refused(save(owner_browser, upload, shown, rows=[of(8, "left_out") | {"row_number": 2}]), 409, "not held")
    unknown = {"label": "Order / ItemFees / Nothing", "classification": "commission"}
    assert save(owner_browser, upload, shown, labels=[unknown]).status_code in (409, 422)
    assert owner_browser.get(f"/v1/uploads/{upload}").json()["state"] == "previewed", "nothing was saved"

    label = {"label": "Order / ItemFees / Gift Bag Fee", "classification": "other_fees"}
    choices = {"rows": [of(8, "sale", amount="10.00"), of(9, "left_out")], "labels": [label]}
    done(save(owner_browser, upload, shown, **choices))
    body = analytics(owner_browser)
    # 82.50 of the report, 2.00 less for the fee that the member named, and 10.00 typed in. The skipped row is nowhere
    assert body["figures"]["net_payout"]["amount"] == "90.50"
    assert deductions(body)["other_fees"] == "2.00" and "unmapped" not in deductions(body)
    assert body["figures"]["by_hand"]["typed_amount"] == "10.00"
    (row,) = [row for row in body["statements"] if row["is_counted"]]
    assert row["balance"] != "passed", "a typed amount never makes a check pass"
    assert held(owner_browser, upload)["waiting"] == 0


def test_an_edited_amount_keeps_the_one_of_the_report(owner_browser):
    good, wrong = noon("Order", "100.00", "-10.00", "-0.50", "89.50"), noon("Order", "100", "-10", "-0.50", "95.00")
    upload, _ = saved(owner_browser, report(NOON_STATEMENT, [good, wrong], ","), "noon")
    body = done(decide(owner_browser, upload, 3, what="sale", amount="89.50"))
    (row,) = body["rows"]
    assert (row["reason"], row["amount"]) == ("amounts_do_not_add_up", "95.00")
    found = analytics(owner_browser)["figures"]
    assert (found["net_payout"]["amount"], found["by_hand"]["typed_amount"]) == ("179.00", "89.50")


@pytest.mark.parametrize("content", [b"", b"\n\n\n", b"\x00\x01\x02\x03" * 50])
def test_what_is_still_refused(owner_browser, content):
    from test_uploads import inspect, send, start

    upload = start(owner_browser)
    if send(owner_browser, upload, content).status_code == 201:
        assert inspect(owner_browser, upload).json()["upload"]["state"] == "failed"
    assert D(analytics(owner_browser)["figures"]["net_payout"]["amount"]) == 0
