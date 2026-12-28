"""VAT is what the report says. Only a fee that says "including VAT" is split at a rate, and all else stays unknown."""

from decimal import Decimal as D

import pytest
from app.reports import REPORTS
from app.vat import NOT_A_SUPPLY, UNKNOWN, Vat, VatReader, all_net, all_vat, split
from test_identification import NOON_NOTED, NOON_STATEMENT
from test_importing import FILE, saved
from test_validation import noon, report

pytestmark = pytest.mark.usefixtures("held_as_before")

SETTLEMENT = "amazon_ae_settlement_v2"


def row(*lines, order="A-1", statement="S-1"):
    return {
        "statement": statement,
        "order_ref": order,
        "lines": [[kind, amount, name, bool(more)] for kind, amount, name, *more in lines],
    }


def read(kind, *rows):
    reader = VatReader(kind)
    if reader.must_look:
        for one in rows:
            reader.look(one)
    return [found for one in rows for found in reader.read(one)]


# Splitting


@pytest.mark.parametrize(
    ("gross", "net", "vat"),
    [
        ("105.00", "100.00", "5.00"),
        ("-10.50", "-10.00", "-0.50"),
        ("10.00", "9.52", "0.48"),
        ("0.01", "0.01", "0.00"),
        ("0.10", "0.10", "0.00"),
        ("0.11", "0.10", "0.01"),
        ("1.0605", "1.01", "0.0505"),  # 1.01 exactly, and the fourth decimal of the report is kept
        ("99999999999999.9999", "95238095238095.24", "4761904761904.7599"),
    ],
)
def test_a_split_always_adds_up(gross, net, vat):
    found = split(D(gross))
    assert (found.ex_vat, found.vat) == (D(net), D(vat))
    assert found.ex_vat + found.vat == D(gross)
    assert (found.treatment, found.rate, found.source) == ("standard", D("0.05"), "derived")


def test_a_float_is_refused():
    with pytest.raises(Exception, match="FloatOperation|unsupported|Decimal"):
        split(10.5)


# Amazon prints the VAT of an order on lines of its own


def test_vat_on_a_line_of_its_own_proves_that_the_price_is_net():
    tax = row(("vat", "5.00", "Tax"))
    price = row(("sale", "100.00", "Principal"))
    assert read(SETTLEMENT, tax, price) == [all_vat(D(5)), all_net(D(100))]
    assert read(SETTLEMENT, price, tax) == [all_net(D(100)), all_vat(D(5))], "the order of the rows does not matter"


@pytest.mark.parametrize(
    "others",
    [
        [],
        [row(("vat", "0.00", "Tax"))],
        [row(("vat", "5.00", "Tax"), order="A-2")],
        [row(("vat", "5.00", "Tax"), statement="S-2")],
        [row(("vat", "5.00", "Shipping Tax"))],
        [row(("vat", "-5.00", "Tax"))],  # belongs to a refund
        [row(("vat", "4.76", "Tax"))],  # the VAT inside 100, printed for information
        [row(("vat", "5.02", "Tax"))],
        [row(("vat", "15.00", "Tax"))],
    ],
)
def test_a_price_without_fitting_vat_stays_unknown(others):
    assert read(SETTLEMENT, row(("sale", "100.00", "Principal")), *others)[0] == UNKNOWN


def test_a_printed_zero_proves_nothing_about_a_small_price():
    assert read(SETTLEMENT, row(("sale", "0.05", "Principal")), row(("vat", "0.00", "Tax")))[0] == UNKNOWN


def test_a_row_without_an_order_stays_unknown():
    rows = [row(("sale", "100.00", "Principal"), order=None), row(("vat", "5.00", "Tax"), order=None)]
    assert read(SETTLEMENT, *rows) == [UNKNOWN, all_vat(D(5))]


def test_each_printed_vat_amount_may_be_rounded():
    price = row(("sale", "0.30", "Principal"))
    tax = row(("vat", "0.02", "Tax"))
    assert read(SETTLEMENT, price, tax)[0] == all_net(D("0.30"))
    assert read(SETTLEMENT, price, price, price, tax, tax, tax)[0] == all_net(D("0.30"))
    assert read(SETTLEMENT, row(("sale", "0.90", "Principal")), row(("vat", "0.06", "Tax")))[0] == UNKNOWN


def test_a_refund_and_its_order_are_judged_apart():
    rows = [
        row(("sale", "100.00", "Principal")),
        row(("vat", "5.00", "Tax")),
        row(("refund", "-40.00", "Principal")),
    ]
    assert read(SETTLEMENT, *rows)[2] == UNKNOWN
    assert read(SETTLEMENT, *rows, row(("vat", "-2.00", "Tax")))[2] == all_net(D(-40))


def test_a_discount_is_net_only_if_the_vat_was_lowered_too():
    price, discount = row(("sale", "100.00", "Principal")), row(("sale", "-20.00", "Principal"))
    assert read(SETTLEMENT, price, discount, row(("vat", "4.00", "Tax")))[:2] == [all_net(D(100)), all_net(D(-20))]
    assert read(SETTLEMENT, price, discount, row(("vat", "5.00", "Tax")))[:2] == [all_net(D(100)), UNKNOWN]
    assert read(SETTLEMENT, price, discount, row(("vat", "4.50", "Tax")))[:2] == [UNKNOWN, UNKNOWN]


def test_other_amazon_lines():
    rows = row(("fee", "-15.00", "Commission"), ("reserve_held", "-7.50", "x"), ("adjustment", "3.00", "y"))
    assert read(SETTLEMENT, rows) == [UNKNOWN, NOT_A_SUPPLY, UNKNOWN]


# Noon


def test_noon_fees_that_include_vat_are_split():
    assert read("noon_transactions", row(("sale", "100", "Net proceeds"), ("fee", "-10.50", "Fee", True))) == [
        UNKNOWN,
        split(D("-10.50")),
    ]
    assert read("noon_transactions", row(("fee", "-10.50", "Referral fee"))) == [UNKNOWN]
    assert read("noon_transactions", row(("adjustment", "-10.50", "Other", True))) == [UNKNOWN]


def test_noon_documents_that_the_fees_of_its_statement_are_net():
    assert read("noon_statement_detail", row(("fee", "-10.00", "x")), row(("vat", "-0.50", "VAT Payable"))) == [
        all_net(D(-10)),
        all_vat(D("-0.50")),
    ]


@pytest.mark.parametrize(("vat", "is_net"), [("-0.75", True), ("-0.76", True), ("-0.77", False), ("0.75", False)])
def test_the_vat_column_of_a_noon_row_has_to_fit_its_fees(vat, is_net):
    fees = [("fee", "-10.00", "a"), ("fee", "-5.00", "b")]
    found = read("noon_statement_report", row(("sale", "100", "s"), *fees, ("vat", vat, "v")))
    assert found[0] == UNKNOWN
    assert found[1:3] == ([all_net(D(-10)), all_net(D(-5))] if is_net else [UNKNOWN, UNKNOWN])
    assert read("noon_statement_report", row(*fees)) == [UNKNOWN, UNKNOWN]


def test_unknown_vat_has_no_amounts():
    assert UNKNOWN == Vat("unknown", None, None, None, None)
    assert all(VatReader(kind).must_look == (kind == SETTLEMENT) for kind in REPORTS)


# From the file to the database

COLUMNS = "line_type, amount_inc_vat, amount_ex_vat, vat_amount, vat_rate, vat_treatment, vat_source"


def lines_of(owner, upload):
    return owner.execute(
        f"""select {COLUMNS} from app.statement_lines l join app.upload_files f on f.id = l.upload_file_id
            where f.upload_batch_id = %s order by row_number, component""",
        [upload],
    ).fetchall()


def test_the_vat_of_a_settlement_is_saved(owner_browser, owner):
    upload, _ = saved(owner_browser, FILE)
    assert lines_of(owner, upload) == [
        ("sale", D(100), D(100), D(0), D("0.05"), "standard", "statement"),
        ("vat", D(5), D(0), D(5), None, "standard", "statement"),
        ("fee", D(-15), None, None, None, "unknown", None),
        ("reserve_held", D("-7.5"), None, None, None, "out_of_scope", None),
    ]


def test_the_vat_of_noon_reports_is_saved(owner_browser, owner):
    statement = report(NOON_STATEMENT, [noon("Order", "100.00", "-10.00", "-0.50", "89.50")], ",")
    upload, _ = saved(owner_browser, statement, "noon")
    assert [line[2:4] for line in lines_of(owner, upload)] == [(None, None), (D(-10), D(0)), (D(0), D("-0.50"))]
    export = dict.fromkeys(NOON_NOTED, "") | {
        "Reference Nr": "R-1",
        "Order Nr": "NAE1",
        "Transaction Date": "2026-01-05",
        "Transaction Type": "Order",
        "Currency": "AED",
        "Net Proceeds": "100",
        "Referral Fee including VAT": "-10",
        "Total": "90",
    }
    upload, _ = saved(owner_browser, report(NOON_NOTED, [export], ","), "noon")
    assert lines_of(owner, upload)[1] == ("fee", D(-10), D("-9.52"), D("-0.48"), D("0.05"), "standard", "derived")
