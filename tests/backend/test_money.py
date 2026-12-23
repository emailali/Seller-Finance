"""C4: one money type, always fixed-point text with two decimals."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, FloatOperation, getcontext

import pytest
from app.money import Money, MoneyInput, format_money, money_context, to_money
from pydantic import BaseModel, ValidationError

# The pattern of toFils in frontend/lib/money.ts.
FRONTEND_AMOUNT = re.compile(r"(-)?(\d+)(?:\.(\d{1,2})0*)?")


class Figure(BaseModel):
    amount: Money


class Entry(BaseModel):
    amount: MoneyInput


def as_json(value) -> object:
    return json.loads(Figure(amount=value).model_dump_json())["amount"]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0.005", "0.01"),
        ("-0.005", "-0.01"),
        ("0.004999", "0.00"),
        ("1.005", "1.01"),  # a float would give 1.00
        ("2.675", "2.68"),  # a float would give 2.67
        ("2.665", "2.67"),  # half-even would give 2.66
        ("-2.665", "-2.67"),
        ("999.995", "1000.00"),
        ("1250.5", "1250.50"),
        ("7", "7.00"),
        ("1E+3", "1000.00"),
        ("1E-7", "0.00"),
        ("0E+5", "0.00"),
        ("-0", "0.00"),
        ("-0.004", "0.00"),
        ("12345678901234.5678", "12345678901234.57"),
        ("99999999999999999999999999.99", "99999999999999999999999999.99"),
    ],
)
def test_decimal_becomes_fixed_point_text(value, expected):
    assert as_json(Decimal(value)) == expected
    assert format_money(Decimal(value)) == expected
    assert FRONTEND_AMOUNT.fullmatch(expected)


def test_a_value_that_skipped_validation_is_still_written_correctly():
    figure = Figure.model_construct(amount=Decimal("1E+3"))
    assert json.loads(figure.model_dump_json()) == {"amount": "1000.00"}
    assert figure.model_dump(mode="json") == {"amount": "1000.00"}


def test_python_keeps_a_decimal():
    assert Figure(amount="1250.505").model_dump() == {"amount": Decimal("1250.51")}


@pytest.mark.parametrize("model", [Figure, Entry])
@pytest.mark.parametrize(
    "value",
    [1.5, 1, True, None, [], {}, float("nan"), float("inf"), b"1.50",
     "", " ", "abc", "1e3", "1E+3", "1.5e-2", "NaN", "sNaN", "Infinity", "-Infinity", "+1.00", " 1.00", "1.00 ", "1.00\n",
     "1,250.50", "1_000", ".5", "5.", "0x10", "--1", "AED 5", "\u0661\u0662", "1" * 5000],
    ids=lambda value: repr(value)[:20],
)  # fmt: skip
def test_anything_but_fixed_point_text_is_refused(model, value):
    with pytest.raises(ValidationError):
        model(amount=value)


@pytest.mark.parametrize("body", ['{"amount": 1.5}', '{"amount": 5}', '{"amount": NaN}', '{"amount": 1e3}'])
def test_json_numbers_are_refused(body):
    with pytest.raises(ValidationError):
        Entry.model_validate_json(body)


@pytest.mark.parametrize("value", [Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), Decimal("-Infinity")])
def test_decimals_that_are_not_finite_are_refused(value):
    with pytest.raises(ValidationError):
        Figure(amount=value)
    with pytest.raises(ValueError, match="finite"):
        to_money(value)


@pytest.mark.parametrize("value", ["1" * 27, "9" * 26 + ".995", Decimal("1E+26"), Decimal("1E+999999")])
def test_overflow_is_refused(value):
    with pytest.raises(ValidationError, match="too large"):
        Figure(amount=value)


@pytest.mark.parametrize("value", ["1250.505", "1.000", "1000000000000", "9999999999999.99"])
def test_entered_amount_is_never_rounded_or_cut(value):
    with pytest.raises(ValidationError, match="at most 12 digits and two decimal places"):
        Entry(amount=value)


@pytest.mark.parametrize("value", ["1250.5", "0.01", "-100.00", "999999999999.99", "0007.00"])
def test_entered_amount_is_accepted(value):
    assert Entry(amount=value).amount == Decimal(value)


def test_float_cannot_enter_a_calculation():
    with pytest.raises(TypeError):
        to_money(1.5)
    with money_context(), pytest.raises(FloatOperation):
        Decimal(1.5)


def test_rounding_does_not_depend_on_the_thread():
    def in_a_thread():
        getcontext().prec = 3
        return format_money(Decimal("123456.785"))

    with ThreadPoolExecutor(1) as pool:
        assert pool.submit(in_a_thread).result() == "123456.79"


def test_calculation_keeps_every_decimal_until_the_end():
    with money_context():
        total = sum([Decimal("0.004")] * 3, Decimal(0))
    assert format_money(total) == "0.01"


@pytest.mark.parametrize("mode", ["validation", "serialization"])
def test_api_description_says_text(mode):
    assert Figure.model_json_schema(mode=mode)["properties"]["amount"]["type"] == "string"
