"""Which currency the files of an upload are in, and which one a page shows.

An upload has one currency. The app finds it in the files, and a member confirms it: nothing is saved before. If the
files name none, or several, the member is asked. Rows of any other currency are held, and never added up with the rest.
A page, an export and a check show one currency at a time. The app has no exchange rates and converts nothing.

`upload_batches.currency` says what an upload is in now, and every query asks that column. The currency next to an
amount is what it was at the moment of saving. So a correction is one change in one place, moves no amount, and cannot
make a report count twice.
"""

import re
from collections.abc import Iterable, Sequence
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from psycopg import Cursor
from psycopg.rows import dict_row
from pydantic import AfterValidator, BaseModel, StringConstraints

from app.inspect_worker import CURRENCIES, THREE_DECIMALS, currencies_in
from app.inspection import Sheet
from app.reports import REPORTS, ReportType
from app.sessions import CurrentMember

# What an organization starts with, before anything is saved. Its marketplaces pay out in the UAE.
FIRST_CURRENCY = "AED"
MAX_NOTE = 200
_AMOUNTS = {"amount_ex_vat", "fee_total", "fee_vat", "unit_cost"}  # and every field whose name ends with "amount"


def _known(code: str) -> str:
    if code in THREE_DECIMALS:
        raise ValueError(f"is not possible yet. {code} has three decimals, and the app keeps two")
    if code not in CURRENCIES:
        raise ValueError('must be a currency code of ISO 4217, such as "USD"')
    return code


CurrencyCode = Annotated[
    str, StringConstraints(strip_whitespace=True, to_upper=True, pattern="^[A-Za-z]{3}$"), AfterValidator(_known)
]
AskedCurrency = Annotated[CurrencyCode | None, Query(description="Left out, it is the currency saved last")]


# What the files say

Found = Literal[
    "clear",  # every sheet with amounts names the same one
    "missing",  # none of them names one
    "partly",  # some name one, and others none
    "unclear",  # a sign such as $, which several currencies have
    "mixed",  # more than one
    "not_possible",  # one that the app cannot keep
    "no_amounts",  # there is nothing to add up
]


class CurrencyFound(BaseModel):
    found: Found
    codes: list[str]  # those that the files name, or that the sign can mean
    suggested: str | None  # to fill in the question with. Never used without a member's word
    note: str | None  # what the files say, as printed. Shown, and never used in a calculation
    is_unread: bool  # some of that names no currency


def _header_codes(sheet: Sheet) -> set[str]:
    """Such as "Amount (AED)"."""
    return {
        found[0]
        for name, header in zip(sheet.names, sheet.headers, strict=False)
        if name and "currency" not in name and len(found := currencies_in(header)) == 1
    }


def has_amounts(kind: ReportType, sheet: Sheet) -> bool:
    """False for a list of returned items, and for an export of orders or stock without any amounts."""
    kept = [REPORTS[kind].fields[name] for name in sheet.names if name]
    return sheet.rows > 1 and any(field in _AMOUNTS or field.endswith("amount") for field in kept)


def _of_sheet(kind: ReportType, sheet: Sheet) -> tuple[set[str], set[str], list[str], bool]:
    """What it names, what its signs can mean, the texts, and whether one of them names no currency."""
    fields = REPORTS[kind].fields
    columns = [i for i, name in enumerate(sheet.names, start=1) if name and fields[name] == "currency"]
    printed = [text for i in columns for text in sheet.currency_notes.columns.get(i, [])]
    said = [(text, currencies_in(text)) for text in printed]
    is_unread = any(not meant for text, meant in said if not _is_blank(text))
    if not any(meant for _, meant in said):  # the column is not there, is empty, or says nothing of use
        above = [(text, currencies_in(text)) for text in sheet.currency_notes.above]
        is_unread |= any(not meant for _, meant in above)
        said += above
        said += [(mark, currencies_in(mark)) for mark in sheet.currency_notes.marks]
    # A column that a member matched by hand can be the wrong one, and then its texts can be names
    texts = [text for text, meant in said if meant or not sheet.is_by_hand]
    clear = {meant[0] for _, meant in said if len(meant) == 1} | _header_codes(sheet)
    return clear, {code for _, meant in said if len(meant) > 1 for code in meant}, texts, is_unread


def find_currency(kind: ReportType, files: Iterable[Sequence[Sheet]]) -> CurrencyFound:
    """`files` has the sheets of each file that are this report. One sheet can speak for the others of its file."""
    clear: list[str] = []
    vague: list[str] = []
    notes: list[str] = []
    is_unread, silent, asked = False, 0, 0
    for sheets in files:
        with_amounts = [sheet for sheet in sheets if has_amounts(kind, sheet)]
        named = False
        for sheet in with_amounts:
            own, maybe, texts, some_unread = _of_sheet(kind, sheet)
            named = named or bool(own or maybe)
            clear += sorted(own)
            vague += [] if own else sorted(maybe, key=lambda code: (code != "USD", code))
            notes += texts
            is_unread |= some_unread
        asked += bool(with_amounts)
        silent += bool(with_amounts) and not named
    codes, unsure = list(dict.fromkeys(clear)), list(dict.fromkeys(vague))
    found: Found = (
        "no_amounts" if not asked
        else "mixed" if len(codes) > 1
        else "unclear" if unsure
        else "missing" if not codes
        else "not_possible" if codes[0] in THREE_DECIMALS
        else "partly" if silent
        else "clear"
    )  # fmt: skip
    candidates = codes if found == "mixed" else list(dict.fromkeys([*codes, *unsure]))
    possible = [code for code in candidates if code in CURRENCIES]
    return CurrencyFound(
        found=found,
        codes=candidates,
        suggested=possible[0] if possible and found != "mixed" else None,
        note=safe_note(notes),
        is_unread=is_unread,
    )


def _is_blank(text: str) -> bool:
    return not text or text.casefold() in {"-", "--", "n/a", "na", "nil", "null", "none", "nan", "\u2013", "\u2014"}


def safe_note(texts: Sequence[str]) -> str | None:
    """As printed, without what could be an address, a phone number or a control character."""
    kept = []
    for text in dict.fromkeys(texts):
        plain = "".join(letter if letter.isprintable() else " " for letter in text)
        plain = re.sub(r"\S*@\S*|\+?[0-9][0-9 ()-]{5,}[0-9]", "\u2026", plain)
        if plain := " ".join(plain.split()):
            kept.append(plain)
    return " | ".join(kept)[:MAX_NOTE] or None


# What a page shows


def of_currency(table: str) -> str:
    """For a query with %(organization)s and %(currency)s: the rows from uploads in that currency. An upload without
    amounts has none, and fits every page."""
    return f"""{table}.upload_file_id in (
        select own_file.id from app.upload_files own_file join app.upload_batches own_upload
          on own_upload.organization_id = own_file.organization_id and own_upload.id = own_file.upload_batch_id
        where own_file.organization_id = %(organization)s
          and coalesce(own_upload.currency, %(currency)s) = %(currency)s)"""


class SavedCurrency(BaseModel):
    currency: str
    reports: int  # saved uploads
    expenses: int


class Currencies(BaseModel):
    current: str  # what a page shows if it is not asked for another one
    saved: list[SavedCurrency]  # the current one first


def saved_currencies(cursor: Cursor[dict[str, Any]], organization_id: UUID) -> Currencies:
    """The current one is that of the statements saved last, or else of the other reports, or else of the expenses."""
    rows = cursor.execute(
        """with found as (
             select b.currency, 1 as report, b.confirmed_at as saved_at,
                    exists (select from app.statements s where s.organization_id = b.organization_id
                              and s.upload_batch_id = b.id and s.superseded_at is null) as has_statement
             from app.upload_batches b
             where b.organization_id = %(organization)s and b.state = 'processed' and b.currency is not null
             union all
             select currency, 0, created_at, false from app.expenses
             where organization_id = %(organization)s and deleted_at is null
           )
           select currency, sum(report)::int as reports, (count(*) - sum(report))::int as expenses
           from found group by currency
           order by bool_or(has_statement) desc, max(saved_at) filter (where has_statement) desc nulls last,
                    sum(report) > 0 desc, max(saved_at) desc, currency""",
        {"organization": organization_id},
    ).fetchall()
    saved = [SavedCurrency(**row) for row in rows]
    return Currencies(current=saved[0].currency if saved else FIRST_CURRENCY, saved=saved)


def shown_currency(cursor: Cursor[dict[str, Any]], organization_id: UUID, asked: str | None) -> str:
    return asked or saved_currencies(cursor, organization_id).current


router = APIRouter(prefix="/v1/currencies", tags=["currencies"])


@router.get("")
def list_currencies(member: CurrentMember) -> Currencies:
    """Which currencies have saved reports or expenses. Each has pages of its own, and no figure adds two of them."""
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return saved_currencies(cursor, member.organization_id)
