"""Turns a cell into an amount, a date or a reference. What is unclear raises Unreadable and is never guessed."""

import re
from collections.abc import Collection, Iterable
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Context, Decimal
from zoneinfo import ZoneInfo

from app.inspect_worker import MONEY_MARK, NO_LETTER, UNSOLVED, currencies_in, words
from app.inspection import Cell, Number

UAE = ZoneInfo("Asia/Dubai")


class Unreadable(Exception):
    """The cell is filled, and its meaning is not certain."""


class OtherCurrency(Unreadable):
    """The amount names a currency that its upload does not have. The first argument is what is printed."""


# Thousands commas or spaces are fine if they are in the right places.
_AMOUNT = re.compile(r"([0-9]{1,3}(,[0-9]{3})+|[0-9]{1,3}( [0-9]{3})+|[0-9]+)(\.[0-9]*)?|\.[0-9]+", re.ASCII)
# A decimal comma is read only where it can be nothing else: 1.250,00 and 12,50, and never 1,250.
_DECIMAL_COMMA = re.compile(r"([0-9]{1,3}(\.[0-9]{3})+|[0-9]+),[0-9]{1,2}", re.ASCII)
_BLANKS = {"-", "--", "\u2013", "\u2014", "n/a", "na", "#n/a", "nil", "null", "none", "nan"}
# Other ways to write the same amount: Arabic digits and points, and the longer minus signs
_SAME_SIGNS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬\u2212\u2013", "0123456789.,--")
_EXCEL_NUMBER = re.compile(r"-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]{1,3})?", re.ASCII)
_EXPONENT = re.compile(r"[0-9](\.[0-9]+)?[eE][+-]?[0-9]{1,2}", re.ASCII)  # 1.2E+3
_EXCEL_PRECISION = Context(prec=15, rounding=ROUND_HALF_UP)
_LARGEST = Decimal(10) ** 14  # what numeric(18,4) holds


def text_of(cell: Cell) -> str:
    return " ".join((cell.text if isinstance(cell, Number) else cell or "").split())


def is_empty(cell: Cell) -> bool:
    """Also what people and programs write for "nothing", such as N/A or a dash."""
    return (text := text_of(cell)) == "" or text.casefold() in _BLANKS


def _excel_number(cell: Number) -> Decimal:
    """Excel stores 19.99 as 19.989999999999998 and shows 15 digits. Rounding to 15 gives back what was entered."""
    text = cell.text.strip()
    if len(text) > 40 or not _EXCEL_NUMBER.fullmatch(text):
        raise Unreadable
    return _EXCEL_PRECISION.create_decimal(text)


def amount(cell: Cell, currencies: Collection[str] | None = None) -> Decimal | None:
    """None for an empty cell. The database keeps four decimals, so an unrounded result of a formula is rounded to
    them. With `currencies`, an amount that names another one is not read."""
    text = text_of(cell)
    if is_empty(cell):
        return None
    if isinstance(cell, Number):
        value = _excel_number(cell)
    else:
        value = _printed_amount(text)
        if currencies is not None and (mark := MONEY_MARK.search(text)):
            meant = currencies_in(mark.group())
            if meant and not set(meant) & set(currencies):
                raise OtherCurrency(mark.group().strip())
    if abs(value) >= _LARGEST:
        raise Unreadable
    return value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _printed_amount(text: str) -> Decimal:
    """1,200.00 also as AED 1,200.00, and minus 12.50 as -12.50, 12.50-, (12.50) or 12.50 DR. One sign only."""
    if len(text) > 40:
        raise Unreadable
    text, currencies = MONEY_MARK.subn("", text.translate(_SAME_SIGNS))
    text = text.strip()
    is_negative = False
    if side := re.fullmatch(r"([0-9].*?) ?([CD]R)\.?", text, re.IGNORECASE):
        text, is_negative = side.group(1), side.group(2).upper() == "DR"
    elif text.startswith("(") and text.endswith(")"):
        text, is_negative = text[1:-1].strip(), True
    elif text.startswith("-") or text.endswith("-"):
        text, is_negative = (text[1:] if text.startswith("-") else text[:-1]).strip(), True
    elif text.startswith("+"):
        text = text[1:]
    if currencies > 1:
        raise Unreadable
    if _DECIMAL_COMMA.fullmatch(text):
        text = text.replace(".", "").replace(",", ".")
    elif not _AMOUNT.fullmatch(text):
        if not _EXPONENT.fullmatch(text):
            raise Unreadable
    value = Decimal(text.replace(",", "").replace(" ", ""))
    return -value if is_negative and value else value


def quantity(cell: Cell) -> int | None:
    value = amount(cell)
    if value is None:
        return None
    if value != value.to_integral_value() or abs(value) > 1_000_000:
        raise Unreadable
    return int(value)


_TIME = (
    r"(?:(?:T|,? )(?P<hour>[0-9]{1,2}):(?P<minute>[0-9]{2})(?::(?P<second>[0-9]{2})(?:\.[0-9]+)?)?"
    r"\s?(?P<half>[AP]M)?\s?(?P<zone>Z|UTC|GMT|GST|(?:UTC|GMT)?[+-][0-9]{2}:?[0-9]{2})?)?"
)
_YEAR_FIRST = re.compile(r"([0-9]{4})([-/])([0-9]{1,2})\2([0-9]{1,2})" + _TIME, re.ASCII | re.IGNORECASE)
_SLASHES = re.compile(r"([0-9]{1,2})([-/])([0-9]{1,2})\2([0-9]{4}|[0-9]{2})" + _TIME, re.ASCII | re.IGNORECASE)
_DAY_FIRST = re.compile(r"([0-9]{1,2})\.([0-9]{1,2})\.([0-9]{4}|[0-9]{2})" + _TIME, re.ASCII | re.IGNORECASE)
_MONTHS = {name: number for number, name in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_MONTH = "(january|february|march|april|may|june|july|august|september|october|november|december|sept|[a-z]{3})"
_NAMED = re.compile(r"([0-9]{1,2})[ -]" + _MONTH + r"\.?,?[ -]([0-9]{4}|[0-9]{2})" + _TIME, re.ASCII | re.IGNORECASE)
_NAMED_FIRST = re.compile(_MONTH + r"\.? ([0-9]{1,2}),? ([0-9]{4})" + _TIME, re.ASCII | re.IGNORECASE)


_COMPACT = re.compile(r"(20[0-9]{2})([01][0-9])([0-3][0-9])", re.ASCII)
_SERIAL = re.compile(r"[34567][0-9]{4}(\.[0-9]+)?", re.ASCII)  # an Excel date that was saved as text
_EPOCH = re.compile(r"1[0-9]{9}([0-9]{3})?", re.ASCII)  # seconds or milliseconds since 1970


def day_comes_first(cell: Cell) -> bool | None:
    """What a date such as 31/01/2026 or 31-01-2026 proves: the day is first. In 01/31/2026 it is not, and 01/02/2026
    is unclear."""
    match = None if isinstance(cell, Number) else _SLASHES.fullmatch(text_of(cell))
    if match is None:
        return None
    first, second = int(match.group(1)), int(match.group(3))
    if first > 12 and match.group(2) == "-" and len(match.group(4)) == 2:
        return None  # 26-12-25 can also start with its year
    return True if first > 12 >= second else False if second > 12 >= first else None


def is_ambiguous_day(cell: Cell) -> bool:
    """05/05/2026 is the same either way."""
    match = None if isinstance(cell, Number) else _SLASHES.fullmatch(text_of(cell))
    if match is None:
        return False
    return max(int(match.group(1)), int(match.group(3))) <= 12 and match.group(1) != match.group(3)


def moment(
    cell: Cell, *, dates_from_1904: bool = False, day_first: bool | None = None
) -> tuple[date, datetime | None] | None:
    """The date in the UAE, and the exact time if the cell names its time zone. None for an empty cell.

    01/02/2026 is January or February, so it is read only if the caller says which with `day_first`.
    A time without a zone keeps the date as printed.
    """
    text = text_of(cell)
    if is_empty(cell):
        return None
    try:
        if _EPOCH.fullmatch(text):
            exact = datetime.fromtimestamp(int(text[:10]), UTC)
            return _sensible(exact.astimezone(UAE).date()), exact
        if match := _COMPACT.fullmatch(text):
            return _sensible(date(*map(int, match.groups()))), None
        if isinstance(cell, Number) or _SERIAL.fullmatch(text):
            days = int(_excel_number(cell) if isinstance(cell, Number) else Decimal(text))
            if not 30_000 <= days <= 80_000:
                raise Unreadable
            return _sensible((date(1904, 1, 1) if dates_from_1904 else date(1899, 12, 30)) + timedelta(days=days)), None
        if match := _YEAR_FIRST.fullmatch(text):
            year, month, day = match.group(1, 3, 4)
        elif match := _DAY_FIRST.fullmatch(text):
            day, month, year = match.group(1, 2, 3)
        elif match := _SLASHES.fullmatch(text):
            first, second, year = match.group(1, 3, 4)
            if match.group(2) == "-" and len(year) == 2 and int(first) > 12:
                raise Unreadable  # 26-12-25 can also start with its year
            order = day_comes_first(cell)
            if order is None:
                order = True if first == second else day_first  # 05/05/2026 is the same either way
            if order is None:
                raise Unreadable
            day, month = (first, second) if order else (second, first)
        elif match := _NAMED.fullmatch(text):
            day, month, year = match.group(1), _month(match.group(2)), match.group(3)
        elif match := _NAMED_FIRST.fullmatch(text):
            month, day, year = _month(match.group(1)), match.group(2), match.group(3)
        else:
            raise Unreadable
        year = year if len(year) == 4 else f"20{year}"
        hour, minute, second, half, zone = match.group("hour", "minute", "second", "half", "zone")
        if half:
            if not 1 <= int(hour) <= 12:
                raise Unreadable
            hour = str(int(hour) % 12 + (12 if half.upper() == "PM" else 0))
        if zone is None:
            datetime(int(year), int(month), int(day), int(hour or 0), int(minute or 0), int(second or 0))
            return _sensible(date(int(year), int(month), int(day))), None
        zone = zone.upper()
        offset = {"Z": "+0000", "UTC": "+0000", "GMT": "+0000", "GST": "+0400"}.get(zone) or zone[-6:].lstrip("UTCGM")
        offset = offset.replace(":", "")
        exact = datetime.strptime(
            f"{year}-{month}-{day} {hour}:{minute}:{second or '00'} {offset}", "%Y-%m-%d %H:%M:%S %z"
        ).astimezone(UTC)
        return _sensible(exact.astimezone(UAE).date()), exact
    except (ValueError, OverflowError):
        raise Unreadable from None


def _month(name: str) -> str:
    return str(_MONTHS.get(name[:3].lower(), 0))  # 0 is no month, so the date is unreadable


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
    if is_empty(cell):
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
    if is_empty(cell):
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
    if is_empty(cell):
        return "empty"
    if text == UNSOLVED:
        return "a formula without a saved result"
    if re.fullmatch(r"#[A-Z0-9/]{1,8}[?!]?", text):  # what a spreadsheet program shows, such as #REF!
        return f"formula error {text}"
    return "not clear"


def is_broken(cells: Iterable[Cell]) -> bool:
    """What the worker prints for a row that it could not take apart."""
    found = list(cells)
    return bool(found) and all(cell == NO_LETTER for cell in found)


def label(cell: Cell) -> str | None:
    """The name of a fee or a kind of row, as printed. None if it could be an email address."""
    text = text_of(cell)[:120].strip()
    return text if text and "@" not in text else None


def sku(cell: Cell) -> str | None:
    """Any product code or name that fits the database. None if it looks like an email address or has lost letters."""
    text = text_of(cell)
    if is_empty(cell) or len(text) > 100 or NO_LETTER in text:
        return None
    return None if re.search(r"@\S+\.\S", text) else text


def key(cell: Cell) -> str:
    """For comparing labels: without capitals, signs, plurals and known typos, and with the words joined."""
    text = text_of(cell)
    return text if NO_LETTER in text else "".join(words(text))
