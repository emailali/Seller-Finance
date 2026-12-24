"""Steps 3 and 4 of the pipeline: Identify says which report the files hold, and Map settles which columns are kept.

Both open the files again and look at the headers only. No value of a cell leaves this step, and a header that this app
does not know is shown once and never stored.
"""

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
)
from app.requests import RequestBody
from app.sessions import CurrentMember, Member
from app.uploads import (
    RawFiles,
    State,
    Upload,
    files_to_open,
    get_upload,
    lock_step,
    move_on,
    open_files,
    refuse_upload,
)

ReportProblem = Literal[
    "unknown_report",
    "already_processed",
    "missing_columns",
    "repeated_columns",
    "no_rows",
    "unreadable_statement",
    "unsupported_currency",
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


class ReportFile(BaseModel):
    file_id: UUID
    problem: ReportFileProblem | None
    sheets: list[ReportSheet]


class Identification(BaseModel):
    upload: Upload
    marketplace_account_id: UUID
    report_type: ReportType | None  # null if a file could not be identified
    files: list[ReportFile]


class IdentifyUpload(RequestBody):
    marketplace_account_id: UUID
    report_type: ReportType | None = None  # needed only if the files hold more than one report


router = APIRouter(prefix="/v1/uploads", tags=["uploads"])

Problems = dict[UUID, ReportFileProblem]


@router.post("/{upload_id}/identify")
def identify_upload(
    upload_id: UUID, body: IdentifyUpload, member: CurrentMember, store: RawFiles, request: Request
) -> Identification:
    """Step 3. A file without a known report, or one that was processed before, ends the upload."""
    steps: tuple[State, ...] = ("inspected", "identified")
    with member.transaction() as connection:
        marketplace = _marketplace(connection, member.organization_id, body.marketplace_account_id)
    files = files_to_open(member, upload_id, steps)
    findings = open_files(files, store, request)

    problems = file_problems(findings)
    for file_id, found in findings.items():
        if file_id not in problems and not any(recognise(sheet.headers) for sheet in found.sheets):
            problems[file_id] = ReportFileProblem(code="unknown_report", detail=_unknown_report())
    with member.transaction() as connection:
        for file_id in _processed_before(connection, member.organization_id, [file[2] for file in files], upload_id):
            problems.setdefault(
                file_id, ReportFileProblem(code="already_processed", detail="This file was already processed.")
            )
    if problems:
        refuse_upload(member, upload_id, files, steps, first_code(problems), store)
        return _answer(member, upload_id, body.marketplace_account_id, None, findings, problems)

    kind = _choose(findings, body.report_type)
    if REPORTS[kind].marketplace != marketplace:
        raise AppError(
            f"This is the {REPORTS[kind].title}, and the chosen account is for {MARKETPLACES[marketplace]}.", 409
        )
    with member.transaction() as connection:
        state = lock_step(connection, member.organization_id, upload_id, files, steps)
        if state == "identified":
            if identified_as(connection, member.organization_id, upload_id) != (body.marketplace_account_id, kind):
                raise AppError("This upload was already identified differently. Cancel it and start a new one.", 409)
        else:
            connection.execute(
                """update app.upload_batches set marketplace_account_id = %s, report_type = %s
                   where organization_id = %s and id = %s""",
                [body.marketplace_account_id, kind, member.organization_id, upload_id],
            )
            move_on(connection, member, upload_id, "identified")
    return _answer(member, upload_id, body.marketplace_account_id, kind, findings, problems)


@router.post("/{upload_id}/map")
def map_upload(upload_id: UUID, member: CurrentMember, store: RawFiles, request: Request) -> Identification:
    """Step 4. Keeps the columns that Identify showed with a field. A report without a needed column ends the upload."""
    steps: tuple[State, ...] = ("identified", "mapped")
    files = files_to_open(member, upload_id, steps)
    with member.transaction() as connection:
        account_id, kind = identified_as(connection, member.organization_id, upload_id)
    findings = open_files(files, store, request)

    problems = column_problems(findings, kind)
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


def column_problems(findings: dict[UUID, Findings], kind: ReportType) -> Problems:
    problems = file_problems(findings)
    for file_id, found in findings.items():
        for sheet in used_sheets(found, kind):
            if lacking := missing(kind, sheet.headers):
                detail = f"This report has no column for {', '.join(lacking)}. Download it from the marketplace again."
                problems.setdefault(file_id, ReportFileProblem(code="missing_columns", detail=detail))
            elif twice := repeated(kind, sheet.headers):
                detail = f"This report has more than one column for {', '.join(twice)}."
                problems.setdefault(file_id, ReportFileProblem(code="repeated_columns", detail=detail))
    return problems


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


def _processed_before(connection: Connection, organization_id: UUID, hashes: list[str], upload_id: UUID) -> list[UUID]:
    rows = connection.execute(
        """select here.id from app.upload_files here
           where here.organization_id = %s and here.upload_batch_id = %s and here.sha256 = any(%s) and exists (
             select from app.upload_files earlier
             join app.upload_batches batch
               on batch.organization_id = earlier.organization_id and batch.id = earlier.upload_batch_id
             where earlier.organization_id = here.organization_id and earlier.sha256 = here.sha256
               and batch.state = 'processed'
           ) order by here.created_at, here.id""",
        [organization_id, upload_id, hashes],
    ).fetchall()
    return [row[0] for row in rows]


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


def identified_as(connection: Connection, organization_id: UUID, upload_id: UUID) -> tuple[UUID, ReportType]:
    row = connection.execute(
        "select marketplace_account_id, report_type from app.upload_batches where organization_id = %s and id = %s",
        [organization_id, upload_id],
    ).fetchone()
    if row is None or row[1] not in REPORTS:
        raise RuntimeError("An identified upload has no known report")
    return row[0], row[1]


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
        )

    return Identification(
        upload=get_upload(upload_id, member),
        marketplace_account_id=account_id,
        report_type=kind,
        files=[
            ReportFile(file_id=file_id, problem=problems.get(file_id), sheets=[show(sheet) for sheet in found.sheets])
            for file_id, found in findings.items()
        ],
    )
