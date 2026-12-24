"""Runs inspect_worker.py, and treats its answer with the same suspicion as the file."""

import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import BinaryIO, Literal, get_args

from pydantic import BaseModel, Field, ValidationError

from app.inspect_worker import MAX_COLUMNS, MAX_OUTPUT, MAX_ROWS, MAX_SECONDS, MAX_SHEETS, SHOWN_CHARACTERS

logger = logging.getLogger(__name__)

WORKER = Path(__file__).with_name("inspect_worker.py")

Problem = Literal[
    "has_password",
    "has_macros",
    "has_external_links",
    "has_embedded_files",
    "unsafe_path",
    "expands_too_much",
    "too_many_parts",
    "too_many_sheets",
    "too_many_rows",
    "too_many_columns",
    "cell_too_long",
    "too_complex",
    "too_slow",
    "unknown_encoding",
    "not_text",
    "no_table",
    "broken_file",
]
PROBLEMS: dict[Problem, str] = {
    "has_password": "This file has a password. Save it without one.",
    "has_macros": "This file has macros. Save it as a plain .xlsx or CSV file.",
    "has_external_links": "This file takes data from other files or websites. Save the values alone.",
    "has_embedded_files": "This file has other files inside it. Save the table alone.",
    "unsafe_path": "This file is built in an unsafe way. Download it from the marketplace again.",
    "expands_too_much": "This file becomes far too large when it is opened.",
    "too_many_parts": "This file has too many parts. Save the table alone.",
    "too_many_sheets": f"This file has more than {MAX_SHEETS} sheets.",
    "too_many_rows": f"This file has more than {MAX_ROWS:,} rows. Download a shorter period.",
    "too_many_columns": f"This file has more than {MAX_COLUMNS} columns.",
    "cell_too_long": "A cell in this file is too long.",
    "too_complex": "This file is too complex to open.",
    "too_slow": "This file takes too long to open. Download a shorter period.",
    "unknown_encoding": "The letters in this file cannot be read. Save it as CSV UTF-8.",
    "not_text": "This is not a CSV file.",
    "no_table": "No table with at least two columns was found in this file.",
    "broken_file": "This file is damaged or incomplete. Download it from the marketplace again.",
}
assert set(PROBLEMS) == set(get_args(Problem))


class InspectionUnavailable(Exception):
    """The fault is on this side. It says nothing about the file."""


class Sheet(BaseModel):
    name: str | None = Field(max_length=SHOWN_CHARACTERS)  # null for a CSV file
    is_hidden: bool
    rows: int = Field(ge=0, le=MAX_ROWS)  # rows with something in them, the header included
    columns: int = Field(ge=0, le=MAX_COLUMNS)
    header_row: int | None = Field(ge=1, le=9_999_999)  # a guess: the fullest of the first rows
    headers: list[str] = Field(max_length=MAX_COLUMNS)
    formula_cells: int = Field(ge=0)


class Findings(BaseModel):
    problem: Problem | None
    encoding: Literal["utf-8", "utf-16"] | None = None
    delimiter: Literal[",", ";", "\t", "|"] | None = None
    sheets: list[Sheet] = Field(default=[], max_length=MAX_SHEETS)


def inspect_file(file_type: str, file: BinaryIO, seconds: float = MAX_SECONDS, *, allow_no_limits: bool) -> Findings:
    """`allow_no_limits` is for development on a computer that is not Linux. Linux always has the limits."""
    options = ["--without-limits"] if allow_no_limits and sys.platform != "linux" else []
    file.seek(0)
    os.lseek(file.fileno(), 0, os.SEEK_SET)  # the worker reads the file itself, without Python's position
    # The worker writes to a file and not to a pipe. The system then limits its size, and nothing can fill our memory.
    with tempfile.TemporaryFile() as output:
        try:
            process = subprocess.Popen(  # noqa: S603  (a fixed program, and a type from a closed list)
                [sys.executable, "-I", "-S", "-B", str(WORKER), file_type, *options],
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
            code = process.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            too_slow = True
        finally:
            if process.poll() is None:
                process.kill()
            code = process.wait()
        output.seek(0)
        ready, _, answer = output.read(MAX_OUTPUT).partition(b"\n")

    if ready != b"ready":
        logger.error("The inspection could not lock itself down, exit code %s", code)
        raise InspectionUnavailable
    if too_slow or code == -24:  # SIGXCPU: its processor time ran out
        return Findings(problem="too_slow")
    if code != 0:
        logger.warning("The inspection stopped with exit code %s", code)
        return Findings(problem="broken_file")
    try:
        return Findings.model_validate_json(answer)
    except ValidationError:
        logger.error("The inspection gave an answer that does not fit")
        return Findings(problem="broken_file")
