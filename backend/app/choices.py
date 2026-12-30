"""What each sheet of an upload is, and which of its columns are read.

A sheet with the usual headers is recognised by itself. Other names that sellers and tools use are tried next. What is
still unclear is matched by a member, once: the same headers are then recognised for that account.

Identify settles this and stores it with the upload, so that every later step reads the files in the same way. Only the
numbers of the columns and names from our own lists are stored, never a header or a value from a file.
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import date
from difflib import SequenceMatcher
from typing import Annotated
from uuid import UUID

from psycopg import Connection
from pydantic import BaseModel, Field

from app.errors import AppError
from app.inspect_worker import MAX_COLUMNS
from app.inspection import Findings, Sheet
from app.marketplace_accounts import Marketplace
from app.reports import (
    MAIN_AMOUNTS,
    ORDER_REPORTS,
    OTHER_NAMES,
    REPORTS,
    SIDE_REPORTS,
    UNIT_PRICES,
    ReportType,
    best_guess,
    fingerprint,
    has_needed,
    meaning,
    name_columns,
    recognise,
)
from app.requests import RequestBody

ROW_DATES = ("posted_on", "posted_at", "happened_on")
MAX_STORED = 60_000  # characters. The database takes 64 KB

ColumnNumber = Annotated[int, Field(ge=1, le=MAX_COLUMNS)]


class SheetChoice(RequestBody):
    """What a member says about one sheet. Sheets are counted from 1."""

    file_id: UUID
    sheet_number: Annotated[int, Field(ge=1, le=100)]
    is_used: bool = True
    # The field that each column holds, for the report of the request. Columns that are left out are dropped. Null means
    # that the app finds out by itself.
    columns: Annotated[dict[ColumnNumber, str], Field(max_length=MAX_COLUMNS)] | None = None


class StoredSheet(BaseModel):
    file_id: UUID
    sheet_number: int
    names: dict[int, str]  # column to the known header that it stands for
    is_by_hand: bool = False


class Choices(BaseModel):
    sheets: list[StoredSheet] = []
    month_first: bool = False
    replace: bool = False  # the member wants files that were saved before to be read again, whatever became of them
    period: tuple[date, date] | None = None  # for rows without any date

    def stored(self) -> str:
        text = self.model_dump_json()
        if len(text) > MAX_STORED:
            raise AppError("These files have too many sheets for one upload. Upload them separately.", 409)
        return text


# Sheets that repeat, explain or check the main one. They are read only if a member asks for it, or if the file has no
# other sheet of that kind.
_HELPERS = re.compile(
    r"summar|anomal|exception|pivot|note|read.?me|instruction|legend|dashboard|quarantin|stress|held|reject|error|"
    r"reconcil|expected|answer",
    re.IGNORECASE,
)
_Remembered = Mapping[str, tuple[ReportType, dict[int, str]]]  # by the fingerprint of the headers


def remembered_columns(connection: Connection, organization_id: UUID, account_id: UUID) -> _Remembered:
    """Layouts that a member of this organization matched by hand for this account."""
    rows = connection.execute(
        """select header_fingerprint, report_type, positions from app.column_mappings
           where organization_id = %s and marketplace_account_id = %s and positions is not null order by version""",
        [organization_id, account_id],
    ).fetchall()
    return {
        layout: (kind, {int(number): field for number, field in positions.items()})
        for layout, kind, positions in rows
        if kind in REPORTS
    }


def arrange(
    file_id: UUID,
    found: Findings,
    marketplace: Marketplace,
    said: Iterable[SheetChoice],
    wanted: ReportType | None,
    remembered: _Remembered,
) -> None:
    """Settles for each sheet of a file which report it is and which columns are read."""
    choice_of = {choice.sheet_number: choice for choice in said if choice.file_id == file_id}
    for number, sheet in enumerate(found.sheets, start=1):
        choice = choice_of.get(number)
        sheet.report, sheet.names, sheet.is_used, sheet.is_by_hand = None, [], False, False
        if choice and choice.columns is not None:
            if wanted is None:
                raise AppError("Say which report the columns belong to.", 422)
            _by_hand(sheet, wanted, choice.columns)
        elif saved := remembered.get(fingerprint(sheet.headers)):
            _by_hand(sheet, saved[0], _better_amount(sheet, *saved))
        elif kind := recognise(sheet.headers) or _good_guess(sheet, marketplace):
            sheet.report, sheet.names = kind, name_columns(kind, sheet.headers)
            _take_the_only_date(sheet, kind)
        sheet.is_used = sheet.report is not None and (choice.is_used if choice else True)
    by_kind: defaultdict[ReportType | None, list[int]] = defaultdict(list)
    for number, sheet in enumerate(found.sheets, start=1):
        if sheet.is_used:
            by_kind[sheet.report].append(number)
    for kind, numbers in by_kind.items():
        if kind and REPORTS[kind].layouts and not REPORTS[kind].signature:
            continue  # its sheets have layouts of their own, and each is a part of the report
        helpers = [n for n in numbers if n not in choice_of and _HELPERS.search(found.sheets[n - 1].name or "")]
        if len(helpers) < len(numbers):
            for number in helpers:
                found.sheets[number - 1].is_used = False


def _better_amount(sheet: Sheet, kind: ReportType, columns: dict[int, str]) -> dict[int, str]:
    """An older match can have the price of one unit as the amount, next to a column with the value of the whole row."""
    known = REPORTS[kind].known
    chosen = next((number for number, field in columns.items() if field == "amount"), None)
    if kind not in ORDER_REPORTS or not chosen or chosen > len(sheet.headers):
        return columns
    if known(sheet.headers[chosen - 1]) not in UNIT_PRICES:
        return columns
    names = name_columns(kind, sheet.headers)
    better = next((i for i, name in enumerate(names, 1) if name and REPORTS[kind].fields[name] == "amount"), chosen)
    return {number: field for number, field in columns.items() if number not in (chosen, better)} | {better: "amount"}


def _good_guess(sheet: Sheet, marketplace: Marketplace) -> ReportType | None:
    kind, is_good = best_guess(sheet.headers, marketplace)
    if not kind or not is_good:
        return None
    # A list of returns or payouts has few and common names. Amounts that nobody reads mean that it is something else.
    names = name_columns(kind, sheet.headers) if kind in SIDE_REPORTS else []
    looks = sheet.looks_like or []
    return None if any(not name and look == "amount" for name, look in zip(names, looks, strict=False)) else kind


def _take_the_only_date(sheet: Sheet, kind: ReportType) -> None:
    """If no column is known as the day of a row, and just one other holds dates, it is that one, whatever its name."""
    fields = REPORTS[kind].fields
    if any(name and fields[name] in ROW_DATES for name in sheet.names):
        return
    looks = sheet.looks_like or []
    dates = [i for i, look in enumerate(looks[: len(sheet.names)]) if look == "date" and not sheet.names[i]]
    field = next((field for field in ROW_DATES if field in fields.values()), None)
    if len(dates) == 1 and field:
        sheet.names[dates[0]] = REPORTS[kind].usual_header(field)


def _by_hand(sheet: Sheet, kind: ReportType, columns: Mapping[int, str]) -> None:
    report = REPORTS[kind]
    fields = set(report.fields.values())
    names = [""] * len(sheet.headers)
    for number, field in columns.items():
        if number > len(names) or field not in fields:
            raise AppError("A column was matched with something that this report does not have.", 422)
        known = report.known(sheet.headers[number - 1])
        # The header can say more than the field, such as a fee that includes VAT
        names[number - 1] = known if known and report.fields[known] == field else report.usual_header(field)
    if not has_needed(kind, columns.values()):
        raise AppError("Match the columns that this report cannot do without first.", 422)
    sheet.report, sheet.names, sheet.is_by_hand = kind, names, True


def settled(findings: Mapping[UUID, Findings], kind: ReportType) -> list[StoredSheet]:
    """What later steps need to read the same columns of the same sheets."""
    return [
        StoredSheet(
            file_id=file_id,
            sheet_number=number,
            names={column: name for column, name in enumerate(sheet.names, start=1) if name},
            is_by_hand=sheet.is_by_hand,
        )
        for file_id, found in findings.items()
        for number, sheet in enumerate(found.sheets, start=1)
        if sheet.is_used and sheet.report == kind
    ]


def arrange_as_stored(file_id: UUID, found: Findings, kind: ReportType, choices: Choices) -> None:
    stored = {item.sheet_number: item for item in choices.sheets if item.file_id == file_id}
    for number, sheet in enumerate(found.sheets, start=1):
        sheet.report = recognise(sheet.headers)
        if not choices.sheets:  # identified before this was stored
            sheet.names = name_columns(kind, sheet.headers) if sheet.report == kind else []
            sheet.is_used = sheet.report == kind
            continue
        sheet.is_used = number in stored
        if item := stored.get(number):
            sheet.report, sheet.is_by_hand = kind, item.is_by_hand
            sheet.names = [item.names.get(column, "") for column in range(1, len(sheet.headers) + 1)]


def used_sheets(found: Findings, kind: ReportType | None) -> list[Sheet]:
    return [sheet for sheet in found.sheets if kind and sheet.is_used and sheet.report == kind]


def is_partial(kind: ReportType, sheet: Sheet) -> bool:
    """Whether the amounts of a row can add up to something else because of the columns, and not because of the row."""
    fields = REPORTS[kind].fields
    held = {fields[name] for name in sheet.names if name}
    lacking = any(field not in held for field in MAIN_AMOUNTS.get(kind, ()))
    looks = sheet.looks_like or ["text"] * len(sheet.names)
    dropped = any(not name and look == "amount" for name, look in zip(sheet.names, looks, strict=False))
    return lacking or dropped


def suggest(sheet: Sheet, marketplace: Marketplace) -> tuple[ReportType | None, dict[int, str]]:
    """Fills in the form in which a member matches the columns. Nothing is read this way before they agree."""
    kind = sheet.report or best_guess(sheet.headers, marketplace)[0]
    if kind is None:
        return None, {}
    report = REPORTS[kind]
    found = {n: report.fields[name] for n, name in enumerate(name_columns(kind, sheet.headers), start=1) if name}
    words = {field: {meaning(name) for name in OTHER_NAMES.get(field, ())} for field in set(report.fields.values())}
    for name, field in report.fields.items():
        words[field].add(meaning(name))
    looks = sheet.looks_like or ["text"] * len(sheet.headers)
    close: list[tuple[float, int, str]] = []
    for number, (header, look) in enumerate(zip(sheet.headers, looks, strict=False), start=1):
        if number in found or not header:
            continue
        for field, names in words.items():
            if field in found.values() or (_is_amount(field) and look in ("date", "text")):
                continue
            likeness = max(SequenceMatcher(None, meaning(header), name).ratio() for name in names)
            if likeness >= 0.75:
                close.append((likeness, number, field))
    for _, number, field in sorted(close, key=lambda item: (-item[0], item[1], item[2])):
        if number not in found and field not in found.values():
            found[number] = field
    return kind, dict(sorted(found.items()))


def _is_amount(field: str) -> bool:
    return "amount" in field or field.startswith("fee_") and field != "fee_name"
