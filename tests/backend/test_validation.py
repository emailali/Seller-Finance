"""Validate: what each row is, planted errors, and the endpoint. All data is invented."""

import json
import uuid
from decimal import Decimal as D

import pytest
from app import inspection, validation
from app.inspection import Number, Pick, read_rows
from app.lines import Currency, Layout, Reader, Record, amazon_line_type, key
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


def ready(person, content, marketplace="amazon_ae", file_type="csv", **answers):
    files = content if isinstance(content, list) else [content]
    accounts = person.get("/v1/marketplace-accounts").json()
    account = next((a["id"] for a in accounts if a["marketplace"] == marketplace), None)
    upload = inspected(person, *files, file_type=file_type)
    response = identify(person, upload, account or add_account(person, marketplace), **answers)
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
    assert rows["read"] == rows["converted"] + sum(rows["ignored"].values()) + rows["held_for_review"]
    return body


def totals(statement) -> dict:
    return {total["line_type"]: total["amount"] for total in statement["totals"]}


def test_a_settlement_that_balances(owner_browser, raw_folder):
    body = validated(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    assert body["rows"] == {"read": 5, "converted": 4, "ignored": {"statement_header": 1}, "held_for_review": 0}
    (statement,) = body["converted"]["statements"]
    assert totals(statement) == {"sale": "100.00", "vat": "5.00", "fee": "-15.00", "reserve_held": "-7.50"}
    assert {name: value for name, value in statement.items() if name != "totals"} == {
        "statement_ref": "S-1",
        "period_start": "2026-01-01",
        "period_end": "2026-01-14",
        "period_is_from_rows": False,
        "rows_without_date": 0,
        "unclear": [],
        "held_amount": "0.00",
        "read_total": "82.50",
        "stated_total": "82.50",
        "difference": "0.00",
        "balance": "passed",
    }
    assert body["converted"]["payouts"] == [{"payout_ref": "S-1", "paid_on": "2026-01-16", "amount": "82.50"}]
    assert (body["converted"]["orders"], body["held_for_review"]["items"], body["problems"]) == (None, [], {})
    assert len(stored(raw_folder)) == 1, "Process still needs the file"


def test_nothing_is_stored(owner_browser, owner):
    secret = line("Order", "ItemPrice", "Mystery", "1.00", promotion_id="Fatima Example")
    body = validated(owner_browser, report(SETTLEMENT, [FACTS, *LINES, secret]))
    assert "Fatima" not in json.dumps(body)
    upload = body["upload"]["id"]
    for table in ("statements", "statement_lines", "payouts", "order_lines", "quarantined_lines"):
        query = sql.SQL("select count(*) from app.{} t where t::text like %s").format(sql.Identifier(table))
        assert owner.execute(query, [f"%{upload}%"]).fetchone() == (0,), table


def test_an_unknown_label_is_a_line_of_its_own_and_in_no_other_total(owner_browser):
    odd = line("Order", "ItemPrice", "Eid Surprise", "3.25")
    rows = [FACTS | {"total-amount": "89.00"}, *LINES, odd, odd]
    body = validated(owner_browser, report(SETTLEMENT, rows))
    name = "Order / ItemPrice / Eid Surprise"
    assert body["converted"]["unmapped_labels"] == [{"label": name, "rows": 2, "amount": "6.50"}]
    (statement,) = body["converted"]["statements"]
    found = totals(statement)
    assert found.pop("unmapped") == "6.50" and sum(map(D, found.values())) == D("82.50")
    assert (statement["held_amount"], statement["read_total"]) == ("0.00", "89.00")
    assert (statement["balance"], body["held_for_review"]["rows"]) == ("passed", 0)


@pytest.mark.parametrize(
    ("change", "reason", "difference"),
    [
        ({"amount": "about 100"}, "unreadable_amount", "-100.00"),
        ({"amount": ""}, "unreadable_amount", "-100.00"),
        ({"amount": "#REF!"}, "unreadable_amount", "-100.00"),
    ],
)
def test_a_planted_error_is_held(owner_browser, change, reason, difference):
    body = validated(owner_browser, report(SETTLEMENT, [FACTS, LINES[0] | change, *LINES[1:]]))
    (row,) = body["held_for_review"]["items"]
    assert (row["reason"], row["row_number"], row["detail"]) == (reason, 3, validation.REASONS[reason])
    assert (row["action"], row["sheet_number"]) == ("adjust", 1)
    statement = next(s for s in body["converted"]["statements"] if s["statement_ref"])
    assert statement["difference"] == difference
    assert statement["balance"] == ("passed" if difference == "0.00" else "failed")


@pytest.mark.parametrize(
    "change",
    [
        {"posted-date": "05/01/2026"},
        {"posted-date": "sometime"},
        {"order-id": "Fatima Example"},
        {"order-id": "Villa 7 Fatima"},
        {"order-id": ""},
        {"sku": ""},
        {"amount": "AED 100.00"},
        {"amount": "100,00"},
        {"amount": "100.00 CR"},
    ],
)
def test_a_detail_that_is_missing_or_strange_holds_nothing(owner_browser, change):
    body = validated(owner_browser, report(SETTLEMENT, [FACTS, LINES[0] | change, *LINES[1:]]))
    assert (body["rows"]["converted"], body["held_for_review"]["rows"]) == (4, 0)
    assert "Fatima" not in json.dumps(body)
    (statement,) = body["converted"]["statements"]
    assert (statement["balance"], statement["difference"]) == ("passed", "0.00")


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
    (statement,) = validated(owner_browser, report(SETTLEMENT, [FACTS, *rows]))["converted"]["statements"]
    assert (statement["balance"], statement["difference"]) == ("failed", difference)


@pytest.mark.parametrize(
    ("facts", "reason", "unclear"),
    [
        ([{"total-amount": "about 82"}], "unreadable_amount", ["total"]),
        ([{}, {"total-amount": "82.51"}], "conflicting_statement_facts", ["total"]),
        ([{"settlement-start-date": "soon"}], None, ["period_start"]),
        ([{}, {"settlement-end-date": "2026-01-15"}], None, ["period_end"]),
        ([{"total-amount": ""}], None, []),
        ([{"settlement-start-date": "", "settlement-end-date": ""}], None, []),
    ],
)
def test_unclear_facts_are_held_and_the_lines_are_still_converted(owner_browser, facts, reason, unclear):
    body = validated(owner_browser, report(SETTLEMENT, [*(FACTS | change for change in facts), *LINES]))
    assert body["rows"]["converted"] == 4
    assert {row["reason"] for row in body["held_for_review"]["items"]} == ({reason} if reason else set())
    (statement,) = body["converted"]["statements"]
    assert statement["unclear"] == unclear
    if statement["stated_total"] is None:
        assert (statement["balance"], statement["difference"]) == ("not_possible", None)
        assert body["converted"]["payouts"] == [], "a total that is not clear is no payout"
    else:
        assert statement["balance"] == "passed"
        assert statement["period_is_from_rows"] is True
        assert (statement["period_start"], statement["period_end"]) == ("2026-01-05", "2026-01-05")


def test_a_settlement_in_another_currency_is_held_as_a_whole(owner_browser):
    dollars = report(SETTLEMENT, [FACTS | {"currency": "USD"}, *LINES])
    dirhams = report(SETTLEMENT, [FACTS | {"settlement-id": "S-2", "total-amount": ""}])
    body = validated(owner_browser, [dollars, dirhams], currency="AED")
    assert (body["rows"]["converted"], body["rows"]["held_for_review"]) == (0, 5)
    (reason,) = body["held_for_review"]["reasons"]
    assert (reason["reason"], reason["amount"]) == ("unsupported_currency", "0.00"), "dollars are not added up as AED"
    assert (body["converted"]["totals"], body["converted"]["payouts"]) == ([], [])


def test_repeated_facts_and_several_settlements_and_files(owner_browser):
    second = [FACTS | {"settlement-id": "S-2", "total-amount": "100"}, LINES[0] | {"settlement-id": "S-2"}]
    files = [
        report(SETTLEMENT, [FACTS, FACTS, *LINES[:2], *second]),
        report(SETTLEMENT, [FACTS | row for row in LINES[2:]]),  # the rest of S-1, with its facts on each row
    ]
    body = validated(owner_browser, files)
    assert [(s["statement_ref"], s["balance"]) for s in body["converted"]["statements"]] == [
        ("S-1", "passed"),
        ("S-2", "passed"),
    ]
    assert [payout["amount"] for payout in body["converted"]["payouts"]] == ["82.50", "100.00"]


def test_a_report_without_rows(owner_browser, raw_folder):
    ended(validate(owner_browser, ready(owner_browser, report(SETTLEMENT, []))), "no_rows", raw_folder)


def test_an_empty_report_does_not_stop_the_other_file(owner_browser):
    body = validated(owner_browser, [report(SETTLEMENT, []), report(SETTLEMENT, [FACTS, *LINES])])
    assert (body["problems"], body["rows"]["converted"]) == ({}, 4)


def test_too_many_statements(owner_browser, raw_folder, monkeypatch):
    monkeypatch.setattr(validation, "MAX_STATEMENTS", 1)
    rows = [FACTS, FACTS | {"settlement-id": "S-2"}, FACTS | {"settlement-id": "S-3"}]
    upload = ready(owner_browser, report(SETTLEMENT, rows))
    ended(validate(owner_browser, upload), "too_many_statements", raw_folder)


def test_only_the_first_quarantined_rows_are_sent(owner_browser, monkeypatch):
    monkeypatch.setattr(validation, "SHOWN", 2)
    odd = [line("Order", "New", "Label", "one") for number in range(5)]
    body = validated(owner_browser, report(SETTLEMENT, [FACTS, *odd]))
    assert (body["rows"]["held_for_review"], len(body["held_for_review"]["items"])) == (5, 2)


@pytest.mark.parametrize(
    ("labels", "kind"),
    [
        (("order", "itemprice", "principal"), "sale"),
        (("refund", "itemprice", "principal"), "refund"),
        (("refund", "itemprice", "tax"), "vat"),
        (("order", "promotion", "principal"), "sale"),
        (("refund", "itemfees", "refundcommission"), "fee"),
        (("other-transaction", "other-transaction", "Previous Reserve Amount Balance"), "reserve_released"),
        (("othertransaction", "othertransaction", "warehousedamage"), "adjustment"),
        (("servicefee", "costofadvertising", "transactiontotalamount"), "fee"),
        # Known words in the wrong place are not known
        (("order", "itemprice", "commission"), None),
        (("order", "itemfees", "principal"), None),
        (("order", "itemprice", "goodwill"), None),
        (("order", "itemwithheldtax", "marketplacefacilitatorvatprincipal"), "vat"),
        (("order", "itemfees", "marketplacefacilitatorvatprincipal"), None),
        (("chargebackrefund", "itemprice", "principal"), None),
        (("", "", ""), None),
    ],
)
def test_amazon_labels(labels, kind):
    assert amazon_line_type(*map(key, labels)) == kind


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
    body = validated(owner_browser, report(ORDERS, rows), currency="AED")
    assert body["rows"]["ignored"] == {"cancelled": 1, "not_shipped": 1}
    assert body["converted"]["orders"] == {
        "orders": 4,
        "quantity": 8,
        "item_price": "200.00",
        "without_price": 0,
        "discount": None,
        "vat": "2.38",
        "item_price_includes_vat": None,
    }
    assert [(row["row_number"], row["reason"], row["amount"]) for row in body["held_for_review"]["items"]] == [
        (7, "unreadable_amount", "50.00"),  # shipped, but no units: the row contradicts itself
        (8, "unsupported_currency", None),
    ]
    assert body["converted"]["statements"] == body["converted"]["payouts"] == []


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
    (statement,) = body["converted"]["statements"]
    assert totals(statement) == {"sale": "100.00", "refund": "-40.00", "fee": "-6.00", "vat": "-0.30"}
    assert (statement["statement_ref"], statement["read_total"]) == ("P-1", "53.70")
    assert (statement["balance"], statement["stated_total"]) == ("not_possible", None), "never shown as passed"
    assert (statement["period_start"], body["rows"]["held_for_review"]) == ("2026-01-31", 0)


@pytest.mark.parametrize(
    ("row", "reason", "amount"),
    [
        (noon("Order", "100.00", "-10.00", "", "89.90"), "amounts_do_not_add_up", "89.90"),
        (noon("Return", "40.00", "", "", "40.00"), "conflicting_signs", "40.00"),  # a refund that adds money
        (noon("Order", "100.00", "-10.00", "", "90.00", Currency="SAR"), "unsupported_currency", None),
        (noon("Order", "100.00", "x", "", "90.00"), "unreadable_amount", "90.00"),
        (noon("Order", "100.00", "", "", ""), "unreadable_amount", None),
    ],
)
def test_noon_rows_that_are_not_certain(owner_browser, row, reason, amount):
    good = noon("Order", "100.00", "-10.00", "-0.50", "89.50")
    body = validated(owner_browser, report(NOON_STATEMENT, [good, good, row], ","), "noon", currency="AED")
    (found,) = body["held_for_review"]["items"]
    assert (found["row_number"], found["reason"], found["amount"]) == (4, reason, amount)
    assert totals(body["converted"]["statements"][0]) == {"sale": "200.00", "fee": "-20.00", "vat": "-1.00"}


@pytest.mark.parametrize(
    ("row", "added"),
    [
        (noon("Order", "100.00", "10.00", "", "90.00"), {"sale": "300.00", "fee": "-30.00"}),  # the other sign
        (noon("Order", "100.00", "-10.00", "", "89.99"), {"sale": "300.00", "fee": "-30.00", "adjustment": "-0.01"}),
        (noon("Balance Transfer", "", "", "", "0"), {"unmapped": "0.00"}),
        (noon("Payout", "", "", "", "-500.00"), {"unmapped": "-500.00"}),
        (noon("Goodwill", "", "-3.00", "", "-3.00"), {"unmapped": "-3.00"}),
        (noon("", "100.00", "-10.00", "", "90.00"), {"sale": "300.00", "fee": "-30.00"}),
    ],
)
def test_what_the_app_does_not_know_holds_no_noon_row(owner_browser, row, added):
    good = noon("Order", "100.00", "-10.00", "-0.50", "89.50")
    body = validated(owner_browser, report(NOON_STATEMENT, [good, good, row], ","), "noon")
    assert body["held_for_review"]["rows"] == 0
    (statement,) = body["converted"]["statements"]
    assert totals(statement) == {"sale": "200.00", "fee": "-20.00", "vat": "-1.00"} | added
    assert D(statement["read_total"]) == D("179.00") + D(row["Net Payable (AED)"])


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
    assert [(p["payout_ref"], p["amount"]) for p in body["converted"]["payouts"]] == [
        ("PAY-1", "-85.00"),
        ("no-number-20260110", "-85.00"),
    ]
    assert totals(body["converted"]["statements"][0]) == {
        "sale": "100.00",
        "fee": "-10.00",
        "adjustment": "-5.00",
        "unmapped": "85.00",
    }
    assert body["held_for_review"]["rows"] == 0


def read(kind, *rows):
    return list(Reader(kind, currency=Currency("AED")).read(lambda: map(Record, rows)))


def test_a_named_noon_fee():
    base = {"statement_ref": "1", "statement_date": "2026-01-31", "currency": "AED"}
    storage = base | {"fee_name": "Monthly Storage Fee", "other_amount": "-3.00", "net_amount": "-3.00"}
    vat = base | {"fee_name": "VAT Payable", "other_amount": "-0.15", "net_amount": "-0.15"}
    unknown = base | {"fee_name": "Moon tax", "other_amount": "-1", "net_amount": "-1"}
    first, second, third = read("noon_statement_detail", storage, vat, unknown)
    assert [(x.line_type, x.name, x.amount) for x in first.lines] == [("fee", "Monthly Storage Fee", D("-3"))]
    assert [x.line_type for x in second.lines] == ["vat"]
    assert [(x.line_type, x.name, x.amount) for x in third.lines] == [("unmapped", "Moon tax", D("-1"))]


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
    assert body["converted"]["payouts"] == [{"payout_ref": "P-1", "paid_on": "2026-01-31", "amount": "750.00"}]
    assert (body["converted"]["statements"], body["held_for_review"]["items"][0]["reason"]) == (
        [],
        "amounts_do_not_add_up",
    )
    assert "AE07" not in json.dumps(body)


def test_the_facts_can_stand_on_the_last_row():
    line = {"statement_ref": "1", "amount": "5", "line_type": "Order", "amount_type": "ItemPrice"}
    line |= {"fee_name": "Principal", "posted_on": "2026-01-01"}
    first, second = read("amazon_ae_settlement_v2", line, {"statement_ref": "1", "currency": "AED"})
    assert (first.lines[0].amount, second.ignored) == (D(5), "statement_header")


# Two columns for one thing


def test_a_fee_with_and_without_vat(owner_browser):
    """Rows in which only one of the two is filled are clear. The others are held with both names."""
    headers = [*NOON_NOTED, "Referral Fee"]

    def row(with_vat, without, total):
        shared = {"Reference Nr": "R", "Transaction Date": "2026-01-10", "Transaction Type": "Order", "Currency": "AED"}
        fees = {"Referral Fee including VAT": with_vat, "Referral Fee": without}
        return shared | fees | {"Net Proceeds": "100", "Total": total}

    rows = [row("-10.50", "", "89.50"), row("", "-10", "90"), row("-11.50", "-10", "88.50"), row("0", "0.00", "100")]
    body = validated(owner_browser, report(headers, rows, ","), "noon")
    assert (body["rows"]["converted"], body["rows"]["held_for_review"]) == (3, 1)
    (held,) = body["held_for_review"]["items"]
    assert (held["row_number"], held["reason"], held["amount"]) == (4, "conflicting_columns", "88.50")
    assert held["label"] == "referral-fee-including-vat / referral-fee"
    assert body["converted"]["totals"] == [
        {"line_type": "fee", "lines": 2, "amount": "-20.50"},
        {"line_type": "sale", "lines": 3, "amount": "300.00"},
    ]


def test_the_name_of_a_fee_says_that_vat_is_in_it():
    layout = Layout([("referral-fee", "fee_referral"), ("referral-fee-including-vat", "fee_referral")])
    assert layout.record(["", "-1"]).including_vat == {"fee_referral"}
    assert layout.record(["-1", ""]).including_vat == set()
    assert layout.record(["-1", "-1.00"]).conflicts == {}
    assert layout.record(["-1", "-1.05"]).conflicts == layout.record(["-28.5", "-29.93"]).conflicts == {}
    assert layout.record(["-1", "-1.06"]).conflicts == {"fee_referral": "referral-fee / referral-fee-including-vat"}


# Dates with slashes


@pytest.mark.parametrize(
    ("other", "read_as"),
    [("31/01/2026", "2026-02-01"), ("01/31/2026", "2026-01-02"), ("02/02/2026", "2026-02-01")],
)
def test_slashes_are_read_if_the_file_proves_their_order(owner_browser, other, read_as):
    rows = [noon("Order", "1", "", "", "1", **{"Statement Date": day}) for day in ("01/02/2026", other)]
    body = validated(owner_browser, report(NOON_STATEMENT, rows, ","), "noon")
    held = body["held_for_review"]["items"]
    assert held == []
    (statement,) = body["converted"]["statements"]
    assert read_as in (statement["period_start"], statement["period_end"])
    # The person is told if the file itself proves nothing
    assert [note["code"] for note in body["file_notes"]] == (["day_first"] if other == "02/02/2026" else [])


def test_two_orders_of_slashes_in_one_file_are_read_as_in_the_uae(owner_browser):
    days = ("31/01/2026", "01/31/2026", "01/02/2026")
    rows = [noon("Order", "1", "", "", "1", **{"Statement Date": day}) for day in days]
    body = validated(owner_browser, report(NOON_STATEMENT, rows, ","), "noon")
    (statement,) = body["converted"]["statements"]
    assert (statement["period_start"], statement["period_end"]) == ("2026-01-31", "2026-02-01")
    assert [note["code"] for note in body["file_notes"]] == ["day_first"]


def test_as_many_rows_with_one_sign_as_with_the_other():
    base = {"statement_date": "2026-01-01", "currency": "AED", "line_type": "Order", "sale_amount": "10"}
    rows = [base | {"fee_referral": fee, "net_amount": "9"} for fee in ("1", "-1")] + [base | {"net_amount": "10"}]
    assert [row.reason for row in read("noon_statement_report", *rows)] == [None] * 3


# Labels, headers and products that are written a little differently


@pytest.mark.parametrize(
    "labels",
    [
        ("ORDER", "Item Fees", "FBA per unit fulfilment fees"),
        ("Order", "ItemFees", "FBAPerUnitFulfillmentFee"),
        ("order", "item_fees", "Commissions"),
    ],
)
def test_a_known_label_with_another_spelling(owner_browser, labels):
    body = validated(owner_browser, report(SETTLEMENT, [FACTS, line(*labels, "-1.00")]))
    assert body["converted"]["totals"] == [{"line_type": "fee", "lines": 1, "amount": "-1.00"}]


@pytest.mark.parametrize("label", ["FBA Per Unit Fulfillment Fee Adjustment", "Commision", "Principal 2", "عمولة"])
def test_a_similar_label_is_not_the_same(owner_browser, label):
    body = validated(owner_browser, report(SETTLEMENT, [FACTS, line("Order", "ItemFees", label, "-1.00")]))
    assert body["converted"]["totals"] == [{"line_type": "unmapped", "lines": 1, "amount": "-1.00"}]
    assert body["converted"]["unmapped_labels"][0]["label"] == f"Order / ItemFees / {label}"


def test_a_strange_product_never_breaks_an_upload(owner_browser):
    products = ["x" * 5000, "كوب أحمر", "=cmd()", "a/b\\c", "MUG@HOME", "someone@example.com", "", "🫖"]
    rows = [line("Order", "ItemPrice", "Principal", "1.00", sku=product) for product in products]
    assert validated(owner_browser, report(SETTLEMENT, [FACTS, *rows]))["rows"]["converted"] == len(products)


def test_the_open_checks_are_shown_with_every_result(owner_browser):
    body = validated(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    assert [check["code"] for check in body["to_check_on_a_live_export"]] == [
        "date_format",
        "amazon_labels",
        "amazon_fee_vat",
    ]
    codes = {code for code, _, _ in validation.TO_CHECK}
    assert codes == {
        "noon_fee_sign",
        "noon_partner_sku_header",
        "amazon_item_price_vat",
        "date_format",
        "amazon_labels",
        "noon_sales_vat",
        "amazon_fee_vat",
        "noon_orders_layout",
        "amazon_side_layouts",
        "noon_account_layouts",
        "noon_partial_refunds",
    }


_HEADERS_16 = (
    "settlement-id,settlement-start-date,settlement-end-date,deposit-date,transaction-type,amount-type,"
    "amount-description,order-id,sku,marketplace-name,fulfillment-id,quantity-purchased,amount,currency,posted-date,notes"
)
_START = "994810221,2026-12-01,2026-12-14,2026-12-16,Order"
_ORDER = "403-8821901-1122334,UAE-TSHIRT-BLK-M,Amazon.ae,AFN,2"
DEMO = f"""{_HEADERS_16}
{_START},ItemPrice,Principal,{_ORDER},190.0,AED,,
{_START},ItemFees,Commission,{_ORDER},-28.5,AED,,
{_START},ItemFees,FBAPerUnitFulfillmentFee,{_ORDER},-24.0,AED,,
""".encode()


def in_quotes(raw: bytes) -> bytes:
    header, *rows = raw.splitlines()
    return b"\n".join([header, *(b'"' + row.replace(b'"', b'""') + b'"' for row in rows)])


@pytest.mark.parametrize("raw", [DEMO, in_quotes(DEMO), b"\xef\xbb\xbf" + DEMO.replace(b"\n", b"\r\n")])
def test_the_16_column_settlement_without_dates_and_total(owner_browser, raw):
    """The product owner's file of 2026-12-24, of which every row was held."""
    body = validated(owner_browser, raw)
    assert (body["rows"]["converted"], body["rows"]["held_for_review"]) == (3, 0)
    (statement,) = body["converted"]["statements"]
    assert totals(statement) == {"sale": "190.00", "fee": "-52.50"}
    assert (statement["statement_ref"], statement["rows_without_date"]) == ("994810221", 3)
    assert (statement["period_start"], statement["period_end"]) == ("2026-12-01", "2026-12-14")
    assert (statement["read_total"], statement["balance"]) == ("137.50", "not_possible")


def test_a_row_without_a_date_needs_the_period_of_its_settlement(owner_browser):
    dateless = [LINES[0] | {"posted-date": ""}, *LINES[1:]]
    body = validated(owner_browser, report(SETTLEMENT, [FACTS, *dateless]))
    assert (body["rows"]["held_for_review"], body["converted"]["statements"][0]["rows_without_date"]) == (0, 1)
    body = validated(owner_browser, report(SETTLEMENT, [FACTS | {"settlement-end-date": ""}, *dateless]))
    assert (body["rows"]["held_for_review"], body["converted"]["statements"][0]["rows_without_date"]) == (0, 1)


@pytest.mark.parametrize("printed", ["2026/01", "'11223344556", "11223344556.0", "SET #1"])
def test_a_settlement_with_an_unusual_number_is_converted(owner_browser, printed):
    rows = [row | {"settlement-id": printed} for row in (FACTS, *LINES)]
    body = validated(owner_browser, report(SETTLEMENT, rows))
    assert body["held_for_review"]["rows"] == 0
    assert body["rows"]["converted"] == len(LINES)
    assert [s["balance"] for s in body["converted"]["statements"]] == ["passed"]


@pytest.mark.parametrize("printed", ["", "1.12233E+10"])
def test_a_settlement_without_a_usable_number_is_still_converted(owner_browser, printed):
    rows = [row | {"settlement-id": printed} for row in (FACTS, *LINES)]
    body = validated(owner_browser, report(SETTLEMENT, rows))
    assert (body["rows"]["converted"], body["held_for_review"]["rows"]) == (4, 0)
    assert [(s["statement_ref"], s["balance"]) for s in body["converted"]["statements"]] == [(None, "passed")]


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
    (statement,) = validated(owner_browser, raw, file_type="xlsx")["converted"]["statements"]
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
