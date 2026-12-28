"""Reports next to the statements (orders of Noon, returns, refunds, reserves and tax invoices), and how much a file may
differ from what the app expects. All content is invented."""

import json

import pytest
from app import reports
from test_analytics import analytics
from test_identification import (
    NOON_STATEMENT,
    ORDERS,
    SECRET,
    SETTLEMENT,
    add_account,
    identify,
    inspected,
    map_columns,
)
from test_importing import confirm, preview, previewed, saved
from test_inspection import pack, parts
from test_uploads import excel_with, inspect, refused, send, start, stored
from test_validation import FACTS, LINES, line, noon, report, validate, validated

RETURNS = """return-date order-id sku asin fnsku product-name quantity fulfillment-center-id detailed-disposition reason
  status license-plate-number customer-comments""".split()
REIMBURSEMENTS = """approval-date reimbursement-id case-id amazon-order-id reason sku fnsku asin product-name condition
  currency-unit amount-per-unit amount-total quantity-reimbursed-cash quantity-reimbursed-inventory
  quantity-reimbursed-total original-reimbursement-id original-reimbursement-type""".split()
REFUNDS = [
    "Refund ID",
    "Order ID",
    "SKU",
    "Refund Date",
    "Refund Status",
    "Type",
    "Reason",
    "Refund Amount",
    "Currency",
]
SCHEDULE = ["Settlement ID", "Scheduled Date", "Type", "Status", "Amount", "Currency"]
INVOICE = """Document Type|Invoice Number|Invoice Date|Supply Period Start|Supply Period End|Supplier Name|Supplier TRN
Customer Legal Name|Customer TRN|Line Item #|Service / Fee Description|Quantity|Unit Price (Excl. VAT)
Net Amount (AED)|VAT Rate (%)|VAT Amount (AED)|Gross Amount (Incl. VAT)|Currency""".replace("\n", "|").split("|")
NOON_ORDERS = ["Order Nr", "Item Nr", "Partner SKU", "Order Date", "Status", "Offer Price", "Currency", "Customer Name"]


def refund(ref="R-1", status="Pending", amount="100.00", **more):
    values = {"Refund ID": ref, "Order ID": "404-1", "SKU": "M-1", "Refund Date": "2026-01-20", "Refund Status": status}
    return values | {"Type": "Refund", "Reason": "Too small", "Refund Amount": amount, "Currency": "AED"} | more


def invoice(vat="1.50", net="30.00", gross="31.50", **more):
    values = {"Document Type": "Tax Invoice", "Invoice Number": "INV/2026-1", "Invoice Date": "2026-02-02"}
    values |= {"Supply Period Start": "2026-01-01", "Supply Period End": "2026-01-31", "Supplier Name": "Amazon"}
    values |= {"Customer Legal Name": SECRET, "Customer TRN": "100", "Service / Fee Description": "Referral fees"}
    return values | {"Net Amount (AED)": net, "VAT Amount (AED)": vat, "Gross Amount (Incl. VAT)": gross} | {
        "Currency": "AED"
    } | more  # fmt: skip


def sides(body):
    found = body["converted"]["side_records"]
    return [(row["kind"], row["state"], row["rows"], row["amount"]) for row in found]


def records(owner, upload, columns="kind, state, amount"):
    return owner.execute(
        f"""select {columns} from app.side_records r join app.upload_files f on f.id = r.upload_file_id
            where f.upload_batch_id = %s and r.superseded_at is null order by r.row_number""",
        [upload],
    ).fetchall()


def order_rows(owner, upload, columns):
    return owner.execute(
        f"""select {columns} from app.order_lines o join app.upload_files f on f.id = o.upload_file_id
            where f.upload_batch_id = %s order by order_ref""",
        [upload],
    ).fetchall()


# The lists


def test_returned_items_have_no_amount_and_ask_no_currency(owner_browser, owner):
    row = {"return-date": "2026-01-20T10:00:00+00:00", "order-id": "404-1", "sku": "M-1", "asin": "B0INVENTED"}
    row |= {"quantity": "1", "reason": "UNWANTED_ITEM", "status": "Unit returned to inventory"}
    row |= {"license-plate-number": "LPN1", "customer-comments": "Call Fatima on 0501234567"}
    upload, body = saved(owner_browser, report(RETURNS, [row]))
    assert (body["report_type"], sides(body)) == ("amazon_fba_returns", [("return", "done", 1, "0.00")])
    assert body["converted"]["side_records"][0]["rows_without_amount"] == 1
    kept = records(owner, upload, "order_ref, other_sku, label, status_text, amount, currency")
    assert kept == [("404-1", "B0INVENTED", "UNWANTED_ITEM", "Unit returned to inventory", None, None)]
    whole = owner.execute("select r::text from app.side_records r where order_ref = '404-1'").fetchall()
    kept_and_shown = str(whole) + json.dumps(body)  # a short piece such as "050" is in some ids by chance
    assert "Fatima" not in kept_and_shown and "0501234567" not in kept_and_shown


def test_reimbursements_are_a_list_and_change_no_payout(owner_browser, owner):
    saved(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    before = analytics(owner_browser)
    row = {"approval-date": "2026-01-22", "reimbursement-id": "9001", "amazon-order-id": "404-1", "sku": "M-1"}
    row |= {"reason": "Lost_Warehouse", "currency-unit": "AED", "amount-per-unit": "20", "amount-total": "40.00"}
    upload, body = saved(owner_browser, report(REIMBURSEMENTS, [row]))
    assert sides(body) == [("reimbursement", "done", 1, "40.00")]
    after = analytics(owner_browser)
    assert after["figures"]["net_payout"] == before["figures"]["net_payout"]
    assert after["deductions"] == before["deductions"]
    (added,) = [row for row in after["statements"] if row["upload_id"] == upload]
    assert (added["is_counted"], added["not_counted"]) == (False, "side_list")


def test_a_refund_log_with_every_kind_of_status(owner_browser, owner):
    rows = [
        refund("R-1", "Pending"),
        refund("R-2", "REFUNDED", "-50.00"),
        refund("R-3", "Denied", "10"),
        refund("R-4", "Escalated to team 4", "7"),
        refund("R-5", "Approved", ""),
        refund("R-6", "Completed", "-12.50", Type="Penalty adjustment"),
        refund("R-7", "Paid", "30", Type="Gift"),
        refund("R-8", "Paid", "a lot"),
        refund("R-9", "Paid", "9", **{"Order ID": ""}),
    ]
    upload, body = saved(owner_browser, report(REFUNDS, rows, ","))
    assert records(owner, upload, "kind, state, status_text, amount::text") == [
        ("refund", "pending", "Pending", "-100.0000"),
        ("refund", "done", "REFUNDED", "-50.0000"),
        ("refund", "rejected", "Denied", "-10.0000"),
        ("refund", "unknown", "Escalated to team 4", "-7.0000"),  # an unknown status holds nothing up
        ("refund", "pending", "Approved", None),
        ("adjustment", "done", "Completed", "-12.5000"),
        ("other", "done", "Paid", "30.0000"),  # a kind that the app does not know is listed as such
        ("refund", "done", "Paid", "-9.0000"),
    ]
    held = [(row["row_number"], row["reason"]) for row in body["held_for_review"]["items"]]
    assert held == [(9, "unreadable_amount")]


def test_a_newer_list_replaces_the_same_records(owner_browser, owner):
    first, _ = saved(owner_browser, report(REFUNDS, [refund("R-1"), refund("R-2")], ","))
    upload, shown = previewed(owner_browser, report(REFUNDS, [refund("R-1", "Refunded")], ","))
    assert shown["replaces"] == {"statements": [], "order_lines": 0, "side_records": 1}
    assert confirm(owner_browser, upload, shown["preview_fingerprint"]).status_code == 200
    assert records(owner, first, "record_ref, state") == [("R-2", "pending")]
    assert records(owner, upload, "record_ref, state") == [("R-1", "done")]


def test_the_same_list_is_not_saved_twice_without_a_question(owner_browser):
    content = report(REFUNDS, [refund()], ",")
    saved(owner_browser, content)
    upload = inspected(owner_browser, content)
    account = owner_browser.get("/v1/marketplace-accounts").json()[0]["id"]
    body = identify(owner_browser, upload, account).json()
    assert (body["needs"], body["upload"]["state"]) == ("replace", "inspected")


def test_a_schedule_of_payouts_and_reserves(owner_browser, owner):
    def row(kind, status, amount, **more):
        values = {"Settlement ID": "S-9", "Scheduled Date": "2026-02-01", "Type": kind, "Status": status}
        return values | {"Amount": amount, "Currency": "AED"} | more

    rows = [row("Payout", "Scheduled", "500"), row("Reserve", "Held", "75.25"), row("Reserve release", "Released", "5")]
    upload, body = saved(owner_browser, report(SCHEDULE, rows, ","))
    assert sides(body) == [
        ("payout", "pending", 1, "500.00"),
        ("reserve", "done", 1, "5.00"),
        ("reserve", "pending", 1, "75.25"),
    ]
    assert body["converted"]["payouts"] == [], "a plan is no payout"


def test_a_schedule_that_does_not_say_what_it_lists(owner_browser):
    unclear = [name for name in SCHEDULE if name != "Type"]
    row = {"Settlement ID": "S-9", "Scheduled Date": "2026-02-01", "Status": "Held", "Amount": "5", "Currency": "AED"}
    body = validated(owner_browser, report(unclear, [row], ","))
    assert (body["held_for_review"]["rows"], sides(body)) == (0, [("other", "pending", 1, "5.00")])
    named = [name.replace("Amount", "Reserve Amount") for name in unclear]
    body = validated(owner_browser, report(named, [row | {"Reserve Amount": "5"}], ","))
    assert sides(body) == [("reserve", "pending", 1, "5.00")]


def test_a_tax_invoice_keeps_no_names_and_must_add_up(owner_browser, owner):
    rows = [
        invoice(),
        invoice("0.50", "10.00", "10.50", **{"Document Type": "Tax Credit Note", "Invoice Number": "CN-1"}),
        invoice("1.00", "30.00", "31.50"),
        invoice(""),
    ]
    upload, body = saved(owner_browser, report(INVOICE, rows, ","))
    assert body["report_type"] == "uae_fee_tax_invoice"
    assert records(owner, upload, "record_ref, amount::text, vat_amount::text, period_end::text") == [
        ("INV-2026-1", "31.5000", "1.5000", "2026-01-31"),
        ("CN-1", "-10.5000", "-0.5000", "2026-01-31"),
    ]
    held = [row["reason"] for row in body["held_for_review"]["items"]]
    assert held == ["amounts_do_not_add_up", "unreadable_amount"]
    assert SECRET not in str(owner.execute("select r::text from app.side_records r").fetchall())


@pytest.mark.parametrize(("vat", "state", "difference"), [("5.00", "matches", "0.00"), ("4.99", "differs", "-0.01")])
def test_the_tax_invoice_is_compared_with_the_vat_on_the_statements(owner_browser, vat, state, difference):
    rows = [noon("Order", "300.00", "-100.00", "-5.00", "195.00")]
    saved(owner_browser, report(NOON_STATEMENT, rows, ","), "noon")
    before = analytics(owner_browser)["figures"]["vat"]
    assert before["invoiced"] == {"state": "no_invoice", "invoices": 0, "vat": None, "difference": None}
    net = "100.00"
    saved(owner_browser, report(INVOICE, [invoice(vat, net, str(100 + float(vat)))], ","), "noon")
    after = analytics(owner_browser)["figures"]["vat"]
    assert after.pop("invoiced") == {"state": state, "invoices": 1, "vat": vat, "difference": difference}
    before.pop("invoiced")
    assert after == before, "an invoice changes no other figure"


def test_an_invoice_against_fees_whose_vat_is_unknown(owner_browser):
    """The settlement does not say whether VAT is in its fee of 15.00, so it could be between 0 and 0.71."""
    saved(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    for number, vat, state in (("A-1", "0.71", "within_range"), ("A-2", "0.01", "differs")):
        gross = f"{10 + float(vat):.2f}"
        saved(owner_browser, report(INVOICE, [invoice(vat, "10.00", gross, **{"Invoice Number": number})], ","))
        found = analytics(owner_browser)["figures"]["vat"]["invoiced"]
        assert (found["state"], found["difference"]) == (state, None)


def test_orders_of_noon(owner_browser, owner):
    def row(ref, status, **more):
        values = {"Order Nr": ref, "Partner SKU": "N-1", "Order Date": "2026-01-05", "Status": status}
        return values | {"Offer Price": "50", "Currency": "AED", "Customer Name": SECRET} | more

    rows = [row("N1", "Delivered"), row("N2", "Returned"), row("N3", "Cancelled"), row("N4", "Processing")]
    upload, body = saved(owner_browser, report(NOON_ORDERS, [*rows, row("N5", "Lost at sea")], ","), "noon")
    assert (body["report_type"], body["rows"]["converted"]) == ("noon_orders", 3)
    assert body["rows"]["ignored"] == {"cancelled": 1, "not_shipped": 1}
    assert body["held_for_review"]["rows"] == 0
    assert order_rows(owner, upload, "order_ref, quantity, order_status") == [
        ("N1", 1, "shipped"),
        ("N2", 1, "returned"),
        ("N5", 1, "unknown"),
    ]
    assert "noon_orders_layout" in [check["code"] for check in body["to_check_on_a_live_export"]]


def test_more_facts_of_an_amazon_order(owner_browser, owner):
    row = {"amazon-order-id": "404-7", "purchase-date": "2026-01-05", "order-status": "Shipped - Returned to Seller"}
    row |= {"sku": "M-1", "asin": "B0INVENTED", "quantity": "1", "currency": "AED", "item-price": "100"}
    row |= {"shipping-price": "12", "gift-wrap-price": "3", "item-promotion-discount": "-10", "ship-city": "Dubai"}
    bad = row | {"amazon-order-id": "404-8", "shipping-price": "see note", "gift-wrap-price": ""}
    upload, body = saved(owner_browser, report(ORDERS, [row, bad | {"item-promotion-discount": ""}]))
    assert body["rows"]["converted"] == 2, "an extra that cannot be read does not cost the order"
    assert order_rows(owner, upload, "order_status, other_sku, shipping_amount::text, discount_amount::text") == [
        ("returned", "B0INVENTED", "15.0000", "10.0000"),
        ("returned", "B0INVENTED", None, None),
    ]


# How much a file may differ


def test_broken_and_foreign_letters_cost_only_their_own_rows(owner_browser):
    good = report(SETTLEMENT, [FACTS, *LINES]).decode().split("\n")
    odd = line("Order", "ItemPrice", "Principal", "9.00", sku="SCHÖN").copy()
    content = "\n".join([*good, "\t".join(odd.get(name, "") for name in SETTLEMENT), 'S-1\t"never closed\t5'])
    upload, body = previewed(owner_browser, content.encode("cp1252"))
    assert body["rows"]["converted"] >= 4
    assert [(row["row_number"], row["reason"]) for row in body["held_for_review"]["items"]][-1] == (8, "broken_row")
    assert {note["code"] for note in body["file_notes"]} == {"letters_lost", "broken_rows"}
    totals = {total["line_type"]: total["amount"] for total in body["converted"]["totals"]}
    assert totals["fee"] == "-15.00"
    assert confirm(owner_browser, upload, body["preview_fingerprint"]).json()["file_notes"] == body["file_notes"]


def test_a_file_of_every_oddity_at_once(owner_browser):
    """UTF-16 without its mark, a banner, other names and order of columns, a typo, amounts and dates by hand."""
    names = {"settlement-id": "Settlment ID", "amount": "AMOUNT (AED)", "transaction-type": "Transaction_Type"}
    headers = [name for name in reversed(SETTLEMENT) if name not in ("posted-date-time", "total-amount")]
    rows = [
        line("Order", "ItemPrice", "Principal", "AED 1,100.00") | {"settlement-id": "994810221.0"},
        line("Order", "ItemFees", "Commission", "(15.00)") | {"settlement-id": "994810221"},
    ]
    rows = [row | {"posted-date": "5 Jan 2026", "currency": "AED"} for row in rows]
    rows = [
        row | {f"settlement-{end}-date": day for end, day in (("start", "2026/01/01"), ("end", "14-01-2026"))}
        for row in rows
    ]
    printed = ["My report, exported by hand", "", "\t".join(names.get(name, name) for name in headers)]
    printed += ["\t".join(row.get(name, "") for name in headers) for row in rows]
    body = validated(owner_browser, "\n".join(printed).encode("utf-16-le"))
    assert (body["rows"]["converted"], body["rows"]["held_for_review"]) == (2, 0)
    (statement,) = body["converted"]["statements"]
    assert (statement["statement_ref"], statement["read_total"]) == ("994810221", "1085.00")
    assert (statement["period_start"], statement["period_end"]) == ("2026-01-01", "2026-01-14")


def test_a_formula_error_costs_only_its_row(owner_browser):
    def cells(row):
        return "".join(f'<c t="{kind}"><v>{value}</v></c>' for kind, value in row)

    names = ["Refund ID", "Order ID", "Refund Date", "Refund Status", "Refund Amount", "Currency"]
    head = [("str", name) for name in names]
    rows = [
        [("str", "R-1"), ("str", "404-1"), ("str", "2026-01-05"), ("str", "Paid"), ("n", "5.5"), ("str", "AED")],
        [("str", "R-2"), ("str", "404-2"), ("str", "2026-01-05"), ("str", "Paid"), ("e", "#REF!"), ("str", "AED")],
    ]
    sheet = "".join(f"<row>{cells(row)}</row>" for row in [head, *rows])
    body = validated(
        owner_browser, pack(parts({"Refunds": sheet, "Notes": "<row><c t='str'><v>x</v></c></row>"})), file_type="xlsx"
    )
    assert body["rows"]["converted"] == 1
    (held,) = body["held_for_review"]["items"]
    assert (held["reason"], held["label"]) == ("unreadable_amount", "refund-amount: formula error #REF!")


@pytest.mark.parametrize(
    ("header", "field"),
    [
        ("Settelment ID", "statement_ref"),
        ("ammount-type", "amount_type"),
        ("amount-descripton", "fee_name"),
        ("quantity-purchase", "quantity"),
        ("ship-city", None),
        ("buyer-id", None),
        ("order", None),
        ("amount 2", None),
    ],
)
def test_one_typo_is_forgiven_in_a_long_header(header, field):
    assert reports.field_of("amazon_ae_settlement_v2", header) == field


def test_no_header_of_buyer_data_is_taken_for_a_known_one():
    private = """buyer-name buyer-email buyer-phone-number recipient-name ship-address-1 ship-city ship-state
      ship-postal-code ship-country ship-phone-number customer-name customer-email customer-phone customer-comments
      customer-legal-name customer-trn supplier-name supplier-trn billing-address delivery-address phone email name
      address city contact-name contact-number mobile-number iban account-number bank-account""".split()
    for kind in reports.REPORTS:
        assert [name for name in private if reports.field_of(kind, name)] == [], kind


# Refused only if nothing of it can be used


def test_the_good_files_of_an_upload_go_on(owner_browser, raw_folder):
    account = add_account(owner_browser)
    upload = inspected(owner_browser, report(SETTLEMENT, [FACTS, *LINES]), b"hello,world\n1,2\n")
    body = identify(owner_browser, upload, account).json()
    assert body["upload"]["state"] == "identified"
    assert map_columns(owner_browser, upload).status_code == 200
    validate(owner_browser, upload)
    shown = preview(owner_browser, upload).json()
    result = confirm(owner_browser, upload, shown["preview_fingerprint"]).json()
    assert result["rows"]["converted"] == 4
    assert [file["refused_code"] for file in result["upload"]["files"]] == [None, "unknown_report"]
    assert stored(raw_folder) == []


def test_a_saved_report_next_to_a_new_one_is_set_aside(owner_browser):
    old, new = report(SETTLEMENT, [FACTS, *LINES]), report(SETTLEMENT, [FACTS | {"settlement-id": "S-2"}, *[
        row | {"settlement-id": "S-2"} for row in LINES]])  # fmt: skip
    saved(owner_browser, old)
    _, body = saved(owner_browser, [old, new])
    assert [file["refused_code"] for file in body["upload"]["files"]] == ["already_processed", None]
    assert [statement["statement_ref"] for statement in body["converted"]["statements"]] == ["S-2"]


@pytest.mark.parametrize(
    ("content", "kind", "code"),
    [
        (excel_with("xl/vbaProject.bin"), "xlsx", "has_macros"),
        (pack(parts())[:-30], "xlsx", "broken_file"),
        (b"no table here\nat all\n", "csv", "no_table"),
    ],
)
def test_what_is_still_refused(owner_browser, content, kind, code):
    upload = start(owner_browser)
    assert send(owner_browser, upload, content, kind).status_code == 201
    assert inspect(owner_browser, upload).json()["upload"]["failure_code"] == code


def test_an_empty_file_is_refused(owner_browser):
    refused(send(owner_browser, start(owner_browser), b""), 422, "empty")
