"""How one cell is read. A wrong guess here would be a wrong figure everywhere."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from app.cells import (
    OtherCurrency,
    Unreadable,
    amount,
    document_number,
    key,
    label,
    moment,
    quantity,
    reference,
    sku,
    why_no_reference,
)
from app.inspection import Number


@pytest.mark.parametrize(
    ("cell", "value"),
    [
        ("100", "100"),
        ("-12.34", "-12.34"),
        (" 1,234,567.89 ", "1234567.89"),
        ("0.0001", "0.0001"),
        ("5.10000", "5.1"),
        ("99999999999999.9999", "99999999999999.9999"),
        (Number("19.989999999999998"), "19.99"),  # how Excel stores 19.99
        (Number("-0.30000000000000004"), "-0.3"),
        (Number("1.5E-2"), "0.015"),
        (Number("1E+3"), "1000"),
        # The same amount in the ways that programs and people write it
        ("(12.00)", "-12"),
        ("12.00-", "-12"),
        ("\u221212.00", "-12"),
        ("+5", "5"),
        ("AED 1,200.50", "1200.50"),
        ("-5 AED", "-5"),
        ("AED\u00a05", "5"),
        ("Dhs. 5", "5"),
        ("١٢٫٥٠", "12.5"),
        # A decimal comma, where it can be nothing else
        ("1,50", "1.5"),
        ("1.234,56", "1234.56"),
        ("1,250", "1250"),
        (".5", "0.5"),
        ("5.", "5"),
        ("1 000.25", "1000.25"),
        ("1e3", "1000"),
        ("12.50 CR", "12.5"),
        ("12.50 DR", "-12.5"),
        # Unrounded results of formulas
        ("68.43000000000001", "68.43"),
        ("14.285714285714286", "14.2857"),
        (Number("0.00001"), "0"),
    ],
)
def test_amounts(cell, value):
    assert amount(cell) == Decimal(value)


@pytest.mark.parametrize("cell", [None, "", "   ", "-", "N/A", "na", "NaN", "None", "\u2014"])
def test_an_empty_cell_is_not_zero(cell):
    assert (amount(cell), quantity(cell), moment(cell), reference(cell), sku(cell)) == (None,) * 5


@pytest.mark.parametrize(
    "cell",
    [
        "12,34,567",
        "1.23.4",
        "12,3456",
        "1 00 000",
        "(-12.00)",
        "-12.00-",
        "AED 5 AED",
        "Infinity",
        "--1",
        "()",
    ]
    + ["100000000000000", "=1+1", "9" * 41, ".", "1e99"]
    + [Number("1E+99"), Number("1,5"), Number("1" * 41)],
)
def test_unclear_amounts_are_not_guessed(cell):
    with pytest.raises(Unreadable):
        amount(cell)


def test_an_amount_of_another_currency_is_not_read():
    assert (amount("USD 5", ["USD"]), amount("$5", ["USD"]), amount("5", ["USD"])) == (5, 5, 5)
    assert amount("USD 5") == 5, "without a currency of the upload there is nothing to compare"
    for cell in ("USD 5", "5 SAR", "€5"):
        with pytest.raises(OtherCurrency):
            amount(cell, ["AED"])


def test_quantities():
    assert (quantity("2"), quantity(Number("3.0")), quantity("-1")) == (2, 3, -1)
    for cell in ("1.5", "1000001", "two"):
        with pytest.raises(Unreadable):
            quantity(cell)


@pytest.mark.parametrize(
    ("cell", "day", "exact"),
    [
        ("2026-01-31", date(2026, 1, 31), None),
        ("31.01.2026", date(2026, 1, 31), None),
        ("2026-01-31 23:30:00", date(2026, 1, 31), None),
        ("31.01.2026 21:30:00 UTC", date(2026, 2, 1), datetime(2026, 1, 31, 21, 30, tzinfo=UTC)),  # 01:30 in Dubai
        ("2026-01-31T19:59:59Z", date(2026, 1, 31), datetime(2026, 1, 31, 19, 59, 59, tzinfo=UTC)),
        ("2026-01-31T20:00:00+00:00", date(2026, 2, 1), datetime(2026, 1, 31, 20, tzinfo=UTC)),
        ("2026-02-01T00:10:00.123+04:00", date(2026, 2, 1), datetime(2026, 1, 31, 20, 10, tzinfo=UTC)),
        (Number("46053"), date(2026, 1, 31), None),
        ("1.2.2026", date(2026, 2, 1), None),
        ("2026/1/31", date(2026, 1, 31), None),
        ("31-01-2026", date(2026, 1, 31), None),
        ("05 Dec 2026", date(2026, 12, 5), None),
        ("5-Dec-2026", date(2026, 12, 5), None),
        ("Dec 5, 2026 11:30 PM", date(2026, 12, 5), None),
        ("December 5, 2026", date(2026, 12, 5), None),
        ("Dec 5, 2026 11:30:00 PM UTC", date(2026, 12, 6), datetime(2026, 12, 5, 23, 30, tzinfo=UTC)),
        ("2026-12-05 9:05 AM GST", date(2026, 12, 5), datetime(2026, 12, 5, 5, 5, tzinfo=UTC)),
        ("2026-12-05 09:05 GMT+4:00".replace("+4", "+04"), date(2026, 12, 5), datetime(2026, 12, 5, 5, 5, tzinfo=UTC)),
        (Number("46053.99"), date(2026, 1, 31), None),
        ("46053", date(2026, 1, 31), None),
        ("46053.75", date(2026, 1, 31), None),
        ("20260131", date(2026, 1, 31), None),
        ("31/01/26", date(2026, 1, 31), None),
        ("31.01.26", date(2026, 1, 31), None),
        ("31-Jan-26", date(2026, 1, 31), None),
        ("1769889600", date(2026, 2, 1), datetime(2026, 1, 31, 20, tzinfo=UTC)),
        ("1769889600000", date(2026, 2, 1), datetime(2026, 1, 31, 20, tzinfo=UTC)),
    ],
)
def test_dates(cell, day, exact):
    assert moment(cell) == (day, exact)


def test_the_other_calendar_of_excel():
    assert moment(Number("44591"), dates_from_1904=True) == (date(2026, 1, 31), None)


@pytest.mark.parametrize(
    "cell",
    [
        "01/02/2026",
        "01-02-2026",
        "05-12-26",
        "2026/01-31",
        "5 Foo 2026",
        "30 Feb 2026",
        "2026-01-31 13:00 PM",
        "2026-02-30",
        "31.13.2026",
        "2026-01-31 25:00",
        "2026-01-31T10:00:00+99:00",
    ]
    + [
        "1999-12-31",
        "2101-01-01",
        "26-12-25",
        "20261331",
        "12345",
        "2026-01-31 10:00 PST",
        Number("5"),
        Number("1E+20"),
    ],
)
def test_unclear_dates_are_not_guessed(cell):
    with pytest.raises(Unreadable):
        moment(cell)


def test_references():
    assert reference(" 404-1234567-1234567 ") == "404-1234567-1234567"
    assert reference(Number("1.2345678E+7")) == "12345678"
    for cell in (
        "Fatima Example",
        "a@b.ae",
        "+971501234567",
        "x" * 65,
        "١٢٣",
        Number("1234567890123456"),
        Number("1.5"),
    ):
        with pytest.raises(Unreadable):
            reference(cell)


@pytest.mark.parametrize("cell", ["'11223344556", '="11223344556"', "11223344556.0", "11223344556.00"])
def test_marks_that_keep_a_number_as_text_are_no_part_of_it(cell):
    assert reference(cell) == document_number(cell) == "11223344556"


@pytest.mark.parametrize(
    ("cell", "number"),
    [
        ("2026/01", "2026-01"),
        ("Settlement #12", "Settlement-12"),
        ("AE.2026.01", "AE-2026-01"),
        ("S 1", "S-1"),
        ("S-1", "S-1"),
        (Number("1.2345678E+7"), "12345678"),
    ],
)
def test_statement_numbers_may_have_separators(cell, number):
    assert document_number(cell) == number


@pytest.mark.parametrize(
    ("cell", "why"),
    [
        (None, "empty"),
        ("  ", "empty"),
        ("1.12233E+10", "rounded by a spreadsheet program, digits are lost"),
        ("1.12233E10", "rounded by a spreadsheet program, digits are lost"),
        ("2E+10", "rounded by a spreadsheet program, digits are lost"),
        (Number("1.5"), "rounded by a spreadsheet program, digits are lost"),
        (Number("1234567890123456"), "too long"),
        ("9" * 65, "too long"),
        ("a1@b.ae", "has an at sign"),
        ("+971501234567", "has +"),
        ("Fatima Example", "has spaces or letters that such a number does not have"),
        ("١٢٣", "has spaces or letters that such a number does not have"),
    ],
)
def test_the_reason_tells_what_is_wrong_and_never_the_value(cell, why):
    if why != "empty":
        with pytest.raises(Unreadable):
            document_number(cell)
    assert why_no_reference(cell) == why


def test_labels():
    assert label("  Storage \n Fee ") == "Storage Fee"
    assert label("someone@example.com") is None
    assert len(label("x" * 500)) == 120
    assert key("FBA Weight-based Fee") == key("fba_weight_based fee") == "fbaweightbasedfee"
