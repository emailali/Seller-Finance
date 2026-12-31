"""Identify and Map through the real API, with the headers of the product owner's demo workbook."""

import io
import json
import re
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pytest
from app import identification, reports, uploads
from psycopg import sql
from test_uploads import cancel, get, inspect, refused, send, start, stored

ACCOUNTS = "/v1/marketplace-accounts"
SETTLEMENT = """settlement-id settlement-start-date settlement-end-date deposit-date total-amount currency
  transaction-type order-id merchant-order-id adjustment-id shipment-id marketplace-name amount-type amount-description
  amount fulfillment-id posted-date posted-date-time order-item-code merchant-order-item-id
  merchant-adjustment-item-id sku quantity-purchased promotion-id""".split()
ORDERS = """amazon-order-id merchant-order-id purchase-date last-updated-date order-status fulfillment-channel
  sales-channel order-channel ship-service-level product-name sku asin item-status quantity currency item-price item-tax
  shipping-price shipping-tax gift-wrap-price gift-wrap-tax item-promotion-discount ship-promotion-discount ship-city
  ship-state ship-postal-code ship-country promotion-ids is-business-order""".split()
BANK = ["Transaction Date", "Value Date", "Transaction Description / Narration", "Debit Amount (Money Out)"]
NOON_STATEMENT = """Statement Date|Invoice Date|Order Nr|Item Nr|Partner SKU|Noon SKU|Product Title|Transaction Type
Fulfillment Model|Currency|Quantity|Gross Sales (AED)|Noon Commission (AED)|FBN Fulfillment Fee (AED)
Shipping / Directship Fee (AED)|Payment / COD Fee (AED)|Penalties / Adjustments (AED)|VAT on Fees 5% (AED)
Net Payable (AED)|Payout ID|Status""".replace("\n", "|").split("|")
NOON_PAYOUTS = """Payout ID|Period Start|Period End|Payout Date|Bank Account (IBAN)|Currency|Total Sales (AED)
Total Returns (AED)
Total Commissions (AED)|Total Fulfillment/Shipping (AED)|Total VAT on Fees (AED)|Reserve / Hold (AED)
Net Payout Amount (AED)|Bank Reference|Payout Status""".replace("\n", "|").split("|")
# From Noon's help pages, which are linked in reports.py
NOON_DETAIL = """id_partner statement_date statement_nr marketplace order_nr item_nr awb_nr reference_number sku
  partner_sku fee_name item_status ordered_date shipped_date delivered_date returned_date currency_code net_proceeds
  referral_fee fbn_outbound_fee noon_markup noon_promo shipping_fee other_amounts total_payment""".split()
NOON_TRANSACTIONS = """Contract Order Nr|Contract Title|Reference Number|Order Number|Item Number|Order Date
Transaction Date|Title|SKU|Partner SKU|Transaction Type|Currency|Net Proceeds|Referral Fee
Fulfillment & Logistic Fee|Shipping Credits
Other Order Fee|Order Subsidies|Non-Order Fee|Non-Order Subsidy|Others|Total""".replace("\n", "|").split("|")
# The names that the product owner noted, with the columns that every row needs
NOON_NOTED = """Reference Nr|Order Nr|Item Nr|Partner SKUs|SKUs|Transaction Date|Transaction Type|Currency|Net Proceeds
Referral Fee including VAT|Fullfilment & Logistics Fees including VAT|Shipping Credits/Subsidies|Non-Order Fees
Others including VAT|Total""".replace("\n", "|").split("|")
KEPT = {
    "amazon_ae_settlement_v2": {
        "settlement-id": "statement_ref",
        "settlement-start-date": "period_start",
        "settlement-end-date": "period_end",
        "deposit-date": "paid_on",
        "total-amount": "payout_amount",
        "currency": "currency",
        "transaction-type": "line_type",
        "marketplace-name": "marketplace_name",
        "order-id": "order_ref",
        "amount-type": "amount_type",
        "amount-description": "fee_name",
        "amount": "amount",
        "posted-date": "posted_on",
        "posted-date-time": "posted_at",
        "sku": "marketplace_sku",
        "quantity-purchased": "quantity",
    },
    "amazon_ae_all_orders": {
        "amazon-order-id": "order_ref",
        "purchase-date": "posted_at",
        "order-status": "order_status",
        "sku": "marketplace_sku",
        "quantity": "quantity",
        "currency": "currency",
        "item-price": "amount",
        "item-tax": "vat_amount",
        "asin": "other_sku",
        "shipping-price": "shipping_amount",
        "gift-wrap-price": "gift_wrap_amount",
        "item-promotion-discount": "item_discount",
        "ship-promotion-discount": "shipping_discount",
    },
    "noon_statement_detail": {
        "statement-nr": "statement_ref",
        "statement-date": "statement_date",
        "order-nr": "order_ref",
        "item-nr": "item_ref",
        "reference-number": "transaction_ref",
        "id-partner": "partner_ref",
        "awb-nr": "awb_ref",
        "sku": "other_sku",
        "shipped-date": "shipped_on",
        "partner-sku": "marketplace_sku",
        "fee-name": "fee_name",
        "item-status": "order_status",
        "ordered-date": "ordered_on",
        "delivered-date": "delivered_on",
        "returned-date": "returned_on",
        "currency-code": "currency",
        "net-proceeds": "sale_amount",
        "referral-fee": "fee_referral",
        "fbn-outbound-fee": "fee_fulfilment",
        "noon-markup": "price_adjustment",
        "noon-promo": "order_subsidy",
        "shipping-fee": "shipping_credit",
        "other-amounts": "other_amount",
        "total-payment": "net_amount",
    },
    "noon_transactions": {
        "reference-number": "transaction_ref",
        "order-number": "order_ref",
        "item-number": "item_ref",
        "order-date": "ordered_on",
        "transaction-date": "posted_on",
        "title": "fee_name",
        "partner-sku": "marketplace_sku",
        "transaction-type": "line_type",
        "currency": "currency",
        "net-proceeds": "sale_amount",
        "referral-fee": "fee_referral",
        "fulfillment-&-logistic-fee": "fee_fulfilment",
        "shipping-credits": "shipping_credit",
        "other-order-fee": "other_order_fee",
        "order-subsidies": "order_subsidy",
        "non-order-fee": "non_order_fee",
        "non-order-subsidy": "non_order_subsidy",
        "others": "other_amount",
        "total": "net_amount",
    },
    "noon_statement_report": {
        "statement-date": "statement_date",
        "invoice-date": "posted_on",
        "order-nr": "order_ref",
        "item-nr": "item_ref",
        "partner-sku": "marketplace_sku",
        "transaction-type": "line_type",
        "currency": "currency",
        "quantity": "quantity",
        "gross-sales-(aed)": "sale_amount",
        "noon-commission-(aed)": "fee_referral",
        "fbn-fulfillment-fee-(aed)": "fee_fulfilment",
        "shipping-/-directship-fee-(aed)": "fee_shipping",
        "payment-/-cod-fee-(aed)": "fee_payment",
        "penalties-/-adjustments-(aed)": "fee_adjustment",
        "vat-on-fees-5%-(aed)": "fee_vat",
        "net-payable-(aed)": "net_amount",
        "payout-id": "payout_ref",
    },
    "noon_payout_summary": {
        "payout-id": "payout_ref",
        "period-start": "period_start",
        "period-end": "period_end",
        "payout-date": "paid_on",
        "currency": "currency",
        "total-sales-(aed)": "sale_amount",
        "total-returns-(aed)": "refund_amount",
        "total-commissions-(aed)": "fee_referral",
        "total-fulfillment/shipping-(aed)": "fee_fulfilment",
        "total-vat-on-fees-(aed)": "fee_vat",
        "reserve-/-hold-(aed)": "reserve_amount",
        "net-payout-amount-(aed)": "payout_amount",
        "payout-status": "payout_status",
    },
}
HEADERS = {
    "amazon_ae_settlement_v2": SETTLEMENT,
    "amazon_ae_all_orders": ORDERS,
    "noon_statement_detail": NOON_DETAIL,
    "noon_transactions": NOON_TRANSACTIONS,
    "noon_statement_report": NOON_STATEMENT,
    "noon_payout_summary": NOON_PAYOUTS,
}
SECRET = "Fatima Example"


def _row(headers) -> list[str]:
    return ["AED" if "currency" in header.casefold() else SECRET for header in headers][:-1]


def table(headers, delimiter="\t") -> bytes:
    """A banner, the headers, and a row with a value that must never be seen again."""
    return "\n".join(["Demo data", delimiter.join(headers), delimiter.join(_row(headers))]).encode()


def workbook(**sheets) -> bytes:
    def cells(row):
        return "".join(f'<c t="inlineStr"><is><t>{value}</t></is></c>' for value in row)

    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    office = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    package = "http://schemas.openxmlformats.org/package/2006/relationships"
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr(
            "_rels/.rels",
            f'<Relationships xmlns="{package}"><Relationship Id="r" Type="{office}/officeDocument" '
            'Target="xl/workbook.xml"/></Relationships>',
        )
        names = "".join(f'<sheet name="{name}" sheetId="{i}" r:id="s{i}"/>' for i, name in enumerate(sheets, 1))
        archive.writestr(
            "xl/workbook.xml", f'<workbook xmlns="{main}" xmlns:r="{office}"><sheets>{names}</sheets></workbook>'
        )
        parts = "".join(
            f'<Relationship Id="s{i}" Type="{office}/worksheet" Target="s{i}.xml"/>' for i in range(1, len(sheets) + 1)
        )
        archive.writestr("xl/_rels/workbook.xml.rels", f'<Relationships xmlns="{package}">{parts}</Relationships>')
        for i, headers in enumerate(sheets.values(), 1):
            rows = [["Demo data"], headers, _row(headers)]
            body = "".join(f"<row>{cells(row)}</row>" for row in rows)
            archive.writestr(f"xl/s{i}.xml", f'<worksheet xmlns="{main}"><sheetData>{body}</sheetData></worksheet>')
    return packed.getvalue()


@pytest.fixture
def account(owner_browser) -> str:
    return add_account(owner_browser)


def add_account(person, marketplace="amazon_ae", name="Main shop") -> str:
    response = person.post(ACCOUNTS, json={"marketplace": marketplace, "display_name": name})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def inspected(person, *files, file_type="csv") -> str:
    upload = start(person)
    for file in files:
        assert send(person, upload, file, file_type).status_code == 201
    assert inspect(person, upload).json()["upload"]["state"] == "inspected"
    return upload


def identify(person, upload, account, **more):
    return person.post(f"/v1/uploads/{upload}/identify", json={"marketplace_account_id": account} | more)


def map_columns(person, upload):
    return person.post(f"/v1/uploads/{upload}/map")


def ended(response, code: str, raw_folder) -> dict:
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["upload"]["state"], body["upload"]["failure_code"]) == ("failed", code)
    assert stored(raw_folder) == []
    return body


def mappings(owner, account) -> list:
    return owner.execute(
        """select report_type, version, mapping, header_fingerprint from app.column_mappings
           where marketplace_account_id = %s order by version""",
        [account],
    ).fetchall()


# The two reports


@pytest.mark.parametrize("kind", KEPT)
def test_a_report_is_identified_and_mapped(owner_browser, owner, raw_folder, kind):
    account = add_account(owner_browser, reports.REPORTS[kind].marketplace)
    headers = HEADERS[kind]
    upload = inspected(owner_browser, table(headers))
    response = identify(owner_browser, upload, account)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["upload"] == get(owner_browser, upload)
    assert (body["upload"]["state"], body["report_type"]) == ("identified", kind)
    assert body["marketplace_account_id"] == account
    (file,) = body["files"]
    (sheet,) = file["sheets"]
    assert (file["problem"], sheet["is_used"], sheet["header_row"]) == (None, True, 2)
    assert [column["header"] for column in sheet["columns"]] == headers, "every column is shown, kept or not"
    kept = {reports.normal(column["header"]): column["field"] for column in sheet["columns"] if column["field"]}
    assert kept == KEPT[kind]
    assert mappings(owner, account) == [], "nothing is kept before the member accepts it"

    mapped = map_columns(owner_browser, upload)
    assert mapped.json()["upload"]["state"] == "mapped"
    assert mapped.json()["files"] == body["files"]
    ((kept_kind, version, mapping, _),) = mappings(owner, account)
    assert (kept_kind, version, mapping) == (kind, 1, KEPT[kind])
    assert len(stored(raw_folder)) == 1, "Validate still needs the file"
    assert owner.execute("select report_type from app.upload_batches where id = %s", [upload]).fetchone() == (kind,)


def test_every_field_is_allowed_by_the_database(owner):
    for kind in KEPT:
        allowed = "select app.mapping_is_allowed(%s::jsonb)"
        assert owner.execute(allowed, [json.dumps(KEPT[kind])]).fetchone() == (True,)


DROPPED = {
    "amazon_ae_all_orders": "product-name ship-city ship-state ship-postal-code ship-country",
    "noon_transactions": "Contract Title",
    "noon_statement_report": "Product Title|Noon SKU|Status",
    "noon_payout_summary": "Bank Account (IBAN)|Bank Reference",
}


@pytest.mark.parametrize("kind", DROPPED)
def test_columns_that_must_never_be_kept(kind):
    names = DROPPED[kind].split("|") if "|" in DROPPED[kind] or kind == "noon_transactions" else DROPPED[kind].split()
    for name in names:
        assert name in HEADERS[kind]
        assert reports.field_of(kind, name) is None, name


def test_no_known_column_can_hold_buyer_data():
    never = set("buyer customer recipient phone email address city state postal country iban bank awb contract".split())
    for kind, report in reports.REPORTS.items():
        for header in report.fields:
            # Amounts, numbers of payments to the seller, and the shipment number, which names nobody. It ties a fee of
            # Noon for a whole shipment to its product.
            allowed = {"net-bank-deposit", "bank-transaction-id", "awb", "awb-nr", *reports.AFTER_DISCOUNT}
            if (kind, header) != ("bank_statement", "bank-reference") and header not in allowed:
                assert not never & set(re.split(r"[^a-z]+", header)), header


def test_the_known_headers_are_written_as_they_are_compared():
    for report in reports.REPORTS.values():
        assert [reports.normal(header) for header in report.fields] == list(report.fields)
        assert report.signature | report.optional <= set(report.fields.values())


def test_a_noon_export_with_the_names_that_were_noted(owner_browser, owner):
    account = add_account(owner_browser, "noon")
    upload = inspected(owner_browser, table(NOON_NOTED))
    assert identify(owner_browser, upload, account).json()["report_type"] == "noon_transactions"
    assert map_columns(owner_browser, upload).json()["upload"]["state"] == "mapped"
    kept = mappings(owner, account)[0][2]
    assert kept == {
        "reference-nr": "transaction_ref",
        "order-nr": "order_ref",
        "item-nr": "item_ref",
        "partner-skus": "marketplace_sku",
        "transaction-date": "posted_on",
        "transaction-type": "line_type",
        "currency": "currency",
        "net-proceeds": "sale_amount",
        "referral-fee-including-vat": "fee_referral",
        "fullfilment-&-logistics-fees-including-vat": "fee_fulfilment",
        "shipping-credits/subsidies": "shipping_credit",
        "non-order-fees": "non_order_fee",
        "others-including-vat": "other_amount",
        "total": "net_amount",
    }, "the name tells whether VAT is in the fee"


def test_a_fee_with_and_without_vat_side_by_side(owner_browser):
    """Shown to the person. Validate then holds only the rows in which the two disagree."""
    account = add_account(owner_browser, "noon")
    upload = inspected(owner_browser, table([*NOON_TRANSACTIONS, "Referral Fee including VAT"]))
    identify(owner_browser, upload, account)
    body = map_columns(owner_browser, upload).json()
    assert (body["upload"]["state"], body["files"][0]["problem"]) == ("mapped", None)
    assert body["files"][0]["sheets"][0]["double_columns"] == ["referral-fee / referral-fee-including-vat"]


def test_a_noon_report_in_another_currency_is_the_same_report(owner_browser):
    """The demo layouts have the currency in their headers."""
    for code in ("SAR", "USD", "EUR"):
        assert reports.recognise([header.replace("AED", code) for header in NOON_STATEMENT]) == "noon_statement_report"


def test_a_new_column_is_dropped_and_its_name_is_not_stored(owner_browser, account, owner, caplog):
    upload = inspected(owner_browser, table([*ORDERS, "buyer-phone-number"]))
    body = identify(owner_browser, upload, account).json()
    last = body["files"][0]["sheets"][0]["columns"][-1]
    assert (last["header"], last["field"], last["suggested"]) == ("buyer-phone-number", None, None)
    assert map_columns(owner_browser, upload).status_code == 200
    names = owner.execute("select tablename from pg_tables where schemaname = 'app'").fetchall()
    for (name,) in names:
        rows = str(owner.execute(sql.SQL("select t::text from app.{} t").format(sql.Identifier(name))).fetchall())
        assert "buyer-phone" not in rows, name
        assert "ship-city" not in rows, name
        assert SECRET not in rows, name
    assert "buyer-phone" not in caplog.text


def test_no_value_leaves_the_steps(owner_browser, account):
    upload = inspected(owner_browser, table(SETTLEMENT))
    assert SECRET not in identify(owner_browser, upload, account).text + map_columns(owner_browser, upload).text


@pytest.mark.parametrize("change", [str.upper, lambda h: h.replace("-", "_"), lambda h: f" {h.replace('-', ' ')} "])
def test_small_changes_to_the_headers(owner_browser, account, owner, change):
    upload = inspected(owner_browser, table([change(header) for header in SETTLEMENT]))
    assert identify(owner_browser, upload, account).json()["report_type"] == "amazon_ae_settlement_v2"
    assert map_columns(owner_browser, upload).json()["upload"]["state"] == "mapped"
    assert mappings(owner, account)[0][2] == KEPT["amazon_ae_settlement_v2"], "with the names of this app"


# More than one report


def test_a_workbook_with_several_reports(owner_browser, account):
    file = workbook(Settlement=SETTLEMENT, Orders=ORDERS, Bank=BANK)
    upload = inspected(owner_browser, file, file_type="xlsx")
    body = identify(owner_browser, upload, account, report_type="amazon_ae_all_orders").json()
    sheets = body["files"][0]["sheets"]
    assert [(s["name"], s["report_type"], s["is_used"], len(s["columns"])) for s in sheets] == [
        ("Settlement", "amazon_ae_settlement_v2", False, 0),
        ("Orders", "amazon_ae_all_orders", True, 29),
        ("Bank", None, False, 0),
    ]
    assert body["files"][0]["reports"] == ["amazon_ae_settlement_v2", "amazon_ae_all_orders"]
    assert map_columns(owner_browser, upload).json()["files"][0]["sheets"] == sheets


def test_a_report_that_is_not_there(owner_browser, account):
    upload = inspected(owner_browser, table(SETTLEMENT))
    asked = identify(owner_browser, upload, account, report_type="amazon_ae_all_orders").json()
    assert (asked["needs"], asked["upload"]["state"]) == ("columns", "inspected")
    refused(identify(owner_browser, upload, account, report_type="tax_return"), 422)


def test_several_files_of_the_same_report(owner_browser, account, owner):
    changed = [*SETTLEMENT[:-1], "something-new"]
    upload = inspected(owner_browser, table(SETTLEMENT), table(SETTLEMENT, ","), table(changed))
    assert identify(owner_browser, upload, account).json()["upload"]["state"] == "identified"
    map_columns(owner_browser, upload)
    assert [version for _, version, _, _ in mappings(owner, account)] == [1, 2], "one version for each layout"
    again = inspected(owner_browser, table(SETTLEMENT) + b"\nmore")
    identify(owner_browser, again, account)
    map_columns(owner_browser, again)
    assert len(mappings(owner, account)) == 2, "a known layout adds nothing"


# Refusals


@pytest.mark.parametrize("kind", KEPT)
def test_a_report_needs_all_of_its_marks(kind):
    assert reports.recognise(HEADERS[kind]) == kind
    for mark in reports.REPORTS[kind].signature:
        assert reports.recognise([h for h in HEADERS[kind] if reports.field_of(kind, h) != mark]) is None


def test_an_unknown_report_next_to_a_known_one_is_set_aside(owner_browser, account, raw_folder):
    upload = inspected(owner_browser, table(BANK), table(SETTLEMENT))
    body = identify(owner_browser, upload, account).json()
    assert (body["upload"]["state"], body["report_type"]) == ("identified", "amazon_ae_settlement_v2")
    assert [file["refused_code"] for file in body["upload"]["files"]] == ["unknown_report", None]
    assert [file["problem"] and file["problem"]["code"] for file in body["files"]] == ["unknown_report", None]
    assert len(stored(raw_folder)) == 1
    assert map_columns(owner_browser, upload).json()["upload"]["state"] == "mapped"


def test_unknown_reports_alone_ask_what_their_columns_hold(owner_browser, account, raw_folder):
    upload = inspected(owner_browser, table(BANK), table(BANK) + b"\nmore")
    body = identify(owner_browser, upload, account).json()
    assert (body["needs"], body["report_type"], body["upload"]["state"]) == ("columns", None, "inspected")
    assert len(stored(raw_folder)) == 2, "nothing is thrown away before the member answers"
    for file in body["files"]:
        assert [column["header"] for column in file["sheets"][0]["columns"]] == BANK


@pytest.mark.parametrize("kind", KEPT)
def test_a_missing_column_is_named_and_does_not_end_the_upload(owner_browser, owner, kind):
    account = add_account(owner_browser, reports.REPORTS[kind].marketplace)
    optional = reports.REPORTS[kind].optional
    assert reports.missing(kind, HEADERS[kind]) == []
    for header, field in KEPT[kind].items():
        without = [h for h in HEADERS[kind] if reports.normal(h) != header]
        assert reports.missing(kind, without) == ([] if field in optional else [header])
    upload = inspected(owner_browser, table([h for h in HEADERS[kind] if reports.field_of(kind, h) != "currency"]))
    if any("AED" in header for header in HEADERS[kind]):  # the names of the columns say it, so nobody has to
        body = identify(owner_browser, upload, account).json()
        assert (body["needs"], body["upload"]["state"]) == (None, "identified")
        return
    asked = identify(owner_browser, upload, account).json()
    assert (asked["needs"], asked["upload"]["state"]) == ("currency", "inspected")
    found = identify(owner_browser, upload, account, currency="AED").json()
    assert (found["needs"], found["upload"]["state"]) == (None, "identified")
    body = map_columns(owner_browser, upload).json()
    assert body["upload"]["state"] == "mapped"
    assert body["files"][0]["sheets"][0]["missing_columns"][0].startswith("currency")
    assert "currency" not in mappings(owner, account)[0][2].values()


def test_the_time_column_is_optional(owner_browser, account, owner):
    upload = inspected(owner_browser, table([h for h in SETTLEMENT if h != "posted-date-time"]))
    identify(owner_browser, upload, account)
    assert map_columns(owner_browser, upload).json()["upload"]["state"] == "mapped"
    assert "posted-date-time" not in mappings(owner, account)[0][2]


def test_a_column_that_appears_twice(owner_browser, account):
    upload = inspected(owner_browser, table([*SETTLEMENT, "Amount"]))
    identify(owner_browser, upload, account)
    body = map_columns(owner_browser, upload).json()
    assert (body["upload"]["state"], body["files"][0]["sheets"][0]["double_columns"]) == ("mapped", ["amount"])


@pytest.mark.parametrize(
    ("kind", "header", "field"),
    [
        ("noon_transactions", "Partner SKUs/SKUs", "marketplace_sku"),
        ("noon_transactions", "PARTNER  SKU", "marketplace_sku"),
        ("noon_statement_detail", "Partner SKUs / SKUs", "marketplace_sku"),
        ("noon_transactions", "Fullfilment & Logistics Fees", "fee_fulfilment"),
        ("noon_transactions", "Fulfilment and Logistics Fee (incl. VAT)", "fee_fulfilment"),
        ("noon_transactions", "Order No.", "order_ref"),
        ("noon_statement_report", "Item Number", "item_ref"),
        ("noon_statement_report", "Gross Sales", "sale_amount"),
        ("noon_statement_report", "Gross Sales (SAR)", "sale_amount"),
        # Not the same thing, so they are dropped
        ("noon_transactions", "SKU", None),
        ("noon_transactions", "Referral Fee excluding VAT", None),
        ("noon_transactions", "Referral Fee VAT", None),
        ("noon_statement_report", "Gross Sales (AED) last year", None),
        ("amazon_ae_all_orders", "item-price-2", None),
    ],
)
def test_other_ways_to_write_a_header(kind, header, field):
    assert reports.field_of(kind, header) == field


def test_two_headers_with_one_meaning_never_have_different_fields():
    with pytest.raises(ValueError, match="too similar"):
        reports.Report("noon", "test", frozenset(), {"fee": "fee_vat", "fees": "fee_name"})


def test_a_dropped_column_may_appear_twice(owner_browser, account):
    upload = inspected(owner_browser, table([*SETTLEMENT, "promotion-id"]))
    identify(owner_browser, upload, account)
    assert map_columns(owner_browser, upload).json()["upload"]["state"] == "mapped"


def test_the_account_must_fit(owner_browser, account, browser, new_organization, owner):
    noon = add_account(owner_browser, "noon", "Main shop")
    noon_file = inspected(owner_browser, table(NOON_STATEMENT))
    refused(identify(owner_browser, noon_file, account), 409, "the chosen account is for Amazon.ae")
    upload = inspected(owner_browser, table(SETTLEMENT))
    refused(identify(owner_browser, upload, noon), 409, "the chosen account is for Noon")
    refused(identify(owner_browser, upload, str(uuid.uuid4())), 404, "account was not found")
    new_organization("Other shop", "stranger@example.com")
    stranger = browser()
    stranger.sign_in("stranger@example.com")
    refused(identify(owner_browser, upload, add_account(stranger)), 404, "account was not found")
    owner.execute("update app.marketplace_accounts set archived_at = now() where id = %s", [noon])
    refused(identify(owner_browser, upload, noon), 404, "account was not found")
    assert [item["id"] for item in owner_browser.get(ACCOUNTS).json()] == [account]
    assert get(owner_browser, upload)["state"] == "inspected"


# Order, repeats and simultaneous requests


def test_the_steps_have_an_order(owner_browser, account):
    upload = start(owner_browser)
    send(owner_browser, upload, table(SETTLEMENT))
    refused(identify(owner_browser, upload, account), 409, "not ready")
    inspect(owner_browser, upload)
    refused(map_columns(owner_browser, upload), 409, "not ready")
    first = identify(owner_browser, upload, account)
    assert identify(owner_browser, upload, account).json() == first.json(), "a retry after a lost answer"
    refused(inspect(owner_browser, upload), 409, "already past")
    second = map_columns(owner_browser, upload)
    assert map_columns(owner_browser, upload).json() == second.json()
    refused(identify(owner_browser, upload, account), 409, "already past")
    assert cancel(owner_browser, upload).json()["state"] == "cancelled"
    refused(map_columns(owner_browser, upload), 409, "has ended")


def test_a_second_answer_cannot_change_the_first(owner_browser, account):
    file = workbook(Settlement=SETTLEMENT, Orders=ORDERS)
    upload = inspected(owner_browser, file, file_type="xlsx")
    identify(owner_browser, upload, account, report_type="amazon_ae_all_orders")
    other = add_account(owner_browser, name="Second shop")
    refused(identify(owner_browser, upload, other, report_type="amazon_ae_all_orders"), 409, "differently")
    refused(identify(owner_browser, upload, account, report_type="amazon_ae_settlement_v2"), 409, "differently")
    sheets = map_columns(owner_browser, upload).json()["files"][0]["sheets"]
    assert [sheet["is_used"] for sheet in sheets] == [False, True]


@pytest.mark.parametrize("step", ["identify", "map"])
def test_a_cancel_during_a_step_wins(owner_browser, account, monkeypatch, owner, step):
    upload = inspected(owner_browser, table(SETTLEMENT))
    if step == "map":
        identify(owner_browser, upload, account)
    real = uploads.inspect_file

    def cancel_then_open(*arguments, **options):
        found = real(*arguments, **options)
        cancel(owner_browser, upload)
        return found

    monkeypatch.setattr(uploads, "inspect_file", cancel_then_open)
    done = identify(owner_browser, upload, account) if step == "identify" else map_columns(owner_browser, upload)
    refused(done, 409, "has ended")
    assert (get(owner_browser, upload)["state"], mappings(owner, account)) == ("cancelled", [])


def test_two_uploads_of_the_same_layout_at_once(owner_browser, account, owner, monkeypatch):
    def slowly(*arguments):  # between looking for the layout and saving it
        time.sleep(0.2)
        return reports.fingerprint(*arguments)

    monkeypatch.setattr(identification, "fingerprint", slowly)
    ready = [inspected(owner_browser, table(SETTLEMENT) + str(i).encode()) for i in range(4)]
    for upload in ready:
        identify(owner_browser, upload, account)
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda upload: map_columns(owner_browser, upload).status_code, ready))
    assert (answers, len(mappings(owner, account))) == ([200] * 4, 1)


def test_a_file_that_can_no_longer_be_opened(owner_browser, account, raw_folder, monkeypatch):
    upload = inspected(owner_browser, table(SETTLEMENT))
    monkeypatch.setattr(uploads, "inspect_file", lambda *_, **__: identification.Findings(problem="too_slow"))
    body = ended(identify(owner_browser, upload, account), "too_slow", raw_folder)
    assert body["files"][0]["problem"]["code"] == "too_slow"


def test_who_may_identify_and_map(owner_browser, account, join, browser, new_organization):
    upload = inspected(owner_browser, table(SETTLEMENT))
    viewer = join("viewer")
    new_organization("Other shop", "stranger@example.com")
    stranger = browser()
    stranger.sign_in("stranger@example.com")
    refused(identify(viewer, upload, account), 403, "view this but not change")
    refused(map_columns(viewer, upload), 403, "view this but not change")
    refused(identify(stranger, upload, add_account(stranger)), 404, "upload was not found")
    refused(map_columns(stranger, upload), 404, "upload was not found")
    accountant = join("accountant")
    assert identify(accountant, upload, account).status_code == 200
    assert map_columns(accountant, upload).status_code == 200


# Marketplace accounts


def test_accounts(owner_browser, join, browser, new_organization, owner):
    assert owner_browser.get(ACCOUNTS).json() == []
    created = owner_browser.post(ACCOUNTS, json={"marketplace": "noon", "display_name": "  Shop  "})
    assert created.status_code == 201
    assert created.json() == {"id": created.json()["id"], "marketplace": "noon", "display_name": "Shop"}
    assert join("viewer").get(ACCOUNTS).json() == [created.json()]
    refused(owner_browser.post(ACCOUNTS, json={"marketplace": "noon", "display_name": "Shop"}), 409, "already")
    add_account(owner_browser, "amazon_ae", "Shop")
    new_organization("Other shop", "stranger@example.com")
    stranger = browser()
    stranger.sign_in("stranger@example.com")
    assert stranger.get(ACCOUNTS).json() == []
    add_account(stranger, "noon", "Shop")
    assert owner.execute(
        "select count(*) from app.audit_events where event_type = 'marketplace_account.created' and entity_id = %s",
        [created.json()["id"]],
    ).fetchone() == (1,)


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"marketplace": "amazon_sa", "display_name": "Shop"},
        {"marketplace": "noon", "display_name": "  "},
        {"marketplace": "noon", "display_name": "a" * 121},
        {"marketplace": "noon", "display_name": "a\0b"},
        {"marketplace": "noon", "display_name": "Shop", "organization_id": str(uuid.uuid4())},
    ],
)
def test_account_details_that_are_refused(owner_browser, body):
    refused(owner_browser.post(ACCOUNTS, json=body), 422)


def test_a_viewer_adds_no_account_and_there_is_a_limit(owner_browser, join):
    body = {"marketplace": "noon", "display_name": "Shop"}
    refused(join("viewer").post(ACCOUNTS, json=body), 403)
    for number in range(20):
        add_account(owner_browser, "noon", f"Shop {number}")
    refused(owner_browser.post(ACCOUNTS, json=body), 409, "at most 20")
