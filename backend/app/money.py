"""The one money type of the API.

Amounts are Decimal in Python and fixed-point text with two decimals in JSON, such as "1250.50". That is the only
form that frontend/lib/contract.ts accepts. Calculations keep every decimal and round once, here, at the edge.
"""

import re
from contextlib import AbstractContextManager
from decimal import (
    ROUND_HALF_UP,
    Context,
    Decimal,
    DivisionByZero,
    FloatOperation,
    InvalidOperation,
    Overflow,
    localcontext,
)
from typing import Annotated

from pydantic import BeforeValidator, PlainSerializer, WithJsonSchema
from pydantic_core import PydanticCustomError

FILS = Decimal("0.01")
MONEY_CONTEXT = Context(
    prec=28, rounding=ROUND_HALF_UP, traps=[InvalidOperation, DivisionByZero, Overflow, FloatOperation]
)

# ASCII digits only. No exponent, sign prefix "+", grouping, spaces, NaN or Infinity.
_FIXED_POINT = re.compile(r"-?[0-9]{1,40}(\.[0-9]{1,40})?", re.ASCII)
_ENTERED = re.compile(r"-?0*[0-9]{1,12}(\.[0-9]{1,2})?", re.ASCII)


def money_context() -> AbstractContextManager[Context]:
    """Use around every calculation: `with money_context(): ...`

    Setting it once at startup is not enough, because each thread starts from its own default context.
    """
    return localcontext(MONEY_CONTEXT)


def to_money(value: Decimal) -> Decimal:
    """Rounds half away from zero to two decimals. Never returns negative zero."""
    if not isinstance(value, Decimal):
        raise TypeError("Money must be a Decimal")
    if not value.is_finite():
        raise ValueError("Money must be a finite number")
    with money_context():
        try:
            rounded = value.quantize(FILS)
        except InvalidOperation:
            raise ValueError("Money has more than 28 digits") from None
    return rounded.copy_abs() if rounded.is_zero() else rounded


def format_money(value: Decimal) -> str:
    return format(to_money(value), "f")


def _parse(value: object) -> Decimal:
    if isinstance(value, str) and len(value) <= 82 and _FIXED_POINT.fullmatch(value):
        value = Decimal(value)
    if not isinstance(value, Decimal) or not value.is_finite():
        raise PydanticCustomError("money", 'must be an amount written as text, such as "1250.50"')
    try:
        return to_money(value)
    except ValueError:
        raise PydanticCustomError("money", "is too large") from None


def _parse_entered(value: object) -> Decimal:
    amount = _parse(value) if isinstance(value, str) else None
    if amount is None:
        raise PydanticCustomError("money", 'must be an amount written as text, such as "1250.50"')
    if not _ENTERED.fullmatch(str(value)):
        raise PydanticCustomError("money", "must have at most 12 digits and two decimal places")
    return amount


_SCHEMA = WithJsonSchema({"type": "string", "pattern": r"^-?\d+\.\d{2}$", "examples": ["1250.50"]})
_AS_TEXT = PlainSerializer(format_money, return_type=str, when_used="json")

Money = Annotated[Decimal, BeforeValidator(_parse), _AS_TEXT, _SCHEMA]
"""For figures the backend works out. Takes Decimal or fixed-point text, and rounds to two decimals."""

MoneyInput = Annotated[
    Decimal,
    BeforeValidator(_parse_entered),
    _AS_TEXT,
    WithJsonSchema({"type": "string", "pattern": r"^-?\d{1,12}(\.\d{1,2})?$", "examples": ["1250.50"]}),
]
"""For amounts in a request. Takes text only and refuses a third decimal, because rounding it would change what the
person entered. Fits numeric(14,2)."""
