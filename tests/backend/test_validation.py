"""Validate: what each row is, planted errors, and the endpoint. All data is invented."""

import json
import uuid
from decimal import Decimal as D

import pytest
from app import inspection, validation
from app.inspection import Number, Pick, read_rows
from app.lines import CannotValidate, Reader, amazon_line_type
from psycopg import sql
from test_identification import (
    NOON_NOTED,
    NOON_PAYOUTS,
    NOON_STATEMENT,
    ORDERS,
    SETTLEMENT,
    add_account,
    ended,
    identify,
    inspected,
    map_columns,
)
from test_inspection import pack, parts
from test_uploads import cancel, get, refused, stored

# Amazon.ae settlement

FACTS = {
    "settlement-id": "S-1",
    "settlement-start-date": "01.01.2026 00:00:00 UTC",
    "settlement-end-date": "14.01.2026 00:00:00 UTC",
    "deposit-date": "16.01.2026 00:00:00 UTC",
    "total-amount": "82.50",
    "currency": "AED",
}


def line(kind, group, description, amount, **more):
    return {
        "settlement-id": "S-1",
        "transaction-type": kind,
        "amount-type": group,
        "amount-description": description,
        "amount": amount,
        "order-id": "404-1",
        "sku": "CUP",
        "posted-date": "05.01.2026",
    } | {name.replace("_", "-"): value for name, value in more.items()}


LINES = [
    line("Order", "ItemPrice", "Principal", "100.00"),
    line("Order", "ItemPrice", "Tax", "5.00"),
    line("Order", "ItemFees", "Commission", "-15.00"),
    line("other-transaction", "other-transaction", "Current Reserve Amount", "-7.50", order_id="", sku=""),
]


def report(headers, rows, delimiter="\t") -> bytes:
    printed = [delimiter.join(headers)] + [delimiter.join(row.get(name, "") for name in headers) for row in rows]
    return "\n".join(printed).encode()


def ready(person, content, marketplace="amazon_ae", file_type="csv"):
    files = content if isinstance(content, list) else [content]
    accounts = person.get("/v1/marketplace-accounts").json()
    account = next((a["id"] for a in accounts if a["marketplace"] == marketplace), None)
    upload = inspected(person, *files, file_type=file_type)
    response = identify(person, upload, account or add_account(person, marketplace))
    assert response.json()["upload"]["state"] == "identified", response.text
    assert map_columns(person, upload).json()["upload"]["state"] == "mapped"
    return upload


def validate(person, upload):
    return person.post(f"/v1/uploads/{upload}/validate")


def validated(person, content, marketplace="amazon_ae", **more) -> dict:
    response = validate(person, ready(person, content, marketplace, **more))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["upload"]["state"] == "validated", body["problems"]
    rows = body["rows"]
    assert rows["read"] == rows["understood"] + sum(rows["ignored"].values()) + rows["quarantined"]
    return body


def totals(statement) -> dict:
    return {total["line_type"]: total["amount"] for total in statement["totals"]}


def test_a_settlement_that_balances(owner_browser, raw_folder):
    body = validated(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    assert body["rows"] == {"read": 5, "understood": 4, "ignored": {"statement_header": 1}, "quarantined": 0}
    (statement,) = body["statements"]
    assert totals(statement) == {"sale": "100.00", "vat": "5.00", "fee": "-15.00", "reserve_held": "-7.50"}
    assert {name: value for name, value in statement.items() if name != "totals"} == {
        "statement_ref": "S-1",
        "period_start": "2026-01-01",
        "period_end": "2026-01-14",
        "quarantined_amount": "0.00",
        "read_total": "82.50",
        "stated_total": "82.50",
        "difference": "0.00",
        "balance": "passed",
    }
    assert body["payouts"] == [{"payout_ref": "S-1", "paid_on": "2026-01-16", "amount": "82.50"}]
    assert (body["orders"], body["quarantined"], body["unknown_labels"], body["problems"]) == (None, [], [], {})
    assert len(stored(raw_folder)) == 1, "Process still needs the file"


def test_nothing_is_stored(owner_browser, owner):
    secret = line("Order", "ItemPrice", "Mystery", "1.00", promotion_id="Fatima Example")
    body = validated(owner_browser, report(SETTLEMENT, [FACTS, *LINES, secret]))
    assert "Fatima" not in json.dumps(body)
    upload = body["upload"]["id"]
    for table in ("statements", "statement_lines", "payouts", "order_lines", "quarantined_lines"):
        query = sql.SQL("select count(*) from app.{} t where t::text like %s").format(sql.Identifier(table))
        assert owner.execute(query, [f"%{upload}%"]).fetchone() == (0,), table


def test_an_unknown_label_is_shown_and_in_no_total(owner_browser):
    odd = line("Order", "ItemPrice", "Eid Surprise", "3.25")
    rows = [FACTS | {"total-amount": "89.00"}, *LINES, odd, odd]
    body = validated(owner_browser, report(SETTLEMENT, rows))
    name = "Order / ItemPrice / Eid Surprise"
    assert body["unknown_labels"] == [{"label": name, "rows": 2, "amount": "6.50"}]
    (statement,) = body["statements"]
    assert "3.25" not in str(statement["totals"]) and sum(map(D, totals(statement).values())) == D("82.50")
    assert (statement["quarantined_amount"], statement["read_total"]) == ("6.50", "89.00")
    assert statement["balance"] == "passed", "the rows were all read, even though two are not understood"
    first = body["quarantined"][0]
    assert (first["row_number"], first["reason"], first["label"]) == (7, "unknown_line_type", name)
    assert (first["order_ref"], first["amount"], first["sheet"]) == ("404-1", "3.25", None)


@pytest.mark.parametrize(
    ("change", "reason", "difference"),
    [
        ({"amount": "1,50"}, "unreadable_amount", "-100.00"),
        ({"amount": ""}, "unreadable_amount", "-100.00"),
        ({"posted-date": "05/01/2026"}, "unreadable_date", "0.00"),
        ({"posted-date": ""}, "unreadable_date", "0.00"),
        ({"order-id": "Fatima Example"}, "unreadable_reference", "0.00"),
        ({"settlement-id": ""}, "unreadable_reference", "-100.00"),
    ],
)
def test_a_planted_error_is_quarantined(owner_browser, change, reason, difference):
    body = validated(owner_browser, report(SETTLEMENT, [FACTS, LINES[0] | change, *LINES[1:]]))
    (row,) = body["quarantined"]
    assert (row["reason"], row["row_number"], row["detail"]) == (reason, 3, validation.REASONS[reason])
    assert "Fatima" not in json.dumps(body)
    statement = next(s for s in body["statements"] if s["statement_ref"])
    assert statement["difference"] == difference
    assert statement["balance"] == ("passed" if difference == "0.00" else "failed")


@pytest.mark.parametrize(
    ("rows", "difference"),
    [
        (LINES[1:], "-100.00"),  # a row is missing
        ([LINES[0], *LINES], "100.00"),  # a row is there twice
        ([LINES[0] | {"amount": "100.01"}, *LINES[1:]], "0.01"),  # one fils
        ([LINES[0] | {"amount": "-100.00"}, *LINES[1:]], "-200.00"),  # a turned sign
    ],
)
def test_a_statement_that_does_not_balance_is_shown_as_failed(owner_browser, rows, difference):
    (statement,) = validated(owner_browser, report(SETTLEMENT, [FACTS, *rows]))["statements"]
    assert (statement["balance"], statement["difference"]) == ("failed", difference)


@pytest.mark.parametrize(
    ("facts", "code", "says"),
    [
        ([{"total-amount": ""}], "unreadable_statement", "no period, total or currency"),
        ([{"total-amount": "82,5"}], "unreadable_statement", "cannot be read"),
        ([{"settlement-start-date": "01/01/2026"}], "unreadable_statement", "cannot be read"),
        ([{}, {"total-amount": "82.51"}], "unreadable_statement", "two different things"),
        ([{"currency": "USD"}], "unsupported_currency", "not in AED"),
        ([{"currency": ""}], "unreadable_statement", "no period, total or currency"),
    ],
)
def test_a_settlement_that_cannot_be_trusted_ends_the_upload(owner_browser, raw_folder, facts, code, says):
    upload = ready(owner_browser, report(SETTLEMENT, [*(FACTS | change for change in facts), *LINES]))
    body = ended(validate(owner_browser, upload), code, raw_folder)
    (problem,) = body["problems"].values()
    assert problem["code"] == code and says in problem["detail"]
    assert (body["statements"], body["payouts"], body["rows"]["read"]) == ([], [], 0), "no figures of a refused file"


def test_repeated_facts_and_several_settlements_and_files(owner_browser):
    second = [FACTS | {"settlement-id": "S-2", "total-amount": "100"}, LINES[0] | {"settlement-id": "S-2"}]
    files = [
        report(SETTLEMENT, [FACTS, FACTS, *LINES[:2], *second]),
        report(SETTLEMENT, [FACTS | row for row in LINES[2:]]),  # the rest of S-1, with its facts on each row
    ]
    body = validated(owner_browser, files)
    assert [(s["statement_ref"], s["balance"]) for s in body["statements"]] == [("S-1", "passed"), ("S-2", "passed")]
    assert [payout["amount"] for payout in body["payouts"]] == ["82.50", "100.00"]


def test_a_report_without_rows(owner_browser, raw_folder):
    ended(validate(owner_browser, ready(owner_browser, report(SETTLEMENT, []))), "no_rows", raw_folder)


def test_too_many_statements(owner_browser, raw_folder, monkeypatch):
    monkeypatch.setattr(validation, "MAX_STATEMENTS", 1)
    rows = [FACTS, FACTS | {"settlement-id": "S-2"}, FACTS | {"settlement-id": "S-3"}]
    upload = ready(owner_browser, report(SETTLEMENT, rows))
    ended(validate(owner_browser, upload), "too_many_statements", raw_folder)


def test_only_the_first_quarantined_rows_are_sent(owner_browser, monkeypatch):
    monkeypatch.setattr(validation, "SHOWN", 2)
    monkeypatch.setattr(validation, "MAX_LABELS", 3)
    odd = [line("Order", "New", f"Label {number}", "1") for number in range(5)]
    body = validated(owner_browser, report(SETTLEMENT, [FACTS, *odd]))
    assert (body["rows"]["quarantined"], len(body["quarantined"]), len(body["unknown_labels"])) == (5, 2, 2)
    assert body["unknown_labels"][0] == {"label": None, "rows": 2, "amount": "2.00"}, "the rest is counted together"


@pytest.mark.parametrize(
    ("labels", "kind"),
    [
        (("order", "itemprice", "principal"), "sale"),
        (("refund", "itemprice", "principal"), "refund"),
        (("refund", "itemprice", "tax"), "vat"),
        (("order", "promotion", "principal"), "sale"),
        (("refund", "itemfees", "refundcommission"), "fee"),
        (("othertransaction", "othertransaction", "previousreserveamountbalance"), "reserve_released"),
        (("othertransaction", "othertransaction", "warehousedamage"), "adjustment"),
        (("servicefee", "costofadvertising", "transactiontotalamount"), "fee"),
        # Known words in the wrong place are not known
        (("order", "itemprice", "commission"), None),
        (("order", "itemfees", "principal"), None),
        (("order", "itemprice", "goodwill"), None),
        (("order", "itemwithheldtax", "marketplacefacilitatorvatprincipal"), None),
        (("chargebackrefund", "itemprice", "principal"), None),
        (("", "", ""), None),
    ],
)
def test_amazon_labels(labels, kind):
    assert amazon_line_type(*labels) == kind


# Amazon.ae orders


def test_orders(owner_browser):
    def order(status, **more):
        base = {"amazon-order-id": "404-1", "purchase-date": "2026-01-05T21:00:00+00:00", "order-status": status}
        return base | {"sku": "CUP", "quantity": "2", "currency": "AED", "item-price": "50.00"} | more

    rows = [
        order("Shipped", **{"item-tax": "2.38"}),
        order("Shipped - Delivered to Buyer"),
        order("Cancelled", quantity="0", **{"item-price": "", "currency": ""}),
        order("Pending"),
        order("Returning"),
        order("Shipped", quantity="0"),
        order("Shipped", currency="USD"),
        order("Shipped", sku=""),
    ]
    body = validated(owner_browser, report(ORDERS, rows))
    assert body["rows"]["ignored"] == {"cancelled": 1, "not_shipped": 1}
    assert body["orders"] == {
        "orders": 2,
        "quantity": 4,
        "item_price": "100.00",
        "vat": "2.38",
        "item_price_includes_vat": None,
    }
    assert [(row["row_number"], row["reason"], row["amount"]) for row in body["quarantined"]] == [
        (6, "unknown_line_type", "50.00"),
        (7, "unreadable_amount", "50.00"),
        (8, "unsupported_currency", None),
        (9, "unreadable_reference", "50.00"),
    ]
    assert body["statements"] == body["payouts"] == []


# Noon


def noon(kind, sales, commission, vat, total, **more):
    return {
        "Statement Date": "2026-01-31",
        "Order Nr": "NAE1",
        "Partner SKU": "CUP",
        "Transaction Type": kind,
        "Currency": "AED",
        "Gross Sales (AED)": sales,
        "Noon Commission (AED)": commission,
        "VAT on Fees 5% (AED)": vat,
        "Net Payable (AED)": total,
        "Payout ID": "P-1",
    } | more


@pytest.mark.parametrize("sign", ["", "-"])
def test_noon_with_either_sign_gives_the_same_figures(owner_browser, sign):
    """Noon does not say how it writes a deduction. The rows themselves prove it."""
    other = "-" if not sign else ""
    rows = [
        noon("Order", "100.00", f"{sign}10.00", f"{sign}0.50", "89.50"),
        noon("Return", "-40.00", f"{other}4.00", f"{other}0.20", "-35.80"),
    ]
    body = validated(owner_browser, report(NOON_STATEMENT, rows, ","), "noon")
    (statement,) = body["statements"]
    assert totals(statement) == {"sale": "100.00", "refund": "-40.00", "fee": "-6.00", "vat": "-0.30"}
    assert (statement["statement_ref"], statement["read_total"]) == ("P-1", "53.70")
    assert (statement["balance"], statement["stated_total"]) == ("not_possible", None), "never shown as passed"
    assert (statement["period_start"], body["rows"]["quarantined"]) == ("2026-01-31", 0)


@pytest.mark.parametrize(
    ("row", "reason", "amount"),
    [
        (noon("Order", "100.00", "-10.00", "", "89.99"), "amounts_do_not_add_up", "89.99"),
        (noon("Order", "100.00", "10.00", "", "90.00"), "amounts_do_not_add_up", "90.00"),  # the other sign
        (noon("Return", "40.00", "", "", "40.00"), "amounts_do_not_add_up", "40.00"),  # a refund that adds money
        (noon("Balance Transfer", "", "", "", "0"), "unknown_line_type", "0.00"),
        (noon("Payout", "", "", "", "-500.00"), "unknown_line_type", "-500.00"),
        (noon("Order", "100.00", "-10.00", "", "90.00", Currency="SAR"), "unsupported_currency", None),
        (noon("Order", "100.00", "x", "", "90.00"), "unreadable_amount", "90.00"),
        (noon("Order", "100.00", "", "", ""), "unreadable_amount", None),
        (noon("Order", "1", "", "", "1", **{"Payout ID": "P 1"}), "unreadable_reference", "1.00"),
    ],
)
def test_noon_rows_that_are_not_certain(owner_browser, row, reason, amount):
    good = noon("Order", "100.00", "-10.00", "-0.50", "89.50")
    body = validated(owner_browser, report(NOON_STATEMENT, [good, good, row], ","), "noon")
    (found,) = body["quarantined"]
    assert (found["row_number"], found["reason"], found["amount"]) == (4, reason, amount)
    assert totals(body["statements"][0]) == {"sale": "200.00", "fee": "-20.00", "vat": "-1.00"}


def test_payouts_among_noon_transactions_are_not_sales(owner_browser):
    def row(kind, sales="", fee="", other="", total="0", ref="R-1"):
        return {
            "Reference Nr": ref,
            "Transaction Date": "2026-01-10",
            "Transaction Type": kind,
            "Currency": "AED",
            "Net Proceeds": sales,
            "Referral Fee including VAT": fee,
            "Others including VAT": other,
            "Total": total,
        }

    rows = [
        row("Order", "100", "-10", total="90"),
        row("Statement Fee", other="-5", total="-5"),
        row("Payment", total="-85", ref="PAY-1"),
        row("Payment", total="-85", ref=""),
        row("Balance Transfer", other="85", total="85"),
    ]
    body = validated(owner_browser, report(NOON_NOTED, rows, ","), "noon")
    assert body["payouts"] == [{"payout_ref": "PAY-1", "paid_on": "2026-01-10", "amount": "-85.00"}]
    assert totals(body["statements"][0]) == {"sale": "100.00", "fee": "-10.00", "adjustment": "-5.00"}
    assert [r["reason"] for r in body["quarantined"]] == ["unreadable_reference", "unknown_line_type"]


def read(kind, *rows):
    return list(Reader(kind).read(lambda: iter(rows)))


def test_a_named_noon_fee():
    base = {"statement_ref": "1", "statement_date": "2026-01-31", "currency": "AED"}
    storage = base | {"fee_name": "Monthly Storage Fee", "other_amount": "-3.00", "net_amount": "-3.00"}
    vat = base | {"fee_name": "VAT Payable", "other_amount": "-0.15", "net_amount": "-0.15"}
    unknown = base | {"fee_name": "Moon tax", "other_amount": "-1", "net_amount": "-1"}
    first, second, third = read("noon_statement_detail", storage, vat, unknown)
    assert [(x.line_type, x.name, x.amount) for x in first.lines] == [("fee", "Monthly Storage Fee", D("-3"))]
    assert [x.line_type for x in second.lines] == ["vat"]
    assert (third.reason, third.name, third.lines) == ("unknown_line_type", "Moon tax", ())


def test_the_noon_payout_summary(owner_browser):
    def payout(ref, sales, returns, commission, net):
        return {
            "Payout ID": ref,
            "Payout Date": "2026-01-31",
            "Bank Account (IBAN)": "AE070331234567890123456",
            "Currency": "AED",
            "Total Sales (AED)": sales,
            "Total Returns (AED)": returns,
            "Total Commissions (AED)": commission,
            "Net Payout Amount (AED)": net,
        }

    rows = [payout("P-1", "1,000.00", "100", "150", "750.00"), payout("P-2", "1000", "0", "150", "840")]
    body = validated(owner_browser, report(NOON_PAYOUTS, rows, ";"), "noon")
    assert body["payouts"] == [{"payout_ref": "P-1", "paid_on": "2026-01-31", "amount": "750.00"}]
    assert (body["statements"], body["quarantined"][0]["reason"]) == ([], "amounts_do_not_add_up")
    assert "AE07" not in json.dumps(body)


def test_a_settlement_is_read_without_the_database():
    reader = Reader("amazon_ae_settlement_v2")
    row = {"statement_ref": "1", "amount": "5", "line_type": "Order", "amount_type": "ItemPrice"}
    outcomes = list(reader.read(lambda: iter([row | {"fee_name": "Principal", "posted_on": "2026-01-01"}])))
    assert outcomes[0].lines[0].amount == D(5)
    with pytest.raises(CannotValidate, match="unreadable_statement"):
        reader.amazon.check()


# The rows, as the locked-down process gives them


def rows_of(raw, file_type, *picks, tmp_path):
    path = tmp_path / "file"
    path.write_bytes(raw)
    with path.open("rb") as file, read_rows(file_type, file, list(picks), 20, allow_no_limits=True) as rows:
        return rows if isinstance(rows, str) else (list(rows), list(rows), rows.dates_from_1904)


def test_only_the_wanted_columns_leave_the_process(tmp_path):
    raw = b"banner\nid,name,amount\n1,Fatima,5\n\n2,,6\n,,\n,Omar,\n"
    once, twice, _ = rows_of(raw, "csv", Pick(sheet=0, header_row=2, columns=[3, 1]), tmp_path=tmp_path)
    assert once == twice == [(0, 3, ["5", "1"]), (0, 5, ["6", "2"]), (0, 7, [None, None])]


@pytest.mark.parametrize(
    "printed",
    [
        'ready\n[0,3,["1","2"]]\n',  # stopped early
        'ready\n[0,3,["1"]]\n{"problem":null,"dates_from_1904":false,"rows":1}\n',  # a cell too few
        'ready\n[0,1,["1","2"]]\n{"problem":null,"dates_from_1904":false,"rows":1}\n',  # the header
        'ready\n[1,3,["1","2"]]\n{"problem":null,"dates_from_1904":false,"rows":1}\n',  # another sheet
        'ready\n[0,3,["1",2]]\n{"problem":null,"dates_from_1904":false,"rows":1}\n',  # a real number
        'ready\n[0,3,["1","2"]]\n{"problem":null,"dates_from_1904":false,"rows":2}\n',  # a row is missing
        'ready\n[0,3,["1","2"]]\n{"problem":"oops","dates_from_1904":false,"rows":1}\n',
        "ready\nnot json\n",
    ],
)
def test_a_tampered_answer_is_not_used(tmp_path, monkeypatch, printed):
    worker = tmp_path / "worker.py"
    worker.write_text(f"import sys\nsys.stdin.buffer.read()\nsys.stdout.write({printed!r})\n")
    monkeypatch.setattr(inspection, "WORKER", worker)
    assert rows_of(b"a", "csv", Pick(sheet=0, header_row=2, columns=[1, 2]), tmp_path=tmp_path) in inspection.PROBLEMS


def excel_settlement(dates="") -> bytes:
    """Numbers as Excel stores them, a text from the shared list, and a report on the second sheet."""

    def cell(position, value):
        place = chr(ord("A") + position)
        if isinstance(value, float | int):
            return f'<c r="{place}{{0}}"><v>{value!r}</v></c>'
        return f'<c r="{place}{{0}}" t="inlineStr"><is><t>{value}</t></is></c>'

    rows = [FACTS | {"total-amount": 0.3}]
    rows += [LINES[0] | {"amount": amount, "posted-date": 46027} for amount in (0.1, 0.19999999999999998)]
    lines = [dict(enumerate(SETTLEMENT))]
    lines += [{SETTLEMENT.index(name): value for name, value in row.items()} for row in rows]
    body = "".join(
        f'<row r="{number}">'
        + "".join(cell(*item).replace("{0}", str(number)) for item in sorted(line.items()))
        + "</row>"
        for number, line in enumerate(lines, start=2)
    )
    files = parts({"Notes": "<row><c><v>1</v></c></row>", "Settlement": body})
    files["xl/workbook.xml"] = files["xl/workbook.xml"].replace("<sheets>", f"{dates}<sheets>")
    return pack(files)


def test_an_excel_settlement(owner_browser, tmp_path):
    raw = excel_settlement()
    (statement,) = validated(owner_browser, raw, file_type="xlsx")["statements"]
    assert (statement["read_total"], statement["difference"], statement["balance"]) == ("0.30", "0.00", "passed")
    pick = Pick(sheet=1, header_row=2, columns=[15, 7])
    rows, _, _ = rows_of(raw, "xlsx", pick, tmp_path=tmp_path)
    assert rows[1:] == [
        (1, 4, [Number("0.1"), "Order"]),
        (1, 5, [Number("0.19999999999999998"), "Order"]),
    ]
    *_, from_1904 = rows_of(excel_settlement('<workbookPr date1904="1"/>'), "xlsx", pick, tmp_path=tmp_path)
    assert from_1904 is True


# The step


def test_the_step_can_be_repeated_and_not_skipped(owner_browser):
    upload = inspected(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    refused(validate(owner_browser, upload), 409)
    identify(owner_browser, upload, add_account(owner_browser))
    refused(validate(owner_browser, upload), 409)
    map_columns(owner_browser, upload)
    first = validate(owner_browser, upload).json()
    again = validate(owner_browser, upload).json()
    assert again == first
    refused(map_columns(owner_browser, upload), 409)
    cancel(owner_browser, upload)
    refused(validate(owner_browser, upload), 409)


def test_who_may_validate(owner_browser, join, browser, new_organization):
    upload = ready(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    new_organization("Other shop", "stranger@example.com")
    stranger = browser()
    stranger.sign_in("stranger@example.com")
    refused(validate(join("viewer"), upload), 403, "view this but not change")
    refused(validate(stranger, upload), 404, "upload was not found")
    refused(validate(owner_browser, uuid.uuid4()), 404)
    assert get(owner_browser, upload)["state"] == "mapped"
    assert validate(join("accountant"), upload).json()["upload"]["state"] == "validated"
