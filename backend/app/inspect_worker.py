"""Opens one uploaded file in a process of its own. Run by inspection.py. The API imports the limits only.

The file is hostile until proven otherwise, so this process gives up its rights before it reads the first byte: no
network, no files, no other programs, and little memory and time. It gets no environment, so it never holds a secret. It
uses the standard library only, and what it prints is checked again by the caller.

Input: the file as stdin, and its type as the first argument. Output: the line "ready" once the rights are gone,
then one line of JSON. If "ready" is missing, the fault is on this side and not in the file.

With --known and a list of header meanings, it finds the header by its words, wherever the table starts.

With --rows and a list of columns, it prints those columns of every row instead: one line for each row, and a last line
that says how many there were. All other columns stay in this process.
"""

import codecs
import csv
import ctypes
import io
import itertools
import json
import os
import platform
import posixpath
import re
import struct
import sys
import unicodedata
import zipfile
import zlib
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from decimal import ROUND_HALF_UP, Context, Decimal, DecimalException
from typing import Any, BinaryIO, NoReturn
from xml.parsers import expat

MAX_SECONDS = 60
MAX_MEMORY = 256 * 1024 * 1024
MAX_OUTPUT = 4 * 1024 * 1024
MAX_ROWS_OUTPUT = 64 * 1024 * 1024

MAX_UNCOMPRESSED = 200 * 1024 * 1024
MAX_RATIO = 100
RATIO_FLOOR = 1024 * 1024  # a part this small does no harm, and short XML compresses very well
MAX_ENTRIES = 1000
MAX_SHEETS = 20
MAX_ROWS = 500_000
MAX_COLUMNS = 200
MAX_CELL = 32_767

# Stands for bytes that are no letter in this encoding. Alone in every cell, it marks a broken row.
NO_LETTER = "\ufffd"
HEADER_ROWS = 50  # how far down the header may start
KNOWN_NAMES = 3  # with fewer known names, a row is not taken for the header because of them
SHOWN_CHARACTERS = 100
FEW_VALUES = 20  # a column that names the currency has few different texts. More than these are not looked at
MANY_VALUES = "\u2026"
_CHUNK = 64 * 1024


class Refused(Exception):
    """The file is not accepted. The code is one of PROBLEMS in inspection.py."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# Giving up rights


def _limit_resources(output: int = MAX_OUTPUT) -> None:
    import resource

    os.nice(10)  # the API goes first

    for kind, limit in (
        (resource.RLIMIT_AS, MAX_MEMORY),
        (resource.RLIMIT_CPU, MAX_SECONDS),
        (resource.RLIMIT_FSIZE, output),
        (resource.RLIMIT_CORE, 0),
    ):
        resource.setrlimit(kind, (limit, limit))


# The system calls that are left. All others fail, which includes opening files, sockets, new processes and signals.
#   read write close fstat lseek mmap mprotect munmap brk rt_sigaction rt_sigprocmask rt_sigreturn pread64 readv writev
#   sched_yield mremap madvise gettimeofday sigaltstack futex clock_gettime exit exit_group getrandom rseq
_ALLOWED = {
    "x86_64": (
        0xC000003E,
        (0, 1, 3, 5, 8, 9, 10, 11, 12, 13, 14, 15, 17, 19, 20, 24, 25, 28, 96, 131, 202, 228, 60, 231, 318, 334),
    ),
    "aarch64": (
        0xC00000B7,
        # The same calls in the same order. This processor has other numbers.
        (63, 64, 57, 80, 62, 222, 226, 215, 214, 134, 135, 139, 67, 65, 66)
        + (124, 216, 233, 169, 132, 98, 113, 93, 94, 278, 293),  # noqa: RUF005
    ),
}


def _limit_system_calls() -> None:
    architecture, numbers = _ALLOWED[platform.machine()]

    def step(code: int, value: int, if_true: int = 0, if_false: int = 0) -> bytes:
        return struct.pack("HBBI", code, if_true, if_false, value)

    load, equal, answer = 0x20, 0x15, 0x06
    allow, refuse, kill = 0x7FFF0000, 0x00050001, 0x80000000  # refuse answers "operation not permitted"
    steps = [step(load, 4), step(equal, architecture, 1, 0), step(answer, kill), step(load, 0)]
    steps += [step(equal, number, len(numbers) - position, 0) for position, number in enumerate(numbers)]
    steps += [step(answer, refuse), step(answer, allow)]

    class Program(ctypes.Structure):
        _fields_ = (("length", ctypes.c_ushort), ("steps", ctypes.c_char_p))

    program = Program(len(steps), b"".join(steps))
    prctl = ctypes.CDLL(None, use_errno=True).prctl
    prctl.argtypes = (ctypes.c_int, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong)
    no_new_privileges, set_filter, filter_mode = 38, 22, 2
    if prctl(no_new_privileges, 1, None, 0, 0) or prctl(set_filter, filter_mode, ctypes.byref(program), 0, 0):
        raise OSError(ctypes.get_errno(), "The system calls could not be limited")


# Names of columns. The API compares them in the same way (see reports.py).


def normal(header: str) -> str:
    """Forgives what a spreadsheet program changes: capitals, spaces at the ends, and a space or _ for a hyphen."""
    return re.sub(r"[\s_-]+", "-", unicodedata.normalize("NFKC", header).strip().casefold())


_SPELLINGS = {
    "fullfilment": "fulfillment",  # Noon's own
    "fulfilment": "fulfillment",
    "fullfillment": "fulfillment",
    "logistic": "logistics",
    "no": "number",
    "nr": "number",
    "num": "number",
    "incl": "including",
    "inc": "including",
}


def words(text: str) -> list[str]:
    """The words of a header or label without capitals, signs, plurals and known typos. No other word is changed."""
    found = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold())
    found = [_SPELLINGS.get(word, word) for word in found]
    return [word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word for word in found]


def meaning(header: str) -> str:
    """Two headers with the same meaning are the same column. "Including VAT" stays a difference. The currency can go,
    because the whole upload has one, which a member confirms (see currencies.py)."""
    header = re.sub(r"^\s*[0-9]{1,2}[.)]\s+", "", header)  # "3. Order ID"
    header = without_currency(header)
    header = re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", header)  # OrderId
    found = [word for word in words(header) if word not in ("aed", "and")]
    # In a header in two languages, the English one is enough
    return "-".join([word for word in found if word.isascii()] or found)


# Currencies. The API uses the same functions, so that both understand a note in the same way.

# ISO 4217, without those that have three decimals, metals, funds and codes for tests
CURRENCIES = tuple(
    """AED AFN ALL AMD AOA ARS AUD AWG AZN BAM BBD BDT BIF BMD BND BOB BRL BSD BTN BWP BYN BZD CAD CDF CHF CLP CNY COP
    CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR
    IRR ISK JMD JPY KES KGS KHR KMF KPW KRW KYD KZT LAK LBP LKR LRD LSL MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN
    MYR MZN NAD NGN NIO NOK NPR NZD PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS
    SRD SSP STN SVC SYP SZL THB TJS TMT TOP TRY TTD TWD TZS UAH UGX USD UYU UZS VED VES VND VUV WST XAF XCD XCG XOF XPF
    YER ZAR ZMW ZWG""".split()
)
# Known, and not offered: the app keeps two decimals in an amount that a member sees, and these need three.
THREE_DECIMALS = ("BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND")
_KNOWN_CODES = frozenset((*CURRENCIES, *THREE_DECIMALS))
# These are not taken for a word in a sentence or a header. The others, such as ALL, TOP or CUP, need brackets.
_CLEAR = frozenset(
    "AED USD GBP EUR SAR QAR INR PKR EGP CHF CNY JPY AUD CAD SGD HKD NZD ZAR SEK NOK DKK PLN BHD KWD OMR JOD".split()
)
_DOLLARS = ("USD", "AUD", "CAD", "SGD", "HKD", "NZD")
_SIGNS: dict[str, tuple[str, ...]] = {
    "د.إ": ("AED",), "ر.س": ("SAR",), "﷼": ("SAR", "QAR", "OMR", "YER"), "US$": ("USD",), "A$": ("AUD",),
    "C$": ("CAD",), "S$": ("SGD",), "HK$": ("HKD",), "NZ$": ("NZD",), "R$": ("BRL",), "E£": ("EGP",),
    "£": ("GBP",), "€": ("EUR",),
    "₹": ("INR",), "₺": ("TRY",), "¥": ("JPY", "CNY"), "₩": ("KRW",), "₪": ("ILS",), "₽": ("RUB",), "₴": ("UAH",),
    "฿": ("THB",), "₫": ("VND",), "₱": ("PHP",), "₦": ("NGN",), "₨": ("PKR", "INR", "LKR", "NPR"), "$": _DOLLARS,
}  # fmt: skip
_CURRENCY_WORDS: dict[str, tuple[str, ...]] = {
    "dh": ("AED",), "dhs": ("AED",), "dirham": ("AED",), "dirhams": ("AED",), "euro": ("EUR",), "euros": ("EUR",),
    "sterling": ("GBP",), "pound": ("GBP", "EGP"), "pounds": ("GBP", "EGP"), "dollar": _DOLLARS, "dollars": _DOLLARS,
    "riyal": ("SAR", "QAR", "OMR"), "riyals": ("SAR", "QAR", "OMR"), "rupee": ("INR", "PKR", "LKR"),
    "rupees": ("INR", "PKR", "LKR"), "درهم": ("AED",), "ريال": ("SAR", "QAR", "OMR"), "ریال": ("SAR", "QAR", "OMR"),
}  # fmt: skip
_PLACES: dict[str, tuple[str, ...]] = {
    "us": ("USD",), "american": ("USD",), "australian": ("AUD",), "canadian": ("CAD",), "singapore": ("SGD",),
    "hong": ("HKD",), "zealand": ("NZD",), "british": ("GBP",), "uk": ("GBP",), "egyptian": ("EGP",),
    "saudi": ("SAR",), "qatari": ("QAR",), "omani": ("OMR",), "indian": ("INR",), "pakistani": ("PKR",),
    "moroccan": ("MAD",), "uae": ("AED",), "emirati": ("AED",),
}  # fmt: skip
_SIGN = re.compile("|".join(re.escape(sign) for sign in sorted(_SIGNS, key=len, reverse=True)))
_CODE = "|".join(sorted(_KNOWN_CODES))
# What can stand at an amount, such as AED12.50, 12.50 SAR or US$ 5
MONEY_MARK = re.compile(rf"(?<![^\W\d_])(?:{_CODE}|DHS?|SR)(?![^\W\d_])\.?|{_SIGN.pattern}\.?", re.IGNORECASE)


def currencies_in(text: str) -> tuple[str, ...]:
    """The currencies that a note can mean. One if it is clear, several if it is not ("$", or "AED / USD"), and none
    if it names no currency. Takes any text and never fails."""
    text = unicodedata.normalize("NFKC", text).strip()[:400]
    if (whole := text.strip("()[]{}.:;,!'\" ").upper()) in _KNOWN_CODES:
        return (whole,)
    if whole == "SR":
        return ("SAR",)
    found: list[tuple[str, ...]] = []
    for word in re.findall(r"[^\W\d_]+", text):
        code = word.upper()
        in_brackets = re.search(rf"[(\[{{]\s*{re.escape(word)}\s*[)\]}}]", text) is not None
        if code in _CLEAR or (code in _KNOWN_CODES and (in_brackets or _names_currency(text) and word == code)):
            found.append((code,))
    parts = [word.casefold() for word in re.findall(r"[^\W\d_]+", text)]
    for word in parts:
        if meant := _CURRENCY_WORDS.get(word):
            of_place = [place[0] for other in parts if (place := _PLACES.get(other))]
            found.append((of_place[0],) if of_place and (of_place[0] in meant or word.startswith("dirham")) else meant)
    found.extend(_SIGNS[sign] for sign in _SIGN.findall(text))
    clear = list(dict.fromkeys(codes[0] for codes in found if len(codes) == 1))
    vague = [codes for codes in found if len(codes) > 1 and not set(codes) & set(clear)]
    return tuple(dict.fromkeys([*clear, *(code for codes in vague for code in codes)]))


def _names_currency(text: str) -> bool:
    return re.search(r"\bcurrenc(y|ies)\b|\bccy\b|العملة", text, re.IGNORECASE) is not None


def without_currency(header: str) -> str:
    """ "Net payable (USD)" and "Net payable USD" are the column "Net payable"."""
    if len(currencies_in(header)) == 0 or _names_currency(header):
        return header
    bare = re.sub(rf"[(\[]\s*(?:{_CODE}|DHS?|{_SIGN.pattern})\s*[)\]]", " ", header, flags=re.IGNORECASE)
    bare = re.sub(rf"[(](\s*)(?:{_CODE})\s*,", "(", bare, flags=re.IGNORECASE)  # "Unit cost (USD, excl. VAT)"
    bare = re.sub(rf"(?<![^\W_])(?:{'|'.join(sorted(_CLEAR))})(?![^\W_])", " ", bare, flags=re.IGNORECASE)
    return bare if re.search(r"[^\W\d_]", bare) else header


# What both kinds of file share


class Table:
    """Counts the rows of one sheet and keeps the first ones, to find the header."""

    def __init__(self) -> None:
        self.rows = 0
        self.columns = 0
        self.first: list[tuple[int, dict[int, Any]]] = []
        # The different short texts of each column and how often each is there, while they are few.
        # The others count as MANY_VALUES
        self.values: dict[int, dict[Any, int]] = {}

    def add(self, number: int, cells: dict[int, Any]) -> None:
        """`cells` holds the filled cells only, by position from 1."""
        if not cells:
            return
        self.rows += 1
        if self.rows > MAX_ROWS:
            raise Refused("too_many_rows")
        self.columns = max(self.columns, max(cells))
        if self.columns > MAX_COLUMNS:
            raise Refused("too_many_columns")
        if len(self.first) < HEADER_ROWS:
            self.first.append((number, cells))
        for place, cell in cells.items():
            seen = self.values.setdefault(place, {})
            if isinstance(cell, str):
                cell = cell[:SHOWN_CHARACTERS]
            if cell not in seen and len(seen) >= FEW_VALUES - 1:
                cell = MANY_VALUES
            seen[cell] = seen.get(cell, 0) + 1

    def header(self, known: frozenset[str], texts: dict[int, str] | None = None) -> tuple[int, dict[int, str]]:
        """The row with the most known names of columns, or else the first of the fullest rows. Reports often start with
        a few lines about the report itself. `texts` has the shared texts of an Excel file."""
        rows = [
            (number, {place: (texts or {})[cell] if isinstance(cell, int) else cell for place, cell in cells.items()})
            for number, cells in self.first
        ]

        def names(row: tuple[int, dict[int, str]]) -> int:
            return len({meaning(cell[:SHOWN_CHARACTERS]) for cell in row[1].values()} & known)

        best = max(rows, key=names, default=(0, {}))
        if names(best) >= KNOWN_NAMES:
            return best
        if balance := _header_of_a_balance(rows):
            return balance
        return max(rows, key=lambda row: len(row[1]), default=(0, {}))


def _header_of_a_balance(rows: list[tuple[int, dict[int, str]]]) -> tuple[int, dict[int, str]] | None:
    """A balance names its lines in the first column, and nothing in the header above them. It gets a name here."""
    if len({meaning(cells.get(1, "")[:SHOWN_CHARACTERS]) for _, cells in rows} & _BALANCE_LINES) < KNOWN_NAMES:
        return None
    start = next(i for i, (_, cells) in enumerate(rows) if meaning(cells.get(1, "")) in _BALANCE_LINES)
    if start and "total" in {meaning(cell) for place, cell in rows[start - 1][1].items() if place > 1}:
        number, cells = rows[start - 1]
        return number, cells | {1: _BALANCE_LINE}
    return None


_BALANCE_LINE = "Balance line"
_BALANCE_LINES = {meaning(name) for name in ("Opening Balance", "Net Proceeds", "Payouts", "Closing Balance")}


_ABOUT_CURRENCY = re.compile(
    r"\bcurrenc(y|ies)\b|\bccy\b|العملة|\b(amounts?|values?|prices?|figures?|totals?)\b.{0,40}\bin\b", re.IGNORECASE
)


def _above(rows: list[tuple[int, dict[int, Any]]], header: int, texts: dict[int, str]) -> list[str]:
    """The lines above the table that are about the currency, such as "Currency: AED". No other line leaves this
    process."""
    found = []
    for number, cells in rows:
        if number < header:
            line = " ".join((texts[cell] if isinstance(cell, int) else cell).strip() for cell in cells.values())
            if (about := _ABOUT_CURRENCY.search(line)) and (currencies_in(line) or _names_currency(line)):
                rest = line[about.start() :][:60]  # what stands before it can be a name
                found.append(rest if currencies_in(rest) == currencies_in(line) else line[:SHOWN_CHARACTERS])
    return found[:5]


def _column_notes(table: Table, header: int, names: dict[int, str], texts: dict[int, str]) -> dict[int, list[str]]:
    """What stands in the columns for the currency: those with such a header, and those that hold nothing else."""
    found = {}
    for place, seen in table.values.items():
        is_named = _names_currency(names.get(place, "")) or meaning(names.get(place, "")) == "curr"
        left = Counter(seen)
        for number, cells in table.first:
            if number <= header and place in cells:
                cell = cells[place]
                left[cell[:SHOWN_CHARACTERS] if isinstance(cell, str) else cell] -= 1
        printed = [texts.get(cell, "") if isinstance(cell, int) else cell for cell, count in left.items() if count > 0]
        if printed and (is_named or all(map(currencies_in, printed))):
            found[place] = [text.strip()[:SHOWN_CHARACTERS] for text in printed]
    return found


_MARK = MONEY_MARK.pattern
_PRICE = re.compile(
    rf"({_MARK})?\s?[-+(]?\s?({_MARK})?\s?[0-9][0-9, ]*([.,][0-9]+)?\s?\)?(\s?({_MARK}|CR|DR))?-?", re.IGNORECASE
)
_DATE = re.compile(
    r"[0-9]{1,4}([-/.])([0-9]{1,2}|[A-Za-z]{3,9})\1[0-9]{2,4}\b.*|[0-9]{1,2} [A-Za-z]{3,9},? [0-9]{4}\b.*"
)


def _looks_like(cells: list[str]) -> str:
    """One of five words about a column, from its first rows. It helps to match columns by hand, and says no value."""
    if not cells:
        return "empty"

    def most(kind: Callable[[str], Any]) -> bool:
        return sum(bool(kind(cell)) for cell in cells) * 5 >= len(cells) * 4

    if most(_DATE.fullmatch):
        return "date"
    if most(_PRICE.fullmatch):
        is_price = any(re.search(r"[.,][0-9]|^[-(]", cell) or MONEY_MARK.search(cell) for cell in cells)
        return "amount" if is_price else "number"
    return "text"


def _describe(
    name: str | None,
    table: Table,
    header: tuple[int, dict[int, str]],
    texts: dict[int, str] | None = None,
    *,
    hidden: bool = False,
    formulas: int = 0,
) -> dict[str, Any]:
    number, names = header
    width = max(names, default=0)
    columns: dict[int, list[str]] = {place: [] for place in range(1, width + 1)}
    for row, cells in table.first:
        for place, cell in cells.items():
            if row > number and place in columns:
                columns[place].append(((texts or {})[cell] if isinstance(cell, int) else cell)[:60].strip())
    return {
        "name": name,
        "is_hidden": hidden,
        "rows": table.rows,
        "columns": table.columns,
        "header_row": number or None,
        "headers": [names.get(i, "")[:SHOWN_CHARACTERS] for i in range(1, width + 1)],
        "looks_like": [_looks_like(columns[place]) for place in columns],
        "formula_cells": formulas,
        "currency_notes": {
            "above": _above(table.first, number, texts or {}),
            "columns": _column_notes(table, number, names, texts or {}),
            "marks": sorted(
                {
                    mark
                    for place in columns
                    if _looks_like(columns[place]) == "amount"
                    for cell in columns[place]
                    for mark in MONEY_MARK.findall(cell)
                }
            )[:FEW_VALUES],
        },
    }


def _require_a_table(sheets: list[dict[str, Any]]) -> None:
    if not any(sheet["columns"] >= 2 for sheet in sheets):
        raise Refused("no_table")


# CSV


def encoding_of(start: bytes) -> str:
    """UTF-8, unless the first bytes say or show UTF-16. No other one is guessed, because that could change names."""
    if start.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    if start.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    even, odd = start[0::2].count(0), start[1::2].count(0)  # headers are Latin letters, so every other byte is zero
    if len(start) >= 16 and max(even, odd) * 4 > len(start) and min(even, odd) == 0:
        return "utf-16-le" if odd else "utf-16-be"
    return "utf-8"


class _Lines:
    def __init__(self, text: io.TextIOWrapper, notes: set[str]) -> None:
        self._text, self._notes = text, notes

    def __iter__(self) -> Iterator[str]:
        self._text.seek(0)
        for line in self._text:
            if "\0" in line:
                raise Refused("not_text")
            if NO_LETTER in line:
                self._notes.add("letters_lost")
            yield line


def _filled(row: list[str]) -> dict[int, str]:
    return {position: cell for position, cell in enumerate(row, start=1) if cell and not cell.isspace()}


def _delimiter(sample: str) -> str:
    """The one that gives the most rows the same number of columns. A comma in an amount does so only by chance."""

    def score(delimiter: str) -> int:
        widths: Counter[int] = Counter()
        try:
            for row in itertools.islice(csv.reader(io.StringIO(sample, newline=""), delimiter=delimiter), HEADER_ROWS):
                widths[len(row)] += 1
        except csv.Error:  # a field that is too long, often because this is the wrong delimiter
            pass
        return max((rows * (width - 1) for width, rows in widths.items()), default=0)

    return max(",;\t|", key=score)


def _is_sound(lines: Iterable[str], delimiter: str) -> bool:
    """Whether the quotes of the file are in order. One that is never closed would swallow all rows until the next."""
    width = 0
    try:
        for row in csv.reader(lines, delimiter=delimiter, strict=True):
            width = max(width, len(row))
            for cell in row:
                if "\n" in cell and width >= 4:
                    if any(line.count(delimiter) >= width - 1 for line in cell.split("\n")):
                        return False
    except csv.Error:
        return False
    return True


def _line_by_line(lines: Iterable[str], delimiter: str) -> Iterator[list[str]]:
    """For a file with a quote out of place. Such a line is given as broken, because its cells may have moved."""
    for line in lines:
        try:
            yield next(csv.reader([line], delimiter=delimiter, strict=True), [])
        except csv.Error as error:
            if "field larger" in str(error):
                raise Refused("cell_too_long") from None
            yield [NO_LETTER]


def _unwrapped(rows: Iterator[list[str]], delimiter: str) -> Iterator[list[str]]:
    """Some programs put a whole row in quotes, which makes it one cell. It is opened only if that gives exactly as many
    columns as the table has. A sentence with commas is left alone."""
    width = 0
    for row in rows:
        if len(row) == 1 and width >= 4 and delimiter in row[0]:
            inner = next(csv.reader([row[0]], delimiter=delimiter), [])
            if len(inner) == width:
                row = inner
        width = max(width, len(row))
        yield row


@contextmanager
def _csv_rows(file: BinaryIO, notes: set[str]) -> Iterator[tuple[str, str, Iterator[tuple[int, dict[int, str]]]]]:
    """The encoding, the delimiter, and the number and filled cells of each row."""
    csv.field_size_limit(MAX_CELL)
    encoding = encoding_of(file.read(1024))
    file.seek(0)
    text = io.TextIOWrapper(file, encoding=encoding, errors="replace", newline="")
    try:
        delimiter = _delimiter(text.read(_CHUNK))
        lines = _Lines(text, notes)
        if _is_sound(lines, delimiter):
            rows: Iterator[list[str]] = csv.reader(lines, delimiter=delimiter, strict=True)
        else:
            notes.add("broken_rows")
            rows = _line_by_line(lines, delimiter)
        numbered = enumerate(_unwrapped(rows, delimiter), start=1)
        yield encoding, delimiter, ((number, _filled(row)) for number, row in numbered)
    except UnicodeError:  # a UTF-16 file that ends in the middle of a letter
        raise Refused("broken_file") from None


def inspect_csv(file: BinaryIO, known: frozenset[str] = frozenset()) -> dict[str, Any]:
    table = Table()
    notes: set[str] = set()
    with _csv_rows(file, notes) as (encoding, delimiter, rows):
        for number, cells in rows:
            table.add(number, cells)
    sheets = [_describe(None, table, table.header(known))]
    _require_a_table(sheets)
    return {
        "encoding": encoding[:6] if encoding.startswith("utf-16") else "utf-8",
        "delimiter": delimiter,
        "sheets": sheets,
        "notes": sorted(notes),
    }


# Excel


def _local(name: str) -> str:
    return name.rpartition(" ")[2]


class Workbook:
    """The parts of an .xlsx file that are needed, read piece by piece. Formulas are counted and never worked out."""

    def __init__(self, file: BinaryIO) -> None:
        try:
            self._zip = zipfile.ZipFile(file)
        except (zipfile.BadZipFile, NotImplementedError, ValueError, OSError):
            raise Refused("broken_file") from None
        self._read = 0
        self.dates_from_1904 = False
        self.notes: set[str] = set()
        self._check_entries(self._zip.infolist())

    def _check_entries(self, entries: list[zipfile.ZipInfo]) -> None:
        if len(entries) > MAX_ENTRIES:
            raise Refused("too_many_parts")
        names = [entry.filename for entry in entries]
        if len({name.lower() for name in names}) != len(names):
            raise Refused("broken_file")
        for entry in entries:
            name = entry.filename.lower()
            if "\\" in name or name.startswith("/") or ".." in name.split("/"):
                raise Refused("unsafe_path")
            if entry.flag_bits & 0x1:
                raise Refused("has_password")
            if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise Refused("broken_file")
            if "vbaproject" in name or "/macrosheets/" in name or "/activex/" in name:
                raise Refused("has_macros")
            # Neither is ever opened. The cells hold the values that were saved with the file.
            if "/embeddings/" in name or name.endswith((".zip", ".xlsx", ".xlsm", ".xls", ".gz", ".7z", ".rar")):
                self.notes.add("files_inside")
            if "/externallinks/" in name or name.endswith("/connections.xml"):
                self.notes.add("outside_links")

    def _chunks(self, name: str) -> Iterator[bytes]:
        try:
            entry = self._zip.getinfo(name)
            size = 0
            with self._zip.open(entry) as part:
                while chunk := part.read(_CHUNK):
                    size += len(chunk)
                    self._read += len(chunk)
                    # Counted here, because the sizes that the file states about itself can be false.
                    if self._read > MAX_UNCOMPRESSED or size > max(RATIO_FLOOR, entry.compress_size * MAX_RATIO):
                        raise Refused("expands_too_much")
                    yield chunk
        except (KeyError, zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, OSError):
            raise Refused("broken_file") from None

    def parse(
        self,
        name: str,
        start: Callable[[str, dict[str, str]], None],
        end: Callable[[str], None] | None = None,
        text: Callable[[str], None] | None = None,
    ) -> None:
        """Names lose their namespace. A document type is refused, and without one there are no entities to expand."""

        def refuse(*_: object) -> NoReturn:
            raise Refused("broken_file")

        parser = expat.ParserCreate(namespace_separator=" ")
        parser.StartDoctypeDeclHandler = refuse
        parser.StartElementHandler = lambda tag, attributes: start(
            _local(tag), {_local(key): value for key, value in attributes.items()}
        )
        if end:
            parser.EndElementHandler = lambda tag: end(_local(tag))
        if text:
            parser.CharacterDataHandler = text
        try:
            for chunk in self._chunks(name):
                parser.Parse(chunk, False)
            parser.Parse(b"", True)
        except expat.ExpatError:
            raise Refused("broken_file") from None

    def relations(self, part: str) -> dict[str, tuple[str, str]]:
        """Id to type and full name of the target. A target outside the file is left out and never followed."""
        folder, base = posixpath.split(part)
        found: dict[str, tuple[str, str]] = {}

        def start(tag: str, attributes: dict[str, str]) -> None:
            if tag == "Relationship" and attributes.get("TargetMode", "").lower() != "external":
                target = posixpath.normpath(posixpath.join("/", folder, attributes.get("Target", ""))).lstrip("/")
                found[attributes.get("Id", "")] = (attributes.get("Type", "").rpartition("/")[2], target)

        self.parse(posixpath.join(folder, "_rels", f"{base}.rels"), start)
        return found

    def refuse_macros(self) -> None:
        def start(_: str, attributes: dict[str, str]) -> None:
            kind = attributes.get("ContentType", "").lower()
            if "macroenabled" in kind or "vbaproject" in kind:
                raise Refused("has_macros")

        self.parse("[Content_Types].xml", start)

    def sheets(self) -> tuple[list[tuple[str, str, bool]], str | None]:
        """The name, part and visibility of each sheet, and the part with the shared texts."""
        main = [target for kind, target in self.relations("").values() if kind == "officeDocument"]
        if len(main) != 1:
            raise Refused("broken_file")
        parts = self.relations(main[0])
        found: list[tuple[str, str, bool]] = []

        def start(tag: str, attributes: dict[str, str]) -> None:
            if tag == "workbookPr":
                self.dates_from_1904 = attributes.get("date1904") in ("1", "true")
            if tag != "sheet":
                return
            kind, target = parts.get(attributes.get("id", ""), ("", ""))
            if kind == "worksheet":  # a chart sheet has no cells
                found.append((attributes.get("name", ""), target, attributes.get("state", "visible") != "visible"))
            elif "macro" in kind.lower():
                raise Refused("has_macros")
            elif not kind:
                raise Refused("broken_file")
            if len(found) > MAX_SHEETS:
                raise Refused("too_many_sheets")

        self.parse(main[0], start)
        shared = [target for kind, target in parts.values() if kind == "sharedStrings"]
        return found, shared[0] if shared else None

    def shared_texts(self, part: str | None, wanted: set[int]) -> dict[int, str]:
        """Keeps only the wanted ones, because there can be millions."""
        if not wanted:
            return {}
        if part is None:
            raise Refused("broken_file")
        reader = _SharedTexts(wanted)
        self.parse(part, reader.start, reader.end, reader.text)
        if wanted - reader.found.keys():
            raise Refused("broken_file")
        return reader.found

    def all_shared_texts(self, part: str | None) -> dict[int, str]:
        if part is None:
            return {}
        reader = _SharedTexts(None)
        self.parse(part, reader.start, reader.end, reader.text)
        return reader.found


class _Text:
    """Collects the text of one cell, which arrives in pieces."""

    def __init__(self) -> None:
        self._pieces: list[str] = []
        self._length = 0
        self.is_open = False

    def reset(self) -> None:
        self._pieces.clear()
        self._length = 0

    def text(self, piece: str) -> None:
        if self.is_open:
            self._length += len(piece)
            if self._length > MAX_CELL:
                raise Refused("cell_too_long")
            self._pieces.append(piece)

    @property
    def value(self) -> str:
        return "".join(self._pieces)


class _SharedTexts(_Text):
    def __init__(self, wanted: set[int] | None) -> None:  # None for all of them
        super().__init__()
        self.found: dict[int, str] = {}
        self._wanted = wanted
        self._index = 0
        self._phonetic = 0

    def start(self, tag: str, _: dict[str, str]) -> None:
        if tag == "si":
            self.reset()
        elif tag == "rPh":  # a reading aid for Japanese, not part of the text
            self._phonetic += 1
        self.is_open = tag == "t" and not self._phonetic

    def end(self, tag: str) -> None:
        self.is_open = False
        if tag == "rPh":
            self._phonetic -= 1
        elif tag == "si":
            if self._wanted is None or self._index in self._wanted:
                self.found[self._index] = self.value if self._wanted is None else self.value[:SHOWN_CHARACTERS]
            self._index += 1


_REFERENCE = re.compile(r"([A-Z]{1,3})[0-9]{1,7}")


def _column(reference: str) -> int:
    match = _REFERENCE.fullmatch(reference)
    if not match:
        raise Refused("broken_file")
    position = 0
    for letter in match[1]:
        position = position * 26 + ord(letter) - 64
    return position


# Formulas. Excel saves the result next to a formula, but other programs often leave it out.

UNSOLVED = "#FORMULA"  # printed for a formula without a saved result that is more than simple arithmetic in its row
_MAX_FORMULA = 200
_MAX_DEPTH = 20
_MAX_STEPS = 1000  # formulas for one row. A few that use each other twice could take forever
_SUMS = Context(prec=28, rounding=ROUND_HALF_UP)
_AS_EXCEL = Context(prec=15, rounding=ROUND_HALF_UP)
_TOKENS = re.compile(
    r"\s*(?:(?P<number>[0-9]+(?:\.[0-9]+)?)|(?P<cell>\$?[A-Z]{1,3}\$?[0-9]{1,7})(?![A-Z0-9(])|(?P<name>SUM|ROUND)(?=\()"
    r"|(?P<sign>[-+*/(),:]))",
    re.ASCII,
)


class _Unsolved(Exception):
    pass


class Formulas:
    """Works out + - * / SUM and ROUND over cells of the same row, with decimals. Nothing else, and nothing is run."""

    def __init__(self, row: int, cells: dict[int, str | int], numbers: set[int], formulas: dict[int, str]) -> None:
        self._row, self._cells, self._numbers, self._formulas = row, cells, numbers, formulas
        self._depth = self._steps = 0

    def solve(self, position: int) -> str:
        self._depth = 0
        try:
            value = _AS_EXCEL.plus(self._formula(self._formulas[position]))
            return format(value, "f") if value.adjusted() < 40 else UNSOLVED
        except (_Unsolved, DecimalException, KeyError):
            return UNSOLVED

    def _formula(self, text: str) -> Decimal:
        self._depth += 1
        self._steps += 1
        if (
            self._depth > _MAX_DEPTH or self._steps > _MAX_STEPS or len(text) > _MAX_FORMULA
        ):  # also ends a formula that needs itself
            raise _Unsolved
        tokens: list[tuple[str, str]] = []
        place = 0
        text = text.strip().upper()
        while place < len(text):
            match = _TOKENS.match(text, place)
            if match is None or match.lastgroup is None:
                raise _Unsolved
            tokens.append((match.lastgroup, match[match.lastgroup]))
            place = match.end()
        tokens.reverse()  # the next one is the last
        value = self._sum(tokens)
        if tokens:
            raise _Unsolved
        self._depth -= 1
        return value

    @staticmethod
    def _next(tokens: list[tuple[str, str]], *wanted: str) -> str | None:
        return tokens.pop()[1] if tokens and tokens[-1][1] in wanted else None

    def _need(self, tokens: list[tuple[str, str]], wanted: str) -> None:
        if not self._next(tokens, wanted):
            raise _Unsolved

    def _sum(self, tokens: list[tuple[str, str]]) -> Decimal:
        value = self._product(tokens)
        while sign := self._next(tokens, "+", "-"):
            other = self._product(tokens)
            value = _SUMS.add(value, other) if sign == "+" else _SUMS.subtract(value, other)
        return value

    def _product(self, tokens: list[tuple[str, str]]) -> Decimal:
        value = self._one(tokens)
        while sign := self._next(tokens, "*", "/"):
            other = self._one(tokens)
            value = _SUMS.multiply(value, other) if sign == "*" else _SUMS.divide(value, other)
        return value

    def _one(self, tokens: list[tuple[str, str]]) -> Decimal:
        negative = False
        while sign := self._next(tokens, "+", "-"):
            negative ^= sign == "-"
        if not tokens:
            raise _Unsolved
        kind, text = tokens.pop()
        if kind == "number":
            value = Decimal(text)
        elif kind == "cell":
            value = self._cell(self._place(text)) or Decimal(0)
        elif text == "(":
            value = self._sum(tokens)
            self._need(tokens, ")")
        elif kind == "name":
            self._need(tokens, "(")
            value = self._add_up(tokens) if text == "SUM" else self._round(tokens)
            self._need(tokens, ")")
        else:
            raise _Unsolved
        return -value if negative else value

    def _round(self, tokens: list[tuple[str, str]]) -> Decimal:
        value = self._sum(tokens)
        self._need(tokens, ",")
        kind, digits = tokens.pop() if tokens else ("", "")
        if kind != "number" or digits not in ("0", "1", "2", "3", "4"):
            raise _Unsolved
        return value.quantize(Decimal(1).scaleb(-int(digits)), context=_SUMS)

    def _add_up(self, tokens: list[tuple[str, str]]) -> Decimal:
        value = Decimal(0)
        while True:
            if len(tokens) >= 3 and tokens[-1][0] == "cell" and tokens[-2][1] == ":" and tokens[-3][0] == "cell":
                first, _, last = (tokens.pop()[1] for _ in range(3))
                for place in range(self._place(first), self._place(last) + 1):
                    if place in self._formulas or place in self._numbers:  # SUM leaves out texts
                        value = _SUMS.add(value, self._cell(place) or Decimal(0))
            else:
                value = _SUMS.add(value, self._sum(tokens))
            if not self._next(tokens, ","):
                return value

    def _place(self, cell: str) -> int:
        cell = cell.replace("$", "")
        letters = cell.rstrip("0123456789")
        if int(cell[len(letters) :]) != self._row:  # the other rows are not kept
            raise _Unsolved
        return _column(cell)

    def _cell(self, place: int) -> Decimal | None:
        if place in self._formulas and place not in self._cells:
            return self._formula(self._formulas[place])
        cell = self._cells.get(place)
        if cell is None:
            return None
        if place not in self._numbers or not isinstance(cell, str) or len(cell) > 40:
            raise _Unsolved
        return _AS_EXCEL.create_decimal(cell)


class _Sheet(_Text):
    """A cell is kept as its text, or as a number that points into the shared texts."""

    def __init__(self) -> None:
        super().__init__()
        self.table = Table()
        self.formulas = 0
        self.numbers: set[int] = set()  # the cells of this row that Excel stores as a number
        self.unsolved: dict[int, str] = {}  # the formulas of this row that have no saved result
        self._row = 0
        self._cells: dict[int, str | int] = {}
        self._position = 0
        self._kind = ""
        self._formula: _Text | None = None

    def start(self, tag: str, attributes: dict[str, str]) -> None:
        self.is_open = False
        if tag == "c":
            self.reset()
            self._formula = None
            reference = attributes.get("r")
            self._position = _column(reference) if reference else self._position + 1
            self._kind = attributes.get("t", "n")
        elif tag == "v" or (tag == "t" and self._kind == "inlineStr"):
            self.is_open = True
        elif tag == "f":
            self.formulas += 1
            self._formula = _Text()
            self._formula.is_open = True
        elif tag == "row":
            number = attributes.get("r", str(self._row + 1))
            if not (number.isascii() and number.isdigit() and len(number) <= 7):
                raise Refused("broken_file")
            self._row = int(number)
            self._cells = {}
            self.numbers = set()
            self.unsolved = {}
            self._position = 0

    def text(self, piece: str) -> None:
        if self._formula and self._formula.is_open:
            self._formula.text(piece)
        else:
            super().text(piece)

    def end(self, tag: str) -> None:
        self.is_open = False
        if self._formula:
            self._formula.is_open = False
        if tag == "c":
            value = self.value
            if not value or value.isspace():
                if self._formula:
                    self.unsolved[self._position] = self._formula.value
                return
            if self._kind == "s":
                if not (value.isascii() and value.isdigit() and len(value) <= 9):
                    raise Refused("broken_file")
                self._cells[self._position] = int(value)
            else:
                self._cells[self._position] = value
                if self._kind == "n":
                    self.numbers.add(self._position)
        elif tag == "row":
            self.row_done(self._row, self._cells)

    def row_done(self, number: int, cells: dict[int, str | int]) -> None:
        self.table.add(number, cells)


def inspect_xlsx(file: BinaryIO, known: frozenset[str] = frozenset()) -> dict[str, Any]:
    workbook = Workbook(file)
    workbook.refuse_macros()
    parts, shared = workbook.sheets()
    read: list[tuple[str, bool, _Sheet]] = []
    for name, part, hidden in parts:
        sheet = _Sheet()
        workbook.parse(part, sheet.start, sheet.end, sheet.text)
        read.append((name, hidden, sheet))
    first = [cells for _, _, sheet in read for _, cells in sheet.table.first]
    wanted = {cell for row in first for cell in row.values() if isinstance(cell, int)}
    few = [seen for _, _, sheet in read for seen in sheet.table.values.values() if seen]
    texts = workbook.shared_texts(shared, wanted | {cell for seen in few for cell in seen if isinstance(cell, int)})
    sheets = [
        _describe(
            name[:SHOWN_CHARACTERS],
            sheet.table,
            sheet.table.header(known, texts),
            texts,
            hidden=hidden,
            formulas=sheet.formulas,
        )
        for name, hidden, sheet in read
    ]
    _require_a_table(sheets)
    return {"encoding": None, "delimiter": None, "sheets": sheets, "notes": sorted(workbook.notes)}


# Rows


class Picked:
    """Prints the wanted columns of the rows below the header. A number from Excel is printed as [text]."""

    def __init__(self, output: BinaryIO) -> None:
        self._output = output
        self._size = 0
        self.rows = 0

    def write(self, value: Any) -> None:
        line = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "surrogatepass") + b"\n"
        self._size += len(line)
        if self._size > MAX_ROWS_OUTPUT - 1024:  # leaves room for the last line
            raise Refused("too_many_rows")
        self._output.write(line)

    def row(self, pick: dict[str, Any], number: int, cells: dict[int, Any]) -> None:
        if number > pick["header_row"] and cells:
            self.rows += 1
            self.write([pick["sheet"], number, [cells.get(column) for column in pick["columns"]]])


class _PickedSheet(_Sheet):
    def __init__(self, picked: Picked, pick: dict[str, Any], texts: dict[int, str]) -> None:
        super().__init__()
        self._picked, self._pick, self._texts = picked, pick, texts

    def row_done(self, number: int, cells: dict[int, str | int]) -> None:
        shown: dict[int, Any] = {}
        if self.unsolved:
            formulas = Formulas(number, cells, self.numbers, self.unsolved)
            for position in self.unsolved.keys() & set(self._pick["columns"]):
                value = formulas.solve(position)
                shown[position] = value if value == UNSOLVED else [value]
        for position, cell in cells.items():
            if isinstance(cell, int):
                if cell not in self._texts:
                    raise Refused("broken_file")
                shown[position] = self._texts[cell]
            else:
                shown[position] = [cell] if position in self.numbers else cell
        self._picked.row(self._pick, number, shown)


def print_rows(file_type: str, file: BinaryIO, picks: list[dict[str, Any]], output: BinaryIO) -> None:
    """The last line is an object, all others are lists. Without it, the caller must not trust the rows."""
    picked = Picked(output)
    end: dict[str, Any] = {"problem": None, "dates_from_1904": False}
    try:
        if file_type == "csv":
            (pick,) = picks
            with _csv_rows(file, set()) as (_, _, rows):
                for number, cells in rows:
                    is_broken = cells == {1: NO_LETTER}
                    picked.row(pick, number, dict.fromkeys(pick["columns"], NO_LETTER) if is_broken else cells)
        else:
            workbook = Workbook(file)
            parts, shared = workbook.sheets()
            end["dates_from_1904"] = workbook.dates_from_1904
            texts = workbook.all_shared_texts(shared)
            for pick in picks:
                sheet = _PickedSheet(picked, pick, texts)
                workbook.parse(parts[pick["sheet"]][1], sheet.start, sheet.end, sheet.text)
    except Refused as refusal:
        end["problem"] = refusal.code
    except (MemoryError, RecursionError):
        end["problem"] = "too_complex"
    output.write(json.dumps(end | {"rows": picked.rows}).encode() + b"\n")


INSPECTORS: dict[str, Callable[[BinaryIO, frozenset[str]], dict[str, Any]]] = {"csv": inspect_csv, "xlsx": inspect_xlsx}


def inspect(file_type: str, file: BinaryIO, known: frozenset[str] = frozenset()) -> dict[str, Any]:
    try:
        return {"problem": None} | INSPECTORS[file_type](file, known)
    except Refused as refusal:
        return {"problem": refusal.code}
    except (MemoryError, RecursionError):
        return {"problem": "too_complex"}


def main(arguments: Iterable[str]) -> None:
    file_type, *options = arguments
    chosen = {
        name: json.loads(options.pop(options.index(name) + 1)) for name in ("--rows", "--known") if name in options
    }
    options = [option for option in options if option not in chosen]
    picks = chosen.get("--rows")
    output = sys.stdout.buffer
    for encoding in ("utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "cp437"):
        codecs.lookup(encoding)  # loads it, which is no longer possible afterwards
    if options != ["--without-limits"]:  # the caller allows it only for development on a computer that is not Linux
        _limit_resources(MAX_OUTPUT if picks is None else MAX_ROWS_OUTPUT)
        _limit_system_calls()
    output.write(b"ready\n")
    output.flush()
    if picks is None:
        output.write(json.dumps(inspect(file_type, sys.stdin.buffer, frozenset(chosen.get("--known", ())))).encode())
    else:
        print_rows(file_type, sys.stdin.buffer, picks, output)
    output.flush()


if __name__ == "__main__":
    main(sys.argv[1:])
