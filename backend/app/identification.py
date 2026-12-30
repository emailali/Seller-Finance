"""Steps 3 and 4 of the pipeline: Identify says which report the files hold, and Map settles which columns are kept.

Both open the files again and look at the headers only. No value of a cell leaves this step, and a header that this app
does not know is shown once and never stored.

Identify never ends an upload because this app does not know a report. It answers what it needs to know, and waits.
"""

import re
from dataclasses import dataclass
from typing import Annotated, Any, Literal, NamedTuple
from uuid import UUID

from fastapi import APIRouter, Request
from psycopg import Connection
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from app.choices import (
    Choices,
    SheetChoice,
    arrange,
    arrange_as_stored,
    remembered_columns,
    settled,
    suggest,
    used_sheets,
)
from app.errors import AppError
from app.inspection import PROBLEMS, ColumnLook, Findings, Problem, Sheet
from app.marketplace_accounts import Marketplace
from app.reports import MARKETPLACES, REPORTS, ReportType, fingerprint, missing, normal, recognise, repeated
from app.requests import RequestBody
from app.sessions import CurrentMember, Member
from app.uploads import (
    RawFiles,
    State,
    Upload,
    WaitingFile,
    delete_raw_files,
    files_to_open,
    get_upload,
    lock_step,
    move_on,
    open_files,
    refuse_upload,
    set_aside,
)

ReportProblem = Literal[
    "unknown_report",
    "other_report",
    "already_processed",
    "no_rows",
    "too_many_statements",
]


Needs = Literal[
    "columns",  # no report was recognised, so a member has to match the columns
    "currency",  # the report states no currency
    "replace",  # all of it was saved before
]


class ReportFileProblem(BaseModel):
    code: Problem | ReportProblem
    detail: str


class Column(BaseModel):
    number: int
    header: str
    looks_like: ColumnLook | None
    field: str | None  # null means that the column is dropped
    suggested: str | None  # for a sheet that is not used: what the column may be


class ReportSheet(BaseModel):
    number: int
    name: str | None
    is_hidden: bool
    rows: int
    report_type: ReportType | None
    suggested_report: ReportType | None  # what an unknown sheet may be. Nothing is read this way by itself
    is_used: bool  # false for a sheet that is not the chosen report. Nothing of it is imported
    header_row: int | None
    columns: list[Column]  # of a sheet that is used, and of every sheet while the app needs help with the columns
    missing_columns: list[str]  # checks that need one of these are left out
    double_columns: list[str]  # rows in which the two have different values will be held for review


class ReportFile(BaseModel):
    file_id: UUID
    problem: ReportFileProblem | None
    sheets: list[ReportSheet]
    reports: list[ReportType] = []  # all that Identify saw in the file. Each is saved by an upload of its own


class Identification(BaseModel):
    upload: Upload
    marketplace_account_id: UUID
    report_type: ReportType | None  # null if no report was recognised
    needs: Needs | None = None  # if set, nothing was settled yet. Send the answer with the same request
    files: list[ReportFile]


class IdentifyUpload(RequestBody):
    marketplace_account_id: UUID
    report_type: ReportType | None = None  # needed only for `columns`, and to choose one of several reports
    currency: Literal["AED"] | None = None  # needed only for a report without a currency column
    sheets: Annotated[list[SheetChoice], Field(max_length=200)] = []
    month_first: bool = False  # for dates such as 01/02/2026, if the file itself does not tell
    replace: bool = False  # reads files again that were saved before, and replaces what was saved from them


router = APIRouter(prefix="/v1/uploads", tags=["uploads"])

Problems = dict[UUID, ReportFileProblem]


@router.post("/{upload_id}/identify")
def identify_upload(
    upload_id: UUID, body: IdentifyUpload, member: CurrentMember, store: RawFiles, request: Request
) -> Identification:
    """Step 3. Sets aside a file that does not fit the others, and goes on with the rest. If none is left, it asks."""
    steps: tuple[State, ...] = ("inspected", "identified")
    with member.transaction() as connection:
        marketplace = _marketplace(connection, member.organization_id, body.marketplace_account_id)
        remembered = remembered_columns(connection, member.organization_id, body.marketplace_account_id)
    files = files_to_open(member, upload_id, steps)
    findings = open_files(files, store, request)
    if {choice.file_id for choice in body.sheets} - set(findings):
        raise AppError("One of the files is no longer in this upload. Start again.", 409)

    problems = file_problems(findings)
    usable = {file_id: found for file_id, found in findings.items() if file_id not in problems}
    if not usable:
        refuse_upload(member, upload_id, files, steps, first_code(problems), store)
        return _answer(member, upload_id, body.marketplace_account_id, None, findings, problems)
    for file_id, found in usable.items():
        arrange(file_id, found, marketplace, body.sheets, body.report_type, remembered)

    kind = _choose(usable, body.report_type, marketplace)
    if kind is None:
        return _answer(member, upload_id, body.marketplace_account_id, None, findings, problems, "columns", marketplace)
    for file_id, found in list(usable.items()):
        if not used_sheets(found, kind):
            problems[file_id] = _does_not_fit(found, kind)
            del usable[file_id]
    left = [file for file in files if file[0] in usable]
    with member.transaction() as connection:
        earlier = earlier_uploads(
            connection, member.organization_id, upload_id, left, body.marketplace_account_id, kind, replace=body.replace
        )
    saved = {
        file_id: ReportFileProblem(code="already_processed", detail=detail)
        for file_id, detail in earlier.refused.items()
    }
    if len(saved) == len(usable):
        return _answer(
            member, upload_id, body.marketplace_account_id, kind, findings, problems | saved, "replace", marketplace
        )
    problems |= saved
    for file_id in saved:
        del usable[file_id]

    used = [sheet for found in usable.values() for sheet in used_sheets(found, kind)]
    is_stated = all(_states_currency(kind, sheet) for sheet in used)
    if not is_stated and body.currency is None:
        return _answer(
            member, upload_id, body.marketplace_account_id, kind, findings, problems, "currency", marketplace
        )
    currency = None if is_stated and not any(_says_aed(sheet) for sheet in used) else "AED"
    choices = Choices(sheets=settled(usable, kind), month_first=body.month_first, replace=body.replace)
    with member.transaction() as connection:
        state = lock_step(connection, member.organization_id, upload_id, files, steps)
        wanted = Identified(body.marketplace_account_id, kind, currency, choices)
        if state == "identified":
            if identified_as(connection, member.organization_id, upload_id) != wanted:
                raise AppError("This upload was already identified differently. Cancel it and start a new one.", 409)
        else:
            connection.execute(
                """update app.upload_batches
                   set marketplace_account_id = %s, report_type = %s, member_currency = %s, member_choices = %s::jsonb
                   where organization_id = %s and id = %s""",
                [
                    body.marketplace_account_id,
                    kind,
                    currency,
                    choices.stored(),
                    member.organization_id,
                    upload_id,
                ],
            )
            move_on(connection, member, upload_id, "identified")
        set_aside(connection, member, upload_id, {file_id: problem.code for file_id, problem in problems.items()})
    if problems:
        delete_raw_files(member, upload_id, store, only=list(problems))
    return _answer(member, upload_id, body.marketplace_account_id, kind, findings, problems)


@router.post("/{upload_id}/map")
def map_upload(upload_id: UUID, member: CurrentMember, store: RawFiles, request: Request) -> Identification:
    """Step 4. Keeps the columns that Identify showed with a field. A missing column does not end the upload."""
    steps: tuple[State, ...] = ("identified", "mapped")
    files = files_to_open(member, upload_id, steps)
    with member.transaction() as connection:
        account_id, kind, _, choices = identified_as(connection, member.organization_id, upload_id)
    findings = open_files(files, store, request)

    problems = file_problems(findings)
    if len(problems) == len(files):
        refuse_upload(member, upload_id, files, steps, first_code(problems), store)
        return _answer(member, upload_id, account_id, kind, findings, problems)
    for file_id, found in findings.items():
        arrange_as_stored(file_id, found, kind, choices)

    with member.transaction() as connection:
        if lock_step(connection, member.organization_id, upload_id, files, steps) == "identified":
            for file_id, found in findings.items():
                if file_id not in problems:
                    for sheet in used_sheets(found, kind):
                        _keep_mapping(connection, member, account_id, kind, sheet)
            move_on(connection, member, upload_id, "mapped")
        set_aside(connection, member, upload_id, {file_id: problem.code for file_id, problem in problems.items()})
    if problems:
        delete_raw_files(member, upload_id, store, only=list(problems))
    return _answer(member, upload_id, account_id, kind, findings, problems)


def _states_currency(kind: ReportType, sheet: Sheet) -> bool:
    """True also for a report that has no amounts. An empty column says nothing, and a header can say it."""
    fields = REPORTS[kind].fields
    if "currency" not in fields.values() or sheet.says_aed or _says_aed(sheet) or sheet.rows <= 1:
        return True
    amounts = {"amount", "credit_amount"} & set(fields.values())
    if amounts and not any(name and fields[name] in amounts for name in sheet.names):
        return True  # an export of orders or stock without any amounts
    looks = sheet.looks_like or ["text"] * len(sheet.names)
    return any(
        name and fields[name] == "currency" and look != "empty" for name, look in zip(sheet.names, looks, strict=False)
    )


def _says_aed(sheet: Sheet) -> bool:
    """Such as "Amount (AED)", in a sheet without a column for the currency."""
    has_column = any(name and "currency" in name for name in sheet.names)
    if sheet.says_aed and not has_column:
        return True
    return not has_column and any(
        name and "aed" in re.split(r"[\W_]+", normal(header))
        for name, header in zip(sheet.names, sheet.headers, strict=False)
    )


def _does_not_fit(found: Findings, kind: ReportType) -> ReportFileProblem:
    other = next((sheet.report for sheet in found.sheets if sheet.report and sheet.report != kind), None)
    if other:
        return ReportFileProblem(
            code="other_report", detail=f"This is the {REPORTS[other].title}. It is saved as a report of its own."
        )
    return ReportFileProblem(code="unknown_report", detail="No known report was recognised. Match its columns once.")


def _marketplace(connection: Connection, organization_id: UUID, account_id: UUID) -> Any:
    row = connection.execute(
        """select marketplace from app.marketplace_accounts
           where organization_id = %s and id = %s and archived_at is null""",
        [organization_id, account_id],
    ).fetchone()
    if row is None:
        raise AppError("This marketplace account was not found.", 404)
    return row[0]


def file_problems(findings: dict[UUID, Findings]) -> Problems:
    """The files were fine at Inspect, so this is rare. For example, a busy server can make one too slow."""
    return {
        file_id: ReportFileProblem(code=found.problem, detail=PROBLEMS[found.problem])
        for file_id, found in findings.items()
        if found.problem
    }


def first_code(problems: Problems) -> str:
    return next(iter(problems.values())).code


@dataclass(frozen=True)
class EarlierUploads:
    """What was saved before from the files of this upload."""

    refused: dict[UUID, str]  # by file of this upload, with the reason
    rebuilds: list[UUID]  # saved uploads that this one reads again, and replaces as a whole
    accounts: frozenset[UUID]  # of those uploads


def earlier_uploads(
    connection: Connection,
    organization_id: UUID,
    upload_id: UUID,
    files: list[WaitingFile],
    account_id: UUID,
    kind: ReportType,
    *,
    replace: bool,
) -> EarlierUploads:
    """A saved file is taken again while rows of it wait for review, or if the member says so with `replace`. It then
    replaces all that was saved with it. An upload that saved nothing does not count. A workbook can hold other
    reports, each for an upload of its own.
    """
    rows = connection.execute(
        """with earlier as (
             select distinct on (file.sha256) file.sha256, batch.id, batch.marketplace_account_id
             from app.upload_files file
             join app.upload_batches batch
               on batch.organization_id = file.organization_id and batch.id = file.upload_batch_id
             where file.organization_id = %(organization)s and file.sha256 = any(%(files)s)
               and file.refused_code is null
               and batch.state = 'processed' and batch.report_type = %(kind)s
               and (exists (select from app.statement_lines line where line.organization_id = file.organization_id
                              and line.upload_file_id = file.id)
                 or exists (select from app.order_lines line where line.organization_id = file.organization_id
                              and line.upload_file_id = file.id)
                 or exists (select from app.side_records side where side.organization_id = file.organization_id
                              and side.upload_file_id = file.id)
                 or exists (select from app.statements statement
                            join app.payouts payout on payout.organization_id = statement.organization_id
                              and payout.statement_id = statement.id
                            where statement.organization_id = batch.organization_id
                              and statement.upload_batch_id = batch.id))
             order by file.sha256, batch.confirmed_at desc, batch.id
           )
           select here.id, earlier.id, earlier.marketplace_account_id,
             (select count(*) from app.quarantined_lines held join app.upload_files file
                on file.organization_id = held.organization_id and file.id = held.upload_file_id
              where held.organization_id = here.organization_id and file.upload_batch_id = earlier.id
                and held.resolution is null) as waiting,
             exists (select from app.statements statement where statement.organization_id = here.organization_id
                       and statement.upload_batch_id = earlier.id and statement.superseded_at is not null)
               or exists (select from app.order_lines line join app.upload_files file
                            on file.organization_id = line.organization_id and file.id = line.upload_file_id
                          where line.organization_id = here.organization_id and file.upload_batch_id = earlier.id
                            and line.superseded_at is not null)
               or exists (select from app.side_records side join app.upload_files file
                            on file.organization_id = side.organization_id and file.id = side.upload_file_id
                          where side.organization_id = here.organization_id and file.upload_batch_id = earlier.id
                            and side.superseded_at is not null) as replaced,
             (select count(*) from app.upload_files file where file.organization_id = here.organization_id
                and file.upload_batch_id = earlier.id and file.refused_code is null
                and file.sha256 <> all(%(files)s)) as other_files
           from app.upload_files here join earlier on earlier.sha256 = here.sha256
           where here.organization_id = %(organization)s and here.upload_batch_id = %(upload)s
             and here.refused_code is null and here.sha256 = any(%(files)s)
           order by here.created_at, here.id""",
        {"organization": organization_id, "upload": upload_id, "files": [file[2] for file in files], "kind": kind},
    ).fetchall()
    saved = f"The {REPORTS[kind].title} in this file was already saved"
    refused: dict[UUID, str] = {}
    rebuilds: list[UUID] = []
    accounts: set[UUID] = set()
    for file_id, earlier, account, waiting, replaced, other_files in rows:
        if replace:
            accounts.add(account)
            if earlier not in rebuilds:
                rebuilds.append(earlier)
        elif account != account_id:
            refused[file_id] = f"{saved} for another marketplace account. Replacing it moves it to this account."
        elif replaced:
            refused[file_id] = f"{saved}, and a newer file has replaced some of it since."
        elif not waiting:
            refused[file_id] = f"{saved}, and none of its rows waits for review."
        elif other_files:
            refused[file_id] = (
                f"{saved} together with other files. Replacing it also replaces what was "
                "saved from those, so upload all of them at once."
            )
        elif earlier not in rebuilds:
            rebuilds.append(earlier)
    return EarlierUploads(refused, sorted(rebuilds), frozenset(accounts))


def _choose(findings: dict[UUID, Findings], wanted: ReportType | None, marketplace: Marketplace) -> ReportType | None:
    """The most detailed report in the files. The others can follow in uploads of their own."""
    found = {sheet.report for file in findings.values() for sheet in file.sheets if sheet.is_used and sheet.report}
    if wanted:
        if own := REPORTS[wanted].marketplace:
            _check_marketplace(wanted, own, marketplace)
        return wanted if wanted in found else None
    fitting = [kind for kind in REPORTS if kind in found and REPORTS[kind].marketplace in (None, marketplace)]
    if found and not fitting:
        other = next(kind for kind in REPORTS if kind in found)
        _check_marketplace(other, REPORTS[other].marketplace, marketplace)
    return fitting[0] if fitting else None


def _check_marketplace(kind: ReportType, own: str | None, marketplace: Marketplace) -> None:
    if own and own != marketplace:
        raise AppError(
            f"This is the {REPORTS[kind].title}, and the chosen account is for {MARKETPLACES[marketplace]}.", 409
        )


class Identified(NamedTuple):
    account_id: UUID
    kind: ReportType
    currency: str | None
    choices: Choices


def identified_as(connection: Connection, organization_id: UUID, upload_id: UUID) -> Identified:
    row = connection.execute(
        """select marketplace_account_id, report_type, member_currency, member_choices from app.upload_batches
           where organization_id = %s and id = %s""",
        [organization_id, upload_id],
    ).fetchone()
    if row is None or row[1] not in REPORTS:
        raise RuntimeError("An identified upload has no known report")
    return Identified(row[0], row[1], row[2], Choices.model_validate(row[3]))


def _keep_mapping(connection: Connection, member: Member, account_id: UUID, kind: ReportType, sheet: Sheet) -> None:
    """One version for each layout that was seen, so that it can be told later how a statement was read. A layout that
    a member matched by hand is recognised from then on."""
    connection.execute(  # two uploads must not both take the next version
        "select pg_advisory_xact_lock(hashtextextended('mapping:' || %s, 0))", [str(account_id)]
    )
    seen = connection.execute(
        """select version, header_fingerprint, mapping, positions from app.column_mappings
           where organization_id = %s and marketplace_account_id = %s and report_type = %s order by version""",
        [member.organization_id, account_id, kind],
    ).fetchall()
    fields = REPORTS[kind].fields
    layout, kept = fingerprint(sheet.headers), {name: fields[name] for name in sheet.names if name}
    positions = {str(number): fields[name] for number, name in enumerate(sheet.names, start=1) if name}
    by_hand = positions if sheet.is_by_hand else None
    latest = next((row for row in reversed(seen) if row[1] == layout), None)
    if latest and latest[2] == kept and latest[3] == by_hand:
        return
    connection.execute(
        """insert into app.column_mappings
             (organization_id, marketplace_account_id, report_type, version, header_fingerprint, mapping, positions,
              confirmed_by)
           values (%s, %s, %s, %s, %s, %s, %s, %s)""",
        [
            member.organization_id,
            account_id,
            kind,
            seen[-1][0] + 1 if seen else 1,
            layout,
            Jsonb(kept),
            by_hand and Jsonb(by_hand),
            member.user_id,
        ],
    )


def _answer(
    member: Member,
    upload_id: UUID,
    account_id: UUID,
    kind: ReportType | None,
    findings: dict[UUID, Findings],
    problems: Problems,
    needs: Needs | None = None,
    marketplace: Marketplace | None = None,
) -> Identification:
    def show(number: int, sheet: Sheet) -> ReportSheet:
        used = sheet.is_used and sheet.report == kind and kind is not None
        maybe, fields = suggest(sheet, marketplace) if needs == "columns" and marketplace else (None, {})
        looks: list[ColumnLook | None] = [*sheet.looks_like] or [None] * len(sheet.headers)
        columns = [
            Column(
                number=position,
                header=header,
                looks_like=look,
                field=REPORTS[kind].fields[sheet.names[position - 1]]
                if used and kind and sheet.names[position - 1]
                else None,
                suggested=fields.get(position),
            )
            for position, (header, look) in enumerate(zip(sheet.headers, looks, strict=False), start=1)
        ]
        kept = [name for name in sheet.names if name]
        return ReportSheet(
            number=number,
            name=sheet.name,
            is_hidden=sheet.is_hidden,
            rows=sheet.rows,
            report_type=sheet.report or recognise(sheet.headers),
            suggested_report=maybe,
            is_used=used,
            header_row=sheet.header_row,
            columns=columns if used or needs == "columns" else [],
            missing_columns=missing(kind, kept) if used and kind else [],
            double_columns=repeated(kind, kept) if used and kind else [],
        )

    return Identification(
        upload=get_upload(upload_id, member),
        marketplace_account_id=account_id,
        report_type=kind,
        needs=needs,
        files=[
            ReportFile(
                file_id=file_id,
                problem=problems.get(file_id),
                sheets=[show(number, sheet) for number, sheet in enumerate(found.sheets, start=1)],
                reports=list(dict.fromkeys(sheet.report for sheet in found.sheets if sheet.is_used and sheet.report)),
            )
            for file_id, found in findings.items()
        ],
    )
