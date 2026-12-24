"""Turns a cell into an amount, a date or a reference. What is unclear raises Unreadable and is never guessed."""

import re
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Context, Decimal
from zoneinfo import ZoneInfo

from app.inspect_worker import UNSOLVED, words
from app.inspection import Cell, Number

UAE = ZoneInfo("Asia/Dubai")


class Unreadable(Exception):
    """The cell is filled, and its meaning is not certain."""


# Thousands commas are fine if they are in the right places. A decimal comma is not, because 1,250 would be unclear.
_AMOUNT = re.compile(r"-?([0-9]{1,3}(,[0-9]{3})+|[0-9]+)(\.[0-9]+)?", re.ASCII)
_EXCEL_NUMBER = re.compile(r"-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]{1,3})?", re.ASCII)
_EXCEL_PRECISION = Context(prec=15, rounding=ROUND_HALF_UP)
_LARGEST = Decimal(10) ** 14  # what numeric(18,4) holds


def text_of(cell: Cell) -> str:
    return " ".join((cell.text if isinstance(cell, Number) else cell or "").split())


def _excel_number(cell: Number) -> Decimal:
    """Excel stores 19.99 as 19.989999999999998 and shows 15 digits. Rounding to 15 gives back what was entered."""
    text = cell.text.strip()
    if len(text) > 40 or not _EXCEL_NUMBER.fullmatch(text):
        raise Unreadable
    return _EXCEL_PRECISION.create_decimal(text)


def amount(cell: Cell) -> Decimal | None:
    """Up to four decimals. None for an empty cell."""
    text = text_of(cell)
    if not text:
        return None
    if isinstance(cell, Number):
        value = _excel_number(cell)
    elif len(text) <= 40 and _AMOUNT.fullmatch(text):
        value = Decimal(text.replace(",", ""))
    else:
        raise Unreadable
    if abs(value) >= _LARGEST:
        raise Unreadable
    exact = value.quantize(Decimal("0.0001"))
    if exact != value:
        raise Unreadable
    return exact


def quantity(cell: Cell) -> int | None:
    value = amount(cell)
    if value is None:
        return None
    if value != value.to_integral_value() or abs(value) > 1_000_000:
        raise Unreadable
    return int(value)


_TIME = r"(?:[T ]([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.[0-9]+)?)?\s?(Z|UTC|GMT|[+-][0-9]{2}:?[0-9]{2})?)?"
_YEAR_FIRST = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})" + _TIME, re.ASCII)
_SLASHES = re.compile(r"([0-9]{1,2})/([0-9]{1,2})/([0-9]{4})" + _TIME, re.ASCII)
_DAY_FIRST = re.compile(r"([0-9]{2})\.([0-9]{2})\.([0-9]{4})" + _TIME, re.ASCII)


def day_comes_first(cell: Cell) -> bool | None:
    """What a date with slashes proves. 31/01/2026 has the day first, 01/31/2026 has not, 01/02/2026 is unclear."""
    match = None if isinstance(cell, Number) else _SLASHES.fullmatch(text_of(cell))
    if match is None:
        return None
    first, second = int(match.group(1)), int(match.group(2))
    return True if first > 12 >= second else False if second > 12 >= first else None


def moment(
    cell: Cell, *, dates_from_1904: bool = False, day_first: bool | None = None
) -> tuple[date, datetime | None] | None:
    """The date in the UAE, and the exact time if the cell names its time zone. None for an empty cell.

    01/02/2026 is January or February. It is read only if `day_first` is known from the other dates of the same file.
    A time without a zone keeps the date as printed.
    """
    text = text_of(cell)
    if not text:
        return None
    try:
        if isinstance(cell, Number):
            days = int(_excel_number(cell))
            if not 30_000 <= days <= 80_000:
                raise Unreadable
            return _sensible((date(1904, 1, 1) if dates_from_1904 else date(1899, 12, 30)) + timedelta(days=days)), None
        if match := _YEAR_FIRST.fullmatch(text):
            year, month, day = match.group(1, 2, 3)
        elif match := _DAY_FIRST.fullmatch(text):
            day, month, year = match.group(1, 2, 3)
        elif match := _SLASHES.fullmatch(text):
            first, second, year = match.group(1, 2, 3)
            order = day_comes_first(cell)
            if order is None:
                order = True if first == second else day_first  # 05/05/2026 is the same either way
            if order is None:
                raise Unreadable
            day, month = (first, second) if order else (second, first)
        else:
            raise Unreadable
        hour, minute, second, zone = match.group(4, 5, 6, 7)
        if zone is None:
            datetime(int(year), int(month), int(day), int(hour or 0), int(minute or 0), int(second or 0))
            return _sensible(date(int(year), int(month), int(day))), None
        offset = "+0000" if zone in ("Z", "UTC", "GMT") else zone.replace(":", "")
        exact = datetime.strptime(
            f"{year}-{month}-{day} {hour}:{minute}:{second or '00'} {offset}", "%Y-%m-%d %H:%M:%S %z"
        ).astimezone(UTC)
        return _sensible(exact.astimezone(UAE).date()), exact
    except (ValueError, OverflowError):
        raise Unreadable from None


def _sensible(day: date) -> date:
    if not 2000 <= day.year <= 2100:
        raise Unreadable
    return day


_REFERENCE = re.compile(r"[A-Za-z0-9_-]{1,64}", re.ASCII)
# What spreadsheet programs and scripts put around a number to keep it as text: '123, ="123" and 123.0
_WRAPPED = re.compile(r"""(?:'|=")?([A-Za-z0-9_-]+?)(?:(?<=[0-9])\.0+)?"?""", re.ASCII)
_ROUNDED = re.compile(r"[0-9](\.[0-9]+)?[eE]\+?[0-9]+", re.ASCII)
_SEPARATORS = re.compile(r"\s*[/.:#\s]\s*")


def reference(cell: Cell) -> str | None:
    """An order, statement or payout number. A name, an email or a phone number with signs does not fit."""
    text = text_of(cell)
    if not text:
        return None
    if isinstance(cell, Number):
        value = _excel_number(cell)
        # Excel loses digits after the 15th, so a longer number may be a different one.
        if value != value.to_integral_value() or value < 0 or value.adjusted() >= 15:
            raise Unreadable
        text = format(value.quantize(Decimal(1)), "f")
    elif match := _WRAPPED.fullmatch(text):
        text = match.group(1)
    if not _REFERENCE.fullmatch(text):
        raise Unreadable
    return text


def document_number(cell: Cell) -> str | None:
    """A statement or payout number. It names no buyer, so 2026/01 and "Settlement #12" are fine and become
    2026-01 and Settlement-12. It needs a digit, because a name has none."""
    try:
        return reference(cell)
    except Unreadable:
        text = text_of(cell)
        if isinstance(cell, Number) or _ROUNDED.fullmatch(text):
            raise
        found = reference("-".join(filter(None, _SEPARATORS.split(text))))
        if found is None or not re.search("[0-9]", found):
            raise
        return found


def why_no_reference(cell: Cell) -> str:
    """Names only the signs in the way, never the value, because it could be a name or a phone number."""
    text = text_of(cell)
    if not text:
        return "empty"
    if (isinstance(cell, Number) and not text.isdigit()) or _ROUNDED.fullmatch(text):
        return "rounded by a spreadsheet program, digits are lost"
    if isinstance(cell, Number) or len(text) > 64:
        return "too long"
    if "@" in text:
        return "has an at sign"
    signs = sorted(set(re.findall(r"[^\w\s-]", text)))[:5]
    return f"has {' '.join(signs)}" if signs else "has spaces or letters that such a number does not have"


def why_no_amount(cell: Cell) -> str:
    """For an amount or a date. Never quotes the cell, because it could hold anything."""
    text = text_of(cell)
    if not text:
        return "empty"
    if text == UNSOLVED:
        return "a formula without a saved result"
    if re.fullmatch(r"#[A-Z0-9/]{1,8}[?!]?", text):  # what a spreadsheet program shows, such as #REF!
        return f"formula error {text}"
    return "not clear"


def label(cell: Cell) -> str | None:
    """The name of a fee or a kind of row, as printed. None if it could be an email address."""
    text = text_of(cell)[:120].strip()
    return text if text and "@" not in text else None


def sku(cell: Cell) -> str | None:
    """Any product code or name that fits the database. None for one that looks like an email address."""
    text = text_of(cell)
    return text if text and len(text) <= 100 and not re.search(r"@\S+\.\S", text) else None


def key(cell: Cell) -> str:
    """For comparing labels: without capitals, signs, plurals and known typos, and with the words joined."""
    return "".join(words(text_of(cell)))
