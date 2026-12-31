"""Runs inspect_worker.py, and treats its answer with the same suspicion as the file."""

import json
import logging
import os
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, BinaryIO, Literal, get_args

from pydantic import BaseModel, Field, ValidationError

from app.inspect_worker import (
    FEW_VALUES,
    MAX_COLUMNS,
    MAX_OUTPUT,
    MAX_ROWS,
    MAX_SECONDS,
    MAX_SHEETS,
    SHOWN_CHARACTERS,
)
from app.reports import KNOWN_HEADERS, ReportType

logger = logging.getLogger(__name__)

WORKER = Path(__file__).with_name("inspect_worker.py")

Problem = Literal[
    "has_password",
    "has_macros",
    "unsafe_path",
    "expands_too_much",
    "too_many_parts",
    "too_many_sheets",
    "too_many_rows",
    "too_many_columns",
    "cell_too_long",
    "too_complex",
    "too_slow",
    "not_text",
    "no_table",
    "broken_file",
]
PROBLEMS: dict[Problem, str] = {
    "has_password": "This file has a password. Save it without one.",
    "has_macros": "This file has macros. Save it as a plain .xlsx or CSV file.",
    "unsafe_path": "This file is built in an unsafe way. Download it from the marketplace again.",
    "expands_too_much": "This file becomes far too large when it is opened.",
    "too_many_parts": "This file has too many parts. Save the table alone.",
    "too_many_sheets": f"This file has more than {MAX_SHEETS} sheets.",
    "too_many_rows": f"This file has more than {MAX_ROWS:,} rows. Download a shorter period.",
    "too_many_columns": f"This file has more than {MAX_COLUMNS} columns.",
    "cell_too_long": "A cell in this file is too long.",
    "too_complex": "This file is too complex to open.",
    "too_slow": "This file takes too long to open. Download a shorter period.",
    "not_text": "This is not a CSV file.",
    "no_table": "No table with at least two columns was found in this file.",
    "broken_file": "This file is damaged or incomplete. Download it from the marketplace again.",
}
assert set(PROBLEMS) == set(get_args(Problem))

Note = Literal[
    "letters_lost",
    "broken_rows",
    "outside_links",
    "files_inside",
    "day_first",
    "month_first",
    "currency_unread",
    "fees_positive",
]
"""Something odd about a file that was read all the same."""
NOTES: dict[Note, str] = {
    "letters_lost": "Some letters could not be read, because the file is not in UTF-8. Rows that need them are held.",
    "broken_rows": "Some rows have a quotation mark in the wrong place. They are held, and the others are read.",
    "outside_links": "The workbook points to other files. They were not opened, and the saved values were read.",
    "files_inside": "The workbook has other files inside it. They were not opened.",
    "day_first": "Dates such as 01/02/2026 were read with the day first, as in the UAE.",
    "month_first": "Dates such as 01/02/2026 were read with the month first, as you chose.",
    "currency_unread": "The currency column has text that names no currency. Those rows were read in the currency you "
    "confirm. Check that this is right.",
    "fees_positive": "This file prints fees without a minus sign. They were read as amounts taken from the payout.",
}
assert set(NOTES) == set(get_args(Note))


class InspectionUnavailable(Exception):
    """The fault is on this side. It says nothing about the file."""


ColumnLook = Literal["empty", "amount", "number", "date", "text"]


type Text = Annotated[str, Field(max_length=SHOWN_CHARACTERS)]


class CurrencyNotes(BaseModel):
    """What the worker saw about the currency, as printed. The API decides what it means (see currencies.py)."""

    above: list[Text] = Field(default=[], max_length=5)  # lines above the table
    columns: dict[int, Annotated[list[Text], Field(max_length=FEW_VALUES)]] = {}  # by position, from 1
    marks: list[Text] = Field(default=[], max_length=FEW_VALUES)  # signs at amounts, in the first rows


class Sheet(BaseModel):
    name: str | None = Field(max_length=SHOWN_CHARACTERS)  # null for a CSV file
    is_hidden: bool
    rows: int = Field(ge=0, le=MAX_ROWS)  # rows with something in them, the header included
    columns: int = Field(ge=0, le=MAX_COLUMNS)
    header_row: int | None = Field(
        ge=1, le=9_999_999
    )  # the row with known names of columns, or else a guess: the fullest of the first rows
    headers: list[str] = Field(max_length=MAX_COLUMNS)
    formula_cells: int = Field(ge=0)
    currency_notes: CurrencyNotes = Field(default_factory=lambda: CurrencyNotes(), exclude=True)
    looks_like: list[ColumnLook] = Field(default=[], max_length=MAX_COLUMNS)  # one for each header
    # The rest is ours. choices.py sets it before anything uses it, whatever the worker says
    report: ReportType | None = Field(default=None, exclude=True)
    names: list[str] = Field(default=[], exclude=True)  # the known header of each column, or "" if it is dropped
    is_used: bool = Field(default=False, exclude=True)
    is_by_hand: bool = Field(default=False, exclude=True)


class Findings(BaseModel):
    problem: Problem | None
    encoding: Literal["utf-8", "utf-16"] | None = None
    delimiter: Literal[",", ";", "\t", "|"] | None = None
    sheets: list[Sheet] = Field(default=[], max_length=MAX_SHEETS)
    notes: list[Note] = Field(default=[], max_length=len(NOTES))


def _run(
    file_type: str, file: BinaryIO, output: BinaryIO, seconds: float, arguments: list[str], *, allow_no_limits: bool
) -> Problem | None:
    """`allow_no_limits` is for development on a computer that is not Linux. Linux always has the limits."""
    options = ["--without-limits"] if allow_no_limits and sys.platform != "linux" else []
    file.seek(0)
    os.lseek(file.fileno(), 0, os.SEEK_SET)  # the worker reads the file itself, without Python's position
    try:
        process = subprocess.Popen(  # noqa: S603  (a fixed program, a type from a closed list, and our own numbers)
            [sys.executable, "-I", "-S", "-B", str(WORKER), file_type, *arguments, *options],
            stdin=file,
            stdout=output,
            stderr=subprocess.DEVNULL,  # an error text can quote a cell
            env={},
            cwd="/",
            start_new_session=True,
        )
    except OSError as error:
        logger.error("The inspection could not start: %s", type(error).__name__)
        raise InspectionUnavailable from None
    too_slow = False
    try:
        process.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        too_slow = True
    finally:
        if process.poll() is None:
            process.kill()
        code = process.wait()
    output.seek(0)
    if output.read(6) != b"ready\n":
        logger.error("The inspection could not lock itself down, exit code %s", code)
        raise InspectionUnavailable
    if too_slow or code == -24:  # SIGXCPU: its processor time ran out
        return "too_slow"
    if code != 0:
        logger.warning("The inspection stopped with exit code %s", code)
        return "broken_file"
    return None


def inspect_file(file_type: str, file: BinaryIO, seconds: float = MAX_SECONDS, *, allow_no_limits: bool) -> Findings:
    # The worker writes to a file and not to a pipe. The system then limits its size, and nothing can fill our memory.
    with tempfile.TemporaryFile() as output:
        known = ["--known", json.dumps(KNOWN_HEADERS)]
        if problem := _run(file_type, file, output, seconds, known, allow_no_limits=allow_no_limits):
            return Findings(problem=problem)
        try:
            return Findings.model_validate_json(output.read(MAX_OUTPUT))
        except ValidationError:
            logger.error("The inspection gave an answer that does not fit")
            return Findings(problem="broken_file")


class Pick(BaseModel):
    """The columns to read of one sheet. Both numbers and columns start at 1, and sheets at 0."""

    sheet: int
    header_row: int
    columns: list[int]


@dataclass(frozen=True)
class Number:
    """A cell that Excel stores as a number. `text` is what the file says, and it never becomes a float."""

    text: str


Cell = str | Number | None


class _LastLine(BaseModel):
    problem: Problem | None
    dates_from_1904: bool
    rows: int = Field(ge=0, le=MAX_ROWS * MAX_SHEETS)


class Rows:
    """The picked columns of every row. Can be gone through more than once."""

    def __init__(self, output: BinaryIO, last: _LastLine) -> None:
        self._output = output
        self._rows = last.rows
        self.dates_from_1904 = last.dates_from_1904

    def __iter__(self) -> Iterator[tuple[int, int, list[Cell]]]:
        """Sheet, row number and cells."""
        self._output.seek(6)  # after "ready"
        for _ in range(self._rows):
            sheet, number, cells = json.loads(self._output.readline())
            yield sheet, number, [Number(cell[0]) if isinstance(cell, list) else cell for cell in cells]


@contextmanager
def read_rows(
    file_type: str, file: BinaryIO, picks: list[Pick], seconds: float, *, allow_no_limits: bool
) -> Iterator[Rows | Problem]:
    with tempfile.TemporaryFile() as output:
        chosen = json.dumps([pick.model_dump() for pick in picks])
        if problem := _run(file_type, file, output, seconds, ["--rows", chosen], allow_no_limits=allow_no_limits):
            yield problem
            return
        try:
            last = _check_rows(output, picks)
        except (ValueError, TypeError):  # includes ValidationError
            logger.error("The rows of a file do not fit what was asked")
            yield "broken_file"
            return
        yield last.problem or Rows(output, last)


def _check_rows(output: BinaryIO, picks: list[Pick]) -> _LastLine:
    asked = {pick.sheet: pick for pick in picks}
    count = 0
    for line in output:
        value = json.loads(line)
        if isinstance(value, dict):
            last = _LastLine.model_validate(value)
            if last.rows != count or output.read(1):
                raise ValueError("The number of rows is wrong")
            return last
        sheet, number, cells = value
        pick = asked.get(sheet)
        if pick is None or type(number) is not int or number <= pick.header_row or len(cells) != len(pick.columns):
            raise ValueError("A row has the wrong form")
        for cell in cells:
            text = cell[0] if isinstance(cell, list) and len(cell) == 1 else cell
            if text is not None and not isinstance(text, str):
                raise ValueError("A cell has the wrong form")
        count += 1
    raise ValueError("The last line is missing")
