"""Steps 3 and 4 of the pipeline: Identify says which report the files hold, and Map settles which columns are kept.

Both open the files again and look at the headers only. No value of a cell leaves this step, and a header that this app
does not know is shown once and never stored.
"""

from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from psycopg import Connection
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from app.errors import AppError
from app.inspection import PROBLEMS, Findings, Problem, Sheet
from app.reports import (
    MARKETPLACES,
    REPORTS,
    ReportType,
    field_of,
    fingerprint,
    mapping,
    missing,
    recognise,
    repeated,
    states_currency,
)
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
    "already_processed",
    "no_rows",
    "too_many_statements",
]


class ReportFileProblem(BaseModel):
    code: Problem | ReportProblem
    detail: str


class Column(BaseModel):
    header: str
    field: str | None  # null means that the column is dropped


class ReportSheet(BaseModel):
    name: str | None
    is_hidden: bool
    report_type: ReportType | None
    is_used: bool  # false for a sheet that is not the chosen report. Nothing of it is imported
    header_row: int | None
    columns: list[Column]  # only for a sheet that is used
    missing_columns: list[str]  # rows that need one of these will be held for review
    double_columns: list[str]  # rows in which the two have different values will be held for review


class ReportFile(BaseModel):
    file_id: UUID
    problem: ReportFileProblem | None
    sheets: list[ReportSheet]


class Identification(BaseModel):
    upload: Upload
    marketplace_account_id: UUID
    report_type: ReportType | None  # null if a file could not be identified
    needs_currency: bool = False  # true if nothing was settled yet, because the report states no currency
    files: list[ReportFile]


class IdentifyUpload(RequestBody):
    marketplace_account_id: UUID
    report_type: ReportType | None = None  # needed only if the files hold more than one report
    currency: Literal["AED"] | None = None  # needed only for a report without a currency column


router = APIRouter(prefix="/v1/uploads", tags=["uploads"])

Problems = dict[UUID, ReportFileProblem]


@router.post("/{upload_id}/identify")
def identify_upload(
    upload_id: UUID, body: IdentifyUpload, member: CurrentMember, store: RawFiles, request: Request
) -> Identification:
    """Step 3. Sets aside a file without a known report, and one that was saved before and has no row that waits for
    review. If no file with the report is left, that ends the upload."""
    steps: tuple[State, ...] = ("inspected", "identified")
    with member.transaction() as connection:
        marketplace = _marketplace(connection, member.organization_id, body.marketplace_account_id)
    files = files_to_open(member, upload_id, steps)
    findings = open_files(files, store, request)

    problems = file_problems(findings)
    for file_id, found in findings.items():
        if file_id not in problems and not any(recognise(sheet.headers) for sheet in found.sheets):
            problems[file_id] = ReportFileProblem(code="unknown_report", detail=_unknown_report())
    usable = {file_id: found for file_id, found in findings.items() if file_id not in problems}
    kind = _choose(usable, body.report_type) if usable else None
    if kind:
        left = [file for file in files if file[0] in usable]
        with member.transaction() as connection:
            earlier = earlier_uploads(
                connection, member.organization_id, upload_id, left, body.marketplace_account_id, kind
            )
        for file_id, detail in earlier.refused.items():
            problems[file_id] = ReportFileProblem(code="already_processed", detail=detail)
            del usable[file_id]
    if kind is None or not any(used_sheets(found, kind) for found in usable.values()):
        refuse_upload(member, upload_id, files, steps, first_code(problems), store)
        return _answer(member, upload_id, body.marketplace_account_id, None, findings, problems)

    if (own := REPORTS[kind].marketplace) and own != marketplace:
        raise AppError(
            f"This is the {REPORTS[kind].title}, and the chosen account is for {MARKETPLACES[marketplace]}.", 409
        )
    used = [sheet for found in usable.values() for sheet in used_sheets(found, kind)]
    is_stated = all(states_currency(kind, sheet.headers) for sheet in used)
    if not is_stated and body.currency is None:
        return _answer(member, upload_id, body.marketplace_account_id, kind, findings, problems, needs_currency=True)
    currency = None if is_stated else body.currency
    with member.transaction() as connection:
        state = lock_step(connection, member.organization_id, upload_id, files, steps)
        if state == "identified":
            if identified_as(connection, member.organization_id, upload_id) != (
                body.marketplace_account_id,
                kind,
                currency,
            ):
                raise AppError("This upload was already identified differently. Cancel it and start a new one.", 409)
        else:
            connection.execute(
                """update app.upload_batches set marketplace_account_id = %s, report_type = %s, member_currency = %s
                   where organization_id = %s and id = %s""",
                [body.marketplace_account_id, kind, currency, member.organization_id, upload_id],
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
        account_id, kind, _ = identified_as(connection, member.organization_id, upload_id)
    findings = open_files(files, store, request)

    problems = file_problems(findings)
    if problems:
        refuse_upload(member, upload_id, files, steps, first_code(problems), store)
        return _answer(member, upload_id, account_id, kind, findings, problems)

    with member.transaction() as connection:
        if lock_step(connection, member.organization_id, upload_id, files, steps) == "identified":
            for found in findings.values():
                for sheet in used_sheets(found, kind):
                    _keep_mapping(connection, member, account_id, kind, sheet.headers)
            move_on(connection, member, upload_id, "mapped")
    return _answer(member, upload_id, account_id, kind, findings, problems)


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


def _unknown_report() -> str:
    known = ", ".join(report.title for report in REPORTS.values())
    return f"No known report was found in this file. The app can read these: {known}."


@dataclass(frozen=True)
class EarlierUploads:
    """What was saved before from the files of this upload."""

    refused: dict[UUID, str]  # by file of this upload, with the reason
    rebuilds: list[UUID]  # saved uploads that this one reads again, and replaces as a whole


def earlier_uploads(
    connection: Connection,
    organization_id: UUID,
    upload_id: UUID,
    files: list[WaitingFile],
    account_id: UUID,
    kind: ReportType,
) -> EarlierUploads:
    """A saved file is taken again only while rows of it wait for review, and only to replace all that was saved with
    it. An upload that saved nothing does not count. A workbook can hold other reports, each for an upload of its own.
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
    for file_id, earlier, account, waiting, replaced, other_files in rows:
        if account != account_id:
            refused[file_id] = f"{saved} for another marketplace account."
        elif replaced:
            refused[file_id] = f"{saved}, and a newer file has replaced some of it since."
        elif not waiting:
            refused[file_id] = f"{saved}, and none of its rows waits for review."
        elif other_files:
            refused[file_id] = f"{saved} together with other files. To read it again, upload all of them at once."
        elif earlier not in rebuilds:
            rebuilds.append(earlier)
    return EarlierUploads(refused, sorted(rebuilds))


def _choose(findings: dict[UUID, Findings], wanted: ReportType | None) -> ReportType:
    recognised = {recognise(sheet.headers) for found in findings.values() for sheet in found.sheets}
    kinds = [kind for kind in REPORTS if kind in recognised]
    if wanted:
        if wanted not in kinds:
            raise AppError(f"The {REPORTS[wanted].title} is not in these files.", 409)
        return wanted
    if len(kinds) > 1:
        titles = " and the ".join(REPORTS[kind].title for kind in kinds)
        raise AppError(f"These files hold the {titles}. Choose one, and upload the other separately.", 409)
    return kinds[0]


def identified_as(
    connection: Connection, organization_id: UUID, upload_id: UUID
) -> tuple[UUID, ReportType, str | None]:
    row = connection.execute(
        """select marketplace_account_id, report_type, member_currency from app.upload_batches
           where organization_id = %s and id = %s""",
        [organization_id, upload_id],
    ).fetchone()
    if row is None or row[1] not in REPORTS:
        raise RuntimeError("An identified upload has no known report")
    return row[0], row[1], row[2]


def used_sheets(found: Findings, kind: ReportType | None) -> list[Sheet]:
    return [sheet for sheet in found.sheets if kind and recognise(sheet.headers) == kind]


def _keep_mapping(
    connection: Connection, member: Member, account_id: UUID, kind: ReportType, headers: list[str]
) -> None:
    """One version for each layout that was seen, so that it can be told later how a statement was read."""
    connection.execute(  # two uploads must not both take the next version
        "select pg_advisory_xact_lock(hashtextextended('mapping:' || %s, 0))", [str(account_id)]
    )
    seen = connection.execute(
        """select version, header_fingerprint, mapping from app.column_mappings
           where organization_id = %s and marketplace_account_id = %s and report_type = %s order by version""",
        [member.organization_id, account_id, kind],
    ).fetchall()
    layout, kept = fingerprint(headers), mapping(kind, headers)
    if any(row[1:] == (layout, kept) for row in seen):
        return
    connection.execute(
        """insert into app.column_mappings
             (organization_id, marketplace_account_id, report_type, version, header_fingerprint, mapping, confirmed_by)
           values (%s, %s, %s, %s, %s, %s, %s)""",
        [
            member.organization_id,
            account_id,
            kind,
            seen[-1][0] + 1 if seen else 1,
            layout,
            Jsonb(kept),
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
    *,
    needs_currency: bool = False,
) -> Identification:
    def show(sheet: Sheet) -> ReportSheet:
        found = recognise(sheet.headers)
        used = found is not None and found == kind
        return ReportSheet(
            name=sheet.name,
            is_hidden=sheet.is_hidden,
            report_type=found,
            is_used=used,
            header_row=sheet.header_row,
            columns=[Column(header=header, field=field_of(found, header)) for header in sheet.headers]
            if found and used
            else [],
            missing_columns=missing(found, sheet.headers) if found and used else [],
            double_columns=repeated(found, sheet.headers) if found and used else [],
        )

    return Identification(
        upload=get_upload(upload_id, member),
        marketplace_account_id=account_id,
        report_type=kind,
        needs_currency=needs_currency,
        files=[
            ReportFile(file_id=file_id, problem=problems.get(file_id), sheets=[show(sheet) for sheet in found.sheets])
            for file_id, found in findings.items()
        ],
    )
