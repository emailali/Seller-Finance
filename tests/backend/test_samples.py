"""The sample files of the project owner, from the upload to the figures, and how a good file can differ.

Every figure here was worked out by hand from the files, which hold invented data only.
"""

import json
import re
from pathlib import Path

import pytest
from app import codes
from app.cells import why_no_amount
from app.inspect_worker import UNSOLVED, Formulas
from test_analytics import analytics
from test_identification import (
    NOON_NOTED,
    NOON_STATEMENT,
    SETTLEMENT,
    add_account,
    identify,
    inspected,
    map_columns,
)
from test_importing import confirm, preview, previewed, saved
from test_validation import FACTS, LINES, line, noon, report, validate, validated

WITH_CURRENCY = [row | {"currency": "AED"} for row in LINES]  # without a row of facts, each one must state it
SAMPLES = Path(__file__).parents[1] / "fixtures" / "synthetic"
DECEMBER = {"from": "2026-12-01", "to": "2026-12-31"}


def sample(name):
    return (SAMPLES / name).read_bytes()


def read(person, name, marketplace="amazon_ae", kind=None, currency=None):
    """To the preview, with the answers that the page would ask for."""
    accounts = person.get("/v1/marketplace-accounts").json()
    account = next((a["id"] for a in accounts if a["marketplace"] == marketplace), None)
    upload = inspected(person, sample(name), file_type=name.rsplit(".")[-1])
    more = {"report_type": kind, "currency": currency}
    found = identify(person, upload, account or add_account(person, marketplace), **more).json()
    assert found["upload"]["state"] == "identified", found
    assert map_columns(person, upload).json()["upload"]["state"] == "mapped"
    validate(person, upload)
    body = preview(person, upload).json()
    rows = body["rows"]
    assert rows["read"] == rows["converted"] + sum(rows["ignored"].values()) + rows["held_for_review"]
    return upload, body


def held(body):
    return [(item["reason"], item["label"], item["amount"]) for item in body["held_for_review"]["items"]]


def counts(body):
    return body["rows"]["read"], body["rows"]["converted"], body["rows"]["held_for_review"]


# The files


def test_the_amazon_settlement_with_16_columns(owner_browser):
    """Every settlement number is written as 994810221.0, and the file states no total."""
    upload, body = read(owner_browser, "sample_amazon_ae_settlement_v2.csv")
    assert counts(body) == (15, 15, 0)
    (statement,) = body["converted"]["statements"]
    assert (statement["statement_ref"], statement["read_total"]) == ("994810221", "687.00")
    assert (statement["stated_total"], statement["balance"]) == (None, "not_possible")
    assert body["missing_columns"] == []
    assert confirm(owner_browser, upload, body["preview_fingerprint"]).status_code == 200
    figures = analytics(owner_browser, **DECEMBER)["figures"]
    assert (figures["gross_sales"]["amount"], figures["net_payout"]["amount"]) == ("980.00", "687.00")
    assert figures["net_payout"]["status"] == "complete", "and never matched, because nothing was compared"


def test_the_noon_financial_statement(owner_browser):
    upload, body = read(owner_browser, "sample_noon_financial_statement.csv", "noon")
    assert (body["report_type"], counts(body)) == ("noon_statement_report", (15, 15, 0))
    assert [(s["statement_ref"], s["read_total"]) for s in body["converted"]["statements"]] == [
        ("NOON-AE-202612-W1", "504.02"),
        ("NOON-AE-202612-W2", "149.85"),
    ]
    assert confirm(owner_browser, upload, body["preview_fingerprint"]).status_code == 200
    found = analytics(owner_browser, **DECEMBER)
    amounts = {item["key"]: item["amount"] for item in found["deductions"]}
    assert (amounts["penalties"], amounts["adjustments"], amounts["vat_on_fees"]) == ("25.00", "0.00", "16.03")
    assert found["figures"]["net_payout"]["amount"] == "653.87"


def test_the_stress_test(owner_browser):
    """A label that the app does not know holds no row up. The other two contradict themselves or the account."""
    _, body = read(owner_browser, "sample_parser_quarantine_stress_test.csv")
    assert counts(body) == (4, 2, 2)
    assert held(body) == [
        ("conflicting_columns", "referral-fee / referral-fee-including-vat", "-20.25"),
        ("other_marketplace", "Noon", "185.00"),
    ]
    assert body["converted"]["totals"] == [
        {"line_type": "sale", "lines": 1, "amount": "190.00"},
        {"line_type": "unmapped", "lines": 1, "amount": "-11.50"},
    ]
    assert body["converted"]["unmapped_labels"] == [
        {"label": "Adjustment / Misc / UnknownStoragePromo", "rows": 1, "amount": "-11.50"}
    ]


def test_the_short_settlements_need_a_word_about_the_currency(owner_browser):
    account = add_account(owner_browser)
    upload = inspected(owner_browser, sample("sample_settlements_short.csv"))
    asked = identify(owner_browser, upload, account).json()
    assert (asked["needs"], asked["report_type"]) == ("currency", "settlement_overview")
    assert asked["upload"]["state"] == "inspected"
    assert identify(owner_browser, upload, account, currency="KWD").status_code == 422
    assert map_columns(owner_browser, upload).status_code == 409

    upload, body = read(owner_browser, "sample_settlements_short.csv", currency="AED")
    assert counts(body) == (10, 10, 0)
    sums = {item["line_type"]: item["amount"] for item in body["converted"]["totals"]}
    assert sums == {"sale": "20121.50", "refund": "-74.50", "fee": "-1340.71"}
    assert confirm(owner_browser, upload, body["preview_fingerprint"]).status_code == 200
    october = analytics(owner_browser, **{"from": "2026-10-01", "to": "2026-10-31"})
    assert (october["figures"]["net_payout"]["amount"], october["health"]["statements"]) == ("18706.29", 10)


@pytest.mark.parametrize(
    ("marketplace", "kind", "expected", "ignored"),
    [
        ("amazon_ae", "amazon_ae_settlement_v2", (16, 15, 0), {"total_row": 1}),
        ("noon", "noon_statement_report", (16, 15, 0), {"total_row": 1}),
        ("amazon_ae", "settlement_overview", (18, 16, 0), {"total_row": 2}),
    ],
)
def test_the_workbook_with_several_reports(owner_browser, marketplace, kind, expected, ignored):
    """Banners, total rows, several sheets for one report, and sheets that are no report."""
    _, body = read(owner_browser, "seller_finance_upload_samples.xlsx", marketplace, kind, "AED")
    assert (counts(body), body["rows"]["ignored"]) == (expected, ignored)


def test_each_report_of_a_workbook_is_saved_on_its_own(owner_browser):
    name = "UAE_Exact_Headers_Demo_Suite.xlsx"
    for marketplace, kind, expected in (
        ("amazon_ae", "amazon_ae_settlement_v2", (17, 16, 0)),
        ("amazon_ae", "amazon_ae_all_orders", (5, 4, 0)),
        ("noon", "noon_statement_report", (5, 5, 0)),
        ("noon", "noon_payout_summary", (2, 2, 0)),
    ):
        upload, body = read(owner_browser, name, marketplace, kind)
        assert counts(body) == expected, kind
        assert "IBAN" not in json.dumps(body["converted"]) and "AE07" not in json.dumps(body)
        assert confirm(owner_browser, upload, body["preview_fingerprint"]).status_code == 200, kind
    found = analytics(owner_browser, **DECEMBER)
    by_ref = {(row["report_type"], row["statement_ref"]): row for row in found["statements"]}
    amazon = by_ref["amazon_ae_settlement_v2", "994810221"]
    assert (amazon["net_payout"], amazon["stated_payout"], amazon["difference"]) == ("-57.85", "1236.40", "-1294.25")
    assert amazon["balance"] == "failed", "the gap is in the sample itself, and is shown"
    first, second = (by_ref["noon_statement_report", f"NOON-AE-202612-W{week}"] for week in (1, 2))
    assert (first["payout_list"], first["difference"]) == ("failed", "-13.00")
    assert (second["payout_list"], second["difference"]) == ("passed", "0.00")
    assert found["health"]["state"] == "discrepancy"


def test_the_word_about_the_currency_is_for_every_row_that_states_none(owner_browser):
    row = noon("Order", "100.00", "-10.00", "-0.50", "89.50")
    without = report([name for name in NOON_STATEMENT if name != "Currency"], [row], ",")
    empty = report(NOON_STATEMENT, [row | {"Currency": "", "Order Nr": "NAE2"}], ",")
    upload = inspected(owner_browser, *(file.replace(b" (AED)", b"") for file in (without, empty)))
    account = add_account(owner_browser, "noon")
    assert identify(owner_browser, upload, account).json()["needs"] == "currency"
    assert identify(owner_browser, upload, account, currency="AED").json()["upload"]["state"] == "identified"
    map_columns(owner_browser, upload)
    body = validate(owner_browser, upload).json()
    assert counts(body) == (2, 2, 0)


# What a good file can do


def test_a_preview_without_a_converted_row_saves_nothing_and_locks_nothing(owner_browser, owner):
    content = report(SETTLEMENT, [row | {"amount": "n/a"} for row in WITH_CURRENCY])
    upload, body = previewed(owner_browser, content)
    assert body["rows"]["converted"] == 0
    refusal = confirm(owner_browser, upload, body["preview_fingerprint"])
    assert (refusal.status_code, "nothing to save" in refusal.json()["detail"]) == (409, True)
    assert owner_browser.get(f"/v1/uploads/{upload}").json()["state"] == "previewed"
    assert owner_browser.post(f"/v1/uploads/{upload}/cancel").json()["state"] == "cancelled"
    assert previewed(owner_browser, content)[1]["rows"] == body["rows"]


def test_a_cancelled_upload_can_be_sent_again_and_a_saved_one_asks_first(owner_browser, raw_folder):
    content = report(SETTLEMENT, [FACTS, *LINES])
    upload, _ = previewed(owner_browser, content)
    owner_browser.post(f"/v1/uploads/{upload}/cancel")
    saved(owner_browser, content)
    again = inspected(owner_browser, content)
    account = owner_browser.get("/v1/marketplace-accounts").json()[0]["id"]
    body = identify(owner_browser, again, account).json()
    assert (body["needs"], body["files"][0]["problem"]["code"]) == ("replace", "already_processed")
    assert "settlement report (V2) in this file was already saved" in body["files"][0]["problem"]["detail"]
    other = inspected(owner_browser, content + b"\n")
    assert identify(owner_browser, other, account).json()["upload"]["state"] == "identified"


def test_an_old_import_that_saved_no_row_can_be_repeated_and_counts_once(owner_browser, owner):
    """Such an import was possible until 2026-12-24."""
    odd = [WITH_CURRENCY[0] | {"currency": "USD", "settlement-id": "a+b"}, WITH_CURRENCY[1]]
    content = report(SETTLEMENT, odd)
    first, _ = saved(owner_browser, content, currency="AED")
    owner.execute("alter table app.statement_lines disable trigger user")
    owner.execute("alter table app.statements disable trigger user")
    try:
        owner.execute("delete from app.statement_lines where upload_file_id in "
                      "(select id from app.upload_files where upload_batch_id = %s)", [first])  # fmt: skip
        owner.execute("delete from app.statements where upload_batch_id = %s", [first])
    finally:
        owner.execute("alter table app.statement_lines enable trigger user")
        owner.execute("alter table app.statements enable trigger user")
    wide = {"from": "2026-01-01", "to": "2100-12-31"}
    assert analytics(owner_browser, **wide)["figures"]["held"]["rows"] == 1
    saved(owner_browser, content, currency="AED")
    assert analytics(owner_browser, **wide)["figures"]["held"]["rows"] == 1


def test_one_odd_row_does_not_change_the_facts_of_its_statement(owner_browser):
    rows = [row | {"settlement-start-date": "2026-01-01", "settlement-end-date": "2026-01-14"} for row in WITH_CURRENCY]
    rows[3]["settlement-end-date"] = "2026-01-28"
    body = validated(owner_browser, report(SETTLEMENT, rows))
    assert counts(body) == (4, 4, 0), "the money of that row is clear"
    (statement,) = body["converted"]["statements"]
    assert (statement["period_end"], statement["unclear"]) == ("2026-01-14", [])
    body = validated(owner_browser, report(SETTLEMENT, rows[2:]))
    assert body["converted"]["statements"] == [] or body["converted"]["statements"][0]["unclear"], "1 to 1 is unclear"


def test_repeated_headers_and_totals_are_left_out(owner_browser):
    names = {name: name.upper() for name in SETTLEMENT}
    total = {"settlement-id": "Grand Total", "amount": "82.50"}
    body = validated(owner_browser, report(SETTLEMENT, [FACTS, *LINES[:2], names, *LINES[2:], total]))
    assert body["rows"]["ignored"] == {"statement_header": 1, "repeated_header": 1, "total_row": 1}
    assert body["converted"]["statements"][0]["balance"] == "passed"


def test_the_same_row_in_two_files_counts_once(owner_browser):
    """Inside one file Amazon prints equal rows for equal units, so there both count."""
    twice = report(SETTLEMENT, [*WITH_CURRENCY, WITH_CURRENCY[0]])
    assert counts(validated(owner_browser, twice)) == (5, 5, 0)
    more = report(SETTLEMENT, [WITH_CURRENCY[0], line("Order", "ItemPrice", "Principal", "7.00", currency="AED")])
    body = validated(owner_browser, [report(SETTLEMENT, WITH_CURRENCY), more])
    assert (counts(body), held(body)[0][0]) == ((6, 5, 1), "duplicate_row")


def test_a_held_row_names_the_column_and_the_reason(owner_browser):
    amounts = ["#REF!", "", "1,2,3", "5.00"]
    rows = [row | {"amount": amount} for row, amount in zip(WITH_CURRENCY, amounts, strict=True)]
    body = validated(owner_browser, report(SETTLEMENT, rows))
    assert [label for _, label, _ in held(body)] == [
        "amount: formula error #REF!",
        "amount: empty",
        "amount: not clear",
    ]
    assert why_no_amount("Fatima 050 123") == "not clear", "and never quotes the cell"


@pytest.mark.parametrize("name", ["Partner SKU", "Partner SKUs", "Partner SKUs/SKUs", " partner  sku ", "PARTNER_SKU"])
def test_the_names_of_the_partner_sku(owner_browser, name):
    headers = [name if h == "Partner SKU" else h for h in NOON_STATEMENT]
    rows = [noon("Order", "100.00", "-10.00", "-0.50", "89.50") | {name: "CUP"}]
    upload = inspected(owner_browser, report(headers, rows, ","))
    found = identify(owner_browser, upload, add_account(owner_browser, "noon")).json()
    fields = {column["header"]: column["field"] for column in found["files"][0]["sheets"][0]["columns"]}
    assert "marketplace_sku" in fields.values()


def test_a_noon_row_takes_the_fee_that_gives_its_total(owner_browser):
    headers = [*NOON_NOTED, "Referral Fee"]
    base = {"Reference Nr": "R", "Transaction Date": "2026-01-10", "Transaction Type": "Order", "Currency": "AED"}
    both = {"Referral Fee including VAT": "-10.50", "Referral Fee": "-10", "Net Proceeds": "100"}
    rows = [base | both | {"Total": "89.50"}, base | both | {"Reference Nr": "Q", "Total": "90"}]
    body = validated(owner_browser, report(headers, rows, ","), "noon")
    assert counts(body) == (2, 2, 0)
    assert {t["line_type"]: t["amount"] for t in body["converted"]["totals"]} == {"sale": "200.00", "fee": "-20.50"}


# Formulas without a saved result


@pytest.mark.parametrize(
    ("formula", "result"),
    [
        ("SUM(A1:C1)", "6.15"),
        ("A1+B1*2-C1", "2.05"),
        ("ROUND(C1/3,2)", "1.02"),
        ("-(A1+B1)", "-3.1"),
        ("A2+1", None),
        ("SUM(A1:C9)", None),
        ("A1/0", None),
        ("HYPERLINK(1)", None),
        ("WEBSERVICE(A1)", None),
        ("Other!A1", None),
        ("SUM(" * 60 + "A1" + ")" * 60, None),
    ],
)
def test_formulas(formula, result):
    cells = {1: "1.1", 2: "2", 3: "3.05"}
    assert Formulas(1, cells, {1, 2, 3}, {9: formula}).solve(9) == (result or UNSOLVED)


# One list of codes


def test_the_frontend_has_the_codes_of_the_api():
    """Run `python -m app.codes ../frontend/lib/codes.ts` in backend/ if this fails."""
    written = Path(__file__).parents[2] / "frontend" / "lib" / "codes.ts"
    assert written.read_text(encoding="utf-8") == codes.typescript()
    others = r"export const (LEAD_\w+ = \[.*?\]|CURRENCIES = .*?;)"
    no_choices = re.sub(others, "", codes.typescript(), flags=re.S)  # words for people
    assert all(re.fullmatch(r"[a-z0-9_]{1,60}", code) for code in re.findall(r'"([^"]+)"', no_choices))


# The figures


def test_every_step_from_sales_to_payout(owner_browser):
    """100 + 10 shipping + 5.50 VAT - 20 rebate - 15 fee - 5.50 VAT kept + 30 lost stock - 7.50 reserve = 97.50."""
    lost = line("other-transaction", "FBA Inventory Reimbursement", "WAREHOUSE_LOST", "30.00")
    rows = [
        *LINES[:1],
        line("Order", "ItemPrice", "Shipping", "10.00"),
        line("Order", "ItemPrice", "Tax", "5.50"),
        line("Order", "Promotion", "Principal", "-20.00"),
        LINES[2],
        line("Order", "ItemWithheldTax", "MarketplaceFacilitatorVAT-Principal", "-5.50"),
        lost,
        LINES[3],
    ]
    saved(owner_browser, report(SETTLEMENT, [FACTS | {"total-amount": "97.50"}, *rows]))
    body = analytics(owner_browser)
    amounts = {item["key"]: item["amount"] for item in body["deductions"] if item["amount"] != "0.00"}
    assert amounts == {
        "commission": "15.00", "rebates": "20.00", "vat_withheld": "5.50", "shipping_credits": "-10.00",
        "reimbursements": "-30.00", "reserve_held": "7.50",
    }  # fmt: skip
    assert (body["figures"]["gross_sales"]["amount"], body["vat_on_sales_in_payout"]) == ("100.00", "5.50")
    assert body["figures"]["net_payout"] == {
        "amount": "97.50", "previous": None, "change_percent": None, "status": "matched",
    }  # fmt: skip
    vat = body["figures"]["vat"]
    assert (vat["on_sales"], vat["withheld"]) == ("5.50", "5.50")
    assert body["figures"]["bank"] == {
        "confirmed_statements": 0, "statements": 1, "amount": None, "difference": None,
    }  # fmt: skip


def test_the_bounds_of_an_unknown_vat(owner_browser):
    """190 of sales and 52.50 of fees without a word about VAT: 190 / 1.05 leaves 9.05, and the fees 28.50 and 24."""
    rows = [
        line("Order", "ItemPrice", "Principal", "190.00"),
        line("Order", "ItemFees", "Commission", "-28.50"),
        line("Order", "ItemFees", "FBAPerUnitFulfillmentFee", "-24.00"),
        line("Refund", "ItemPrice", "Principal", "-21.00"),
    ]
    saved(owner_browser, report(SETTLEMENT, [FACTS | {"total-amount": "116.50"}, *rows]))
    vat = analytics(owner_browser)["figures"]["vat"]
    assert (vat["on_sales"], vat["on_sales_lowest"], vat["on_sales_highest"]) == ("0.00", "-1.00", "9.05")
    assert (vat["on_fees"], vat["on_fees_lowest"], vat["on_fees_highest"]) == ("0.00", "0.00", "2.50")
    assert vat["status"] == "incomplete"


def test_an_overview_of_the_same_days_is_not_added_to_the_report(owner_browser):
    saved(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    headers = ["Settlement ID", "Settlement Date", "Gross Sales", "Fees", "Net Payout", "Currency"]
    row = dict(zip(headers, ["S-1", "2026-01-14", "100", "17.50", "82.50", "AED"], strict=True))
    saved(owner_browser, report(headers, [row], ","))
    body = analytics(owner_browser)
    assert (body["figures"]["net_payout"]["amount"], body["statements_total"]) == ("82.50", 2)
    counted = {item["report_type"]: item["not_counted"] for item in body["statements"]}
    assert counted == {"amazon_ae_settlement_v2": None, "settlement_overview": "same_money"}
