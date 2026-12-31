"""A month of one Noon seller in ten files that are uploaded together: four statements, the statement of account, fee
invoices, stock, the bank, product costs and orders. The files are invented, and their expected results came with them.
The layouts of the account, invoice, stock and order files are assumed, so passing says nothing about a real export.
"""

from decimal import Decimal
from pathlib import Path

import pytest
from test_flexible_uploads import account_of, reasons, save, totals
from test_held_rows import done
from test_identification import identify, inspected, map_columns
from test_importing import preview
from test_layout_drift import workbook
from test_validation import validate

FILES = sorted((Path(__file__).parents[1] / "fixtures" / "noon_month").glob("*.xlsx"))


def go_on(person, upload) -> dict:
    done(map_columns(person, upload))
    done(validate(person, upload))
    return done(preview(person, upload))


def read_all(person, files=None, account=None, **answers) -> dict[str, tuple[str, dict]]:
    """As the upload page does it: the first upload holds all files, and each other report gets one of its own."""
    files = files or [path.read_bytes() for path in FILES]
    account = account or account_of(person)
    upload = inspected(person, *files, file_type="xlsx")
    found = done(identify(person, upload, account, **answers))
    assert found["needs"] is None, found["needs"]
    reports = [file["reports"] for file in found["files"]]
    assert all(reports), reports
    previews = {found["report_type"]: (upload, go_on(person, upload))}
    for kind in dict.fromkeys(kind for some in reports for kind in some if kind not in previews):
        mine = [file for file, some in zip(files, reports, strict=True) if kind in some]
        upload = inspected(person, *mine, file_type="xlsx")
        said = answers | ({"currency": "AED"} if kind == "noon_fee_documents" else {})  # these files name none
        found = done(identify(person, upload, account, report_type=kind, **said))
        assert (found["needs"], [file["problem"] for file in found["files"]]) == (None, [None] * len(mine))
        previews[kind] = upload, go_on(person, upload)
    return previews


def save_all(person, previews, **more) -> None:
    for upload, shown in previews.values():
        done(save(person, upload, shown, **more))


NOVEMBER = {"from": "2026-11-01", "to": "2026-11-30"}


def month(person, **more) -> dict:
    return done(person.get("/v1/reconciliation", params=NOVEMBER | more))


def analytics(person, **more) -> dict:
    return done(person.get("/v1/analytics", params=NOVEMBER | more))


def test_the_expected_results_of_the_month(owner_browser):
    previews = read_all(owner_browser)
    assert all(shown["rows"]["held_for_review"] == 0 for _, shown in previews.values())
    detail = previews["noon_statement_detail"][1]
    assert detail["rows"] == {"read": 1416, "converted": 1416, "ignored": {}, "held_for_review": 0}
    assert detail["converted"]["unmapped_labels"] == []
    save_all(owner_browser, previews)

    found = month(owner_browser)
    assert (found["state"], found["problems"]) == ("matches", 0)
    weeks = [(one["read"], one["difference"], one["invoice_difference"]) for one in found["statements"]]
    assert weeks == [(net, "0.00", "0.00") for net in ("6826.19", "8767.85", "11424.45", "9551.18")]
    assert [(one["state"], one["amount"], one["day"], one["received_on"]) for one in found["payouts"]] == [
        ("arrived", "9846.37", "2026-11-05", "2026-11-06"),
        ("arrived", "6826.19", "2026-11-12", "2026-11-16"),
        ("arrived", "8767.85", "2026-11-19", "2026-11-20"),
        ("arrived", "11424.45", "2026-11-26", "2026-11-30"),
        ("not_due", "9551.18", "2026-12-03", None),
    ]
    assert found["payouts"][0]["statement_ref"] == "STMT-20261028-AE"
    assert (found["arrived"], found["arrived_amount"]) == (4, "36864.86")
    assert (found["not_due"], found["not_due_amount"], found["bank_until"]) == (1, "9551.18", "2026-11-30")
    (balance,) = found["balances"]
    assert (balance["opening"], balance["closing"], balance["calculated"]) == ("9846.37", "9551.18", "9551.18")
    assert found["orders"] == {
        "delivered": 998, "on_statements": 998, "not_yet": 0, "missing": 0, "items": [], "outcome": "matches",
    }  # fmt: skip
    assert found["stock"] == {
        "payments": 9, "amount": "456.84", "on_statements": 9, "amount_on_statements": "456.84", "difference": "0.00",
        "units_lost": 3, "units_found": 1, "outcome": "matches",
    }  # fmt: skip

    figures = analytics(owner_browser)
    assert (figures["figures"]["gross_sales"]["amount"], figures["figures"]["net_payout"]["amount"]) == (
        "59246.00",
        "36569.67",
    )
    assert figures["health"]["state"] == "matched"
    taken = {one["key"]: one["amount"] for one in figures["deductions"]}
    assert taken["refunds"] == "3859.50"
    fees = ("commission", "fulfilment", "storage", "advertising", "other_fees")
    assert str(sum(Decimal(taken[name]) for name in fees if name in taken)) == "20595.38"
    assert taken["reimbursements"] == "-456.84"
    assert "unmapped" not in taken or taken["unmapped"] == "0.00"


def test_products_get_their_costs(owner_browser):
    save_all(owner_browser, read_all(owner_browser))
    found = done(owner_browser.get("/v1/products", params=NOVEMBER))["totals"]
    assert (found["products_sold"], found["products_without_cost"], found["product_costs"]) == (24, 0, "20342.00")


def test_the_same_files_again_change_nothing(owner_browser):
    save_all(owner_browser, read_all(owner_browser))
    first = month(owner_browser), analytics(owner_browser)["figures"]
    save_all(owner_browser, read_all(owner_browser, replace=True))
    assert (month(owner_browser), analytics(owner_browser)["figures"]["net_payout"]) == (
        first[0],
        first[1]["net_payout"],
    )


HEADERS = [
    "id_partner", "statement_date", "statement_nr", "order_nr", "item_nr", "awb_nr", "reference number", "SKU",
    "partner_sku", "fee_name", "item_status", "currency_code", "net_proceeds", "referral_fee", "other_amounts",
    "total_payment",
]  # fmt: skip


def week(statement="STMT-1", day="2026-11-04", seller="999001", rows=()) -> bytes:
    """`rows`: reference, order, item status, fee name, net proceeds, referral fee, other amounts, total."""
    lines = [
        [seller, day, statement, order, f"{order}-1" if order else "", "", number, "N1A", "SKU-1", fee, status, "AED"]
        + amounts
        for number, order, status, fee, *amounts in rows
    ]
    return workbook({"Statement Detail Report": [HEADERS, *lines]})


SALE = ("SL1", "NA1", "Delivered", "", "100", "-15", "0", "85")
OTHER = ("SL2", "NA2", "Delivered", "", "50", "-5", "0", "45")


def one(person, content, **answers) -> tuple[str, dict]:
    return read_all(person, [content], **answers)["noon_statement_detail"]


def test_a_partial_refund_is_a_refund_and_a_returned_fee(owner_browser):
    """It is known by its amounts, because the item stays "Delivered"."""
    back = ("SL3", "NA1", "Delivered", "Any name", "-20", "3", "0", "-17")
    _, shown = one(owner_browser, week(rows=[SALE, back]))
    assert totals(shown) == {"sale": "100.00", "fee": "-12.00", "refund": "-20.00"}


@pytest.mark.parametrize("name", ["Lost/Found inventory fee", "Damaged inventory fee", "Lost RTV fee"])
def test_stock_payments_are_reimbursements(owner_browser, name):
    upload, shown = one(owner_browser, week(rows=[SALE, ("SR1", "", "", name, "0", "0", "30", "30")]))
    assert totals(shown)["adjustment"] == "30.00"
    done(save(owner_browser, upload, shown))
    taken = {one["key"]: one["amount"] for one in analytics(owner_browser)["deductions"]}
    assert taken["reimbursements"] == "-30.00"


def test_a_reference_number_that_is_saved_already_waits_for_a_member(owner_browser):
    """Only that row waits. The rest of the file is read, and nothing is dropped without a word."""
    done(save(owner_browser, *one(owner_browser, week(rows=[SALE]))))
    upload, shown = one(owner_browser, week("STMT-2", "2026-11-11", rows=[SALE, OTHER]))
    assert reasons(shown) == [(2, "duplicate_reference", "85.00")]
    assert totals(shown) == {"sale": "50.00", "fee": "-5.00"}
    done(save(owner_browser, upload, shown))
    assert analytics(owner_browser)["figures"]["net_payout"]["amount"] == "130.00"


def test_a_reference_number_twice_in_one_file_waits_for_a_member(owner_browser):
    _, shown = one(owner_browser, week(rows=[SALE, OTHER, SALE]))
    assert [(row, amount) for row, _, amount in reasons(shown)] == [(4, "85.00")]


def test_one_reference_number_for_two_items_is_no_repeat(owner_browser):
    other = ("SL1", "NA2", *SALE[2:])
    _, shown = one(owner_browser, week(rows=[SALE, other]))
    assert reasons(shown) == []


def test_replacing_a_statement_is_no_repeat(owner_browser):
    done(save(owner_browser, *one(owner_browser, week(rows=[SALE]))))
    _, shown = one(owner_browser, week(rows=[SALE, OTHER]))
    assert (reasons(shown), totals(shown)["sale"]) == ([], "150.00")


def test_a_file_of_another_seller_is_asked_about(owner_browser):
    done(save(owner_browser, *one(owner_browser, week(rows=[SALE]))))
    upload, shown = one(owner_browser, week("STMT-2", "2026-11-11", "777", rows=[OTHER]))
    assert shown["seller"] == {"found": ["777"], "known": ["999001"], "is_other": True}
    assert save(owner_browser, upload, shown).status_code == 409
    done(save(owner_browser, upload, shown, other_seller=True))
    again = week("STMT-3", "2026-11-18", "777", rows=[("SL9", "NA9", "Delivered", "", "10", "-1", "0", "9")])
    assert one(owner_browser, again)[1]["seller"]["is_other"] is False


COSTS = [["Seller SKU", "Noon SKU", "Barcode", "Landed Unit Cost (AED)"], ["SKU-1", "N1A", "629001", "12.50"]]


def costs_of(person) -> list:
    found = done(person.get("/v1/products", params=NOVEMBER))["products"]
    return [(cost["unit_cost"], cost["effective_from"]) for product in found for cost in product["costs"]]


def test_a_cost_list_applies_to_every_sale_and_a_new_cost_only_from_today(owner_browser):
    done(save(owner_browser, *one(owner_browser, week(rows=[SALE]))))
    for _ in range(2):  # the same list again saves nothing new
        done(save(owner_browser, *read_all(owner_browser, [workbook({"Costs": COSTS})], replace=True)["product_costs"]))
        assert costs_of(owner_browser) == [("12.50", "2000-01-01")]
    newer = [COSTS[0], [*COSTS[1][:3], "14"]]
    done(save(owner_browser, *read_all(owner_browser, [workbook({"Costs": newer})])["product_costs"]))
    (now, _), old = costs_of(owner_browser)
    assert (now, old) == ("14.00", ("12.50", "2000-01-01"))


def test_a_payout_that_did_not_arrive_or_differs(owner_browser):
    account = [
        ["Reference Number", "Date", "Transaction Type", "Net Proceeds", "Fees", "Total"],
        ["STMT-1", "2026-11-04", "Statement", "100", "-15", "85"],
        ["STMT-2", "2026-11-11", "Statement", "50", "-5", "44"],
        ["BANK1", "2026-11-05", "Payout", "0", "0", "-85"],
        ["BANK2", "2026-11-12", "Payout", "0", "0", "-45"],
    ]
    bank = [
        ["Transaction Date", "Bank Transaction ID", "Debit (AED)", "Credit (AED)"],
        ["2026-11-01", "OTHER", "5", ""],
        ["2026-11-06", "BANK1", "", "80"],
        ["2026-11-30", "SOMEONE", "", "999"],
    ]
    files = [week(rows=[SALE]), week("STMT-2", "2026-11-11", rows=[OTHER])]
    files += [workbook({"Statement of Account": account}), workbook({"Bank": bank})]
    save_all(owner_browser, read_all(owner_browser, files, currency="AED"))
    found = month(owner_browser)
    assert [(one["statement_ref"], one["difference"], one["payout"]) for one in found["statements"]] == [
        ("STMT-1", "0.00", "matches"),
        ("STMT-2", "1.00", "differs"),
    ]
    assert [(one["bank_ref"], one["state"]) for one in found["payouts"]] == [
        ("BANK1", "amount_differs"),
        ("BANK2", "missing"),
    ]
    assert (found["state"], found["problems"]) == ("differs", 3)
    # The bank statement confirms nothing for a member
    payouts = done(owner_browser.get("/v1/payouts", params=NOVEMBER))
    assert {one["state"] for one in payouts["payouts"]} == {"waiting"}
    assert {one["expected_from"] for one in payouts["payouts"]} == {"account_statement"}


def test_delivered_items_that_no_statement_has(owner_browser):
    rows = [
        ["order_nr", "item_nr", "partner_sku", "order_placed_at", "item_status", "delivered_at"],
        ["NA1", "NA1-1", "SKU-1", "2026-11-01", "Delivered", "2026-11-02"],
        ["NA7", "NA7-1", "SKU-1", "2026-11-01", "Delivered", "2026-11-03"],
        ["NA8", "NA8-1", "SKU-1", "2026-11-05", "Delivered", "2026-11-09"],
    ]
    save_all(owner_browser, read_all(owner_browser, [week(rows=[SALE]), workbook({"Orders": rows})]))
    found = month(owner_browser)["orders"]
    assert [found[name] for name in ("delivered", "on_statements", "not_yet", "missing")] == [3, 1, 1, 1]
    assert [one["order_ref"] for one in found["items"]] == ["NA7"]
    # The orders name no currency, and nothing was saved in USD that they could be compared with
    found = month(owner_browser, currency="USD")["orders"]
    assert [found[name] for name in ("outcome", "on_statements", "not_yet", "missing")] == ["cannot_check", 0, 0, 0]


def test_a_check_without_its_report_says_so(owner_browser):
    assert month(owner_browser)["state"] == "empty"
    save_all(owner_browser, read_all(owner_browser, [week(rows=[SALE])]))
    found = month(owner_browser)
    assert (found["state"], found["problems"], found["orders"], found["stock"]) == ("incomplete", 0, None, None)
    assert [(one["payout"], one["invoices"]) for one in found["statements"]] == [("cannot_check", "cannot_check")]
