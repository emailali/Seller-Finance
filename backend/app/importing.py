"""Steps 6 to 8: Preview shows what would be saved, Confirm accepts exactly that, and Process saves it.

Process runs inside Confirm, in one transaction. Either everything is saved and the upload is `processed`, or nothing
changed and the person can try again. Rows held for review are saved apart from the lines, and are in no total.
"""

from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from itertools import batched
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from psycopg import Connection, sql
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, StringConstraints

from app.analytics import Classification
from app.audit import record
from app.balance import check_saved
from app.choices import used_sheets
from app.currencies import CurrencyCode
from app.decisions import (
    MAX_ROWS,
    Decide,
    DecisionReview,
    Earlier,
    apply,
    carry_over,
    compare,
    decide_saved,
    earlier_decisions,
    lock_account,
)
from app.errors import AppError
from app.expenses import IdempotencyKey, hash_of
from app.identification import Identified, earlier_uploads, first_code, identified_as
from app.lines import RULES_VERSION
from app.money import Money, MoneyInput, money_context
from app.products import save_costs
from app.rebuilding import ReadingBefore, Rebuild, Side, prior_reading, read_now
from app.reports import COST_LISTS, ORDER_REPORTS, SIDE_REPORTS, ReportType, missing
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
    lock_upload,
    move_on,
    read_upload,
    refuse_upload,
)
from app.validation import (
    Book,
    Place,
    Reading,
    StatementCheck,
    Validation,
    go_on_without,
    periods_in_the_way,
    place_of,
    read_everything,
)
from app.vat import VatReader

ENGINE_VERSION = "import-1"
_AT_ONCE = 2000


class ReplacedStatement(BaseModel):
    statement_ref: str
    lines: int
    total: Money
    currency: str | None = None  # of its own upload, which can be another one than that of this upload


class Replaces(BaseModel):
    """Earlier imports of the same statements and orders. They are kept, but no longer count."""

    statements: list[ReplacedStatement]
    order_lines: int
    side_records: int = 0


class SheetColumns(BaseModel):
    file_id: UUID
    sheet: str | None
    headers: list[str]


class UnusedSheet(BaseModel):
    file_id: UUID
    sheet_number: int
    sheet: str | None
    rows: int
    report_type: ReportType | None  # a known report can be saved with an upload of its own


class Preview(Validation):
    currency: str | None  # of every amount here. Confirm needs it. Null for a report without amounts
    preview_fingerprint: str | None  # null if the upload has ended, or if a period is needed first
    needs_period: bool = False  # rows were converted, and none has a date. Ask for the preview again with a period
    can_repeat: bool = (
        False  # the member asked to replace what was saved, so a preview without changes can be saved too
    )
    replaces: Replaces
    rebuild: Rebuild | None  # null unless one of the files was saved before
    decisions: list[DecisionReview]  # of members, on what this import replaces
    dropped_columns: list[SheetColumns]
    missing_columns: list[SheetColumns]  # only sheets that lack one
    unused_sheets: list[UnusedSheet]
    seller: "SellerCheck"


class SellerCheck(BaseModel):
    """The number that the marketplace gives a seller stands in some reports. It keeps the files of clients apart."""

    found: list[str]  # in these files
    known: list[str]  # in what was saved for this account before
    is_other: bool  # then Confirm needs `other_seller`


class ImportResult(Reading):
    rebuild: Rebuild | None = None
    decisions: list[DecisionReview] = []
    upload: Upload
    confirmed_at: datetime
    replaced: Replaces


class PreviewUpload(RequestBody):
    period: tuple[date, date] | None = None  # first and last day, inclusive. Only for rows without any date


class RowDecision(RequestBody):
    """What a member says about a held row before it is saved. The same as Decide."""

    file_id: UUID
    sheet_number: Annotated[int, Field(ge=1, le=100)]
    row_number: Annotated[int, Field(ge=1)]
    classification: Classification
    amount: MoneyInput | None = None


class LabelDecision(RequestBody):
    """What a label is that the app does not know. It counts for every row of an Amazon settlement with that label."""

    label: Annotated[str, StringConstraints(min_length=1, max_length=400)]
    classification: Classification


class ConfirmUpload(RequestBody):
    preview_fingerprint: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    # Of the decisions in conflict, those that the member gives up for what the app now reads
    use_report: Annotated[list[UUID], Field(max_length=10_000)] = []
    rows: Annotated[list[RowDecision], Field(max_length=MAX_ROWS)] = []
    labels: Annotated[list[LabelDecision], Field(max_length=100)] = []
    other_seller: bool = False  # the member knows that the files name another seller than the saved ones
    currency: CurrencyCode | None = None  # as the member confirms it. Only left out if they gave it at Identify
    rebuild_anyway: bool = False  # saves a reading that is the same as the earlier one


@dataclass
class _Plan:
    """What saving would do to earlier imports."""

    statement_ids: list[UUID]
    replaces: Replaces
    fingerprint: str
    decisions: list[Earlier]
    rebuild: Rebuild | None
    seller: SellerCheck


router = APIRouter(prefix="/v1/uploads", tags=["uploads"])

_CHANGED = "The result is no longer the same as the preview. Cancel this upload and start again."


@router.post("/{upload_id}/preview")
def preview_upload(
    upload_id: UUID, member: CurrentMember, store: RawFiles, request: Request, body: PreviewUpload | None = None
) -> Preview:
    """Step 6. Saves only the fingerprint of the result. Confirm needs it."""
    if body and body.period:
        if body.period[0] > body.period[1]:
            raise AppError("The first day must not be after the last day.", 422)
        _keep_period(member, upload_id, body.period)
    steps: tuple[State, ...] = ("validated", "previewed")
    files = files_to_open(member, upload_id, steps)
    with member.transaction() as connection:
        identified = identified_as(connection, member.organization_id, upload_id)
        imported = periods_in_the_way(connection, member.organization_id, upload_id, files, identified)
    kind, choices = identified.kind, identified.choices
    with read_everything(files, store, request, identified, imported) as (book, problems, findings):
        if problems and len(problems) < len(files):
            go_on_without(member, upload_id, files, steps, problems, store)
            again = preview_upload(upload_id, member, store, request)
            return again.model_copy(update={"problems": problems | again.problems})
        used = [(file_id, sheet) for file_id, found in findings.items() for sheet in used_sheets(found, kind)]
        nobody = SellerCheck(found=[], known=[], is_other=False)
        plan = _Plan([], Replaces(statements=[], order_lines=0), "", [], None, nobody)
        needs_period = not problems and book.needs_period
        if problems:
            refuse_upload(member, upload_id, files, steps, first_code(problems), store)
        elif not needs_period:
            with member.transaction() as connection:
                state = lock_step(connection, member.organization_id, upload_id, files, steps)
                plan = _plan(connection, member, book, upload_id, files, identified)
                if state == "validated":
                    connection.execute(
                        "update app.upload_batches set preview_fingerprint = %s where organization_id = %s and id = %s",
                        [plan.fingerprint, member.organization_id, upload_id],
                    )
                    move_on(connection, member, upload_id, "previewed")
                elif _stored_fingerprint(connection, member, upload_id) != plan.fingerprint:
                    raise AppError(_CHANGED, 409)
        return Preview(
            upload=get_upload(upload_id, member),
            problems=problems,
            preview_fingerprint=plan.fingerprint or None,
            needs_period=needs_period,
            currency=identified.currency.code,
            can_repeat=choices.replace,
            replaces=plan.replaces,
            rebuild=plan.rebuild,
            seller=plan.seller,
            decisions=[item.review() for item in plan.decisions],
            dropped_columns=[
                SheetColumns(
                    file_id=file_id,
                    sheet=sheet.name,
                    headers=[
                        header for header, name in zip(sheet.headers, sheet.names, strict=False) if header and not name
                    ],
                )
                for file_id, sheet in used
            ],
            missing_columns=[
                SheetColumns(file_id=file_id, sheet=sheet.name, headers=lacking)
                for file_id, sheet in used
                if (lacking := missing(kind, [name for name in sheet.names if name]))
            ],
            unused_sheets=[
                UnusedSheet(
                    file_id=file_id, sheet_number=number, sheet=sheet.name, rows=sheet.rows, report_type=sheet.report
                )
                for file_id, found in findings.items()
                for number, sheet in enumerate(found.sheets, start=1)
                if sheet.rows and not (sheet.is_used and sheet.report == kind)
            ],
            **book.result(),
        )


@router.post("/{upload_id}/confirm")
def confirm_upload(
    upload_id: UUID,
    body: ConfirmUpload,
    member: CurrentMember,
    store: RawFiles,
    request: Request,
    idempotency_key: IdempotencyKey,
) -> ImportResult:
    """Steps 7 and 8. Send the same key again on a retry: it saves once and gives the same answer."""
    steps: tuple[State, ...] = ("previewed", "confirmed")
    wanted: dict[str, Any] = {
        "operation": "upload.confirm",
        "upload": str(upload_id),
        "preview": body.preview_fingerprint,
    }
    if body.use_report:
        wanted["use_report"] = sorted(map(str, body.use_report))
    if body.rows or body.labels or body.rebuild_anyway:
        wanted["decisions"] = body.model_dump_json(include={"rows", "labels", "rebuild_anyway"})
    if body.currency:
        wanted["currency"] = body.currency
    if body.other_seller:
        wanted["other_seller"] = True
    request_hash = hash_of(wanted)
    with member.transaction() as connection:
        if _is_retry(connection, member, upload_id, idempotency_key, request_hash):
            return _saved_result(connection, member, upload_id)
    files = files_to_open(member, upload_id, steps)
    with member.transaction() as connection:
        if _stored_fingerprint(connection, member, upload_id) != body.preview_fingerprint:
            raise AppError("This is not the preview of this upload. Open the preview again.", 409)
        identified = identified_as(connection, member.organization_id, upload_id)
        imported = periods_in_the_way(connection, member.organization_id, upload_id, files, identified)

    account_id, kind, currency, choices = identified
    _check_currency(member, upload_id, currency.code, body.currency)
    with read_everything(files, store, request, identified, imported) as (book, problems, _):
        if problems:  # it was fine a moment ago, so this is a busy server and not the file
            raise AppError("The files could not be read again. Nothing was saved. Please try again.", 503)
        counts = any(row.classification != "left_out" for row in body.rows)
        if (
            not book.exact().converted and not counts
        ):  # a saved file is not taken again, so saving nothing would only lock it
            raise AppError(
                "No row could be converted, so there is nothing to save. You can upload this file again.", 409
            )
        try:
            with member.transaction() as connection:
                earlier = earlier_uploads(
                    connection,
                    member.organization_id,
                    upload_id,
                    files,
                    account_id,
                    kind,
                    replace=choices.replace,
                )
                for account in sorted(
                    {account_id, *earlier.accounts}
                ):  # always in one order, so that none waits forever
                    lock_account(connection, account)
                if _is_retry(connection, member, upload_id, idempotency_key, request_hash):
                    return _saved_result(connection, member, upload_id)
                lock_step(connection, member.organization_id, upload_id, files, steps)
                if earlier.refused:
                    raise AppError("One of these files was saved by another upload meanwhile.", 409)
                plan = _plan(connection, member, book, upload_id, files, identified, body.use_report)
                if plan.fingerprint != body.preview_fingerprint:
                    raise AppError(_CHANGED, 409)
                if plan.seller.is_other and not body.other_seller:
                    raise AppError(
                        "These files name another seller than the reports saved for this account. Choose the right "
                        "account, or say that the files belong here.",
                        409,
                    )
                means_it = choices.replace or body.rebuild_anyway or body.rows or body.labels
                if plan.rebuild and plan.rebuild.changes_nothing and not means_it:
                    raise AppError(
                        "The app reads this file exactly as before, so there is nothing new to save. Cancel this "
                        "upload, or say that you want to save it anyway.",
                        409,
                    )
                connection.execute(
                    """update app.upload_batches
                       set state = 'confirmed', confirmed_at = now(), confirmed_by = %s,
                           confirm_idempotency_key = %s, confirm_request_hash = %s
                       where organization_id = %s and id = %s""",
                    [member.user_id, idempotency_key, request_hash, member.organization_id, upload_id],
                )
                move_on(connection, member, upload_id, "processing")
                by_label = _set_labels_apart(book, body.labels)
                _save(connection, member, upload_id, book, plan)
                move_on(connection, member, upload_id, "processed")
                _decide_new_rows(connection, member, upload_id, body.rows, by_label)
        except UniqueViolation as error:
            if error.diag.constraint_name != "upload_batches_confirm_key_idx":
                raise
            raise AppError("This Idempotency-Key was already used for something else.", 409) from None
    delete_raw_files(member, upload_id, store)
    return get_result(upload_id, member)


class NewCurrency(RequestBody):
    currency: CurrencyCode
    instead_of: Annotated[str, StringConstraints(pattern="^[A-Z]{3}$")]  # what the person saw


@router.put("/{upload_id}/currency")
def change_currency(upload_id: UUID, body: NewCurrency, member: CurrentMember) -> Upload:
    """Corrects the currency of a saved upload. It changes one field, and no amount: the same rows then count on the
    pages of the other currency, and no longer on those of the first. Doing it twice changes nothing."""
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        state = lock_upload(connection, member.organization_id, upload_id)
        saved = read_upload(cursor, member.organization_id, upload_id)
        if saved.currency == body.currency:
            return saved
        if state != "processed":
            raise AppError("This upload is not saved yet. Choose the currency while you save it.", 409)
        if saved.currency is None:
            raise AppError("This report has no amounts, so it needs no currency.", 409)
        if saved.report_type in COST_LISTS:
            raise AppError("Product costs keep the currency they were saved in. Upload the list again instead.", 409)
        if saved.currency != body.instead_of:
            raise AppError("Somebody changed this currency meanwhile. Reload the page and look at it again.", 409)
        connection.execute(
            "update app.upload_batches set currency = %s where organization_id = %s and id = %s",
            [body.currency, member.organization_id, upload_id],
        )
        record(
            connection, member.organization_id, member.user_id, "upload.currency_changed",
            entity=("upload_batch", upload_id), details={"from": saved.currency, "to": body.currency},
        )  # fmt: skip
        return read_upload(cursor, member.organization_id, upload_id)


@router.get("/{upload_id}/result")
def get_result(upload_id: UUID, member: CurrentMember) -> ImportResult:
    """What was saved and what is held for review, as it was at that moment."""
    with member.transaction() as connection:
        return _saved_result(connection, member, upload_id)


def _saved_result(connection: Connection, member: Member, upload_id: UUID) -> ImportResult:
    with connection.cursor(row_factory=dict_row) as cursor:
        upload = read_upload(cursor, member.organization_id, upload_id)
    row = connection.execute(
        """select b.confirmed_at, r.results from app.upload_batches b
           join app.calculation_runs r on r.organization_id = b.organization_id and r.upload_batch_id = b.id
           where b.organization_id = %s and b.id = %s and b.state = 'processed' and r.engine_version = %s
           order by r.started_at limit 1""",
        [member.organization_id, upload_id, ENGINE_VERSION],
    ).fetchone()
    if row is None:
        raise AppError("This upload was not saved.", 409)
    return ImportResult(upload=upload, confirmed_at=row[0], **row[1])


def _is_retry(connection: Connection, member: Member, upload_id: UUID, key: str, request_hash: str) -> bool:
    row = connection.execute(
        """select id, confirm_request_hash from app.upload_batches
           where organization_id = %s and confirm_idempotency_key = %s""",
        [member.organization_id, key],
    ).fetchone()
    if row is None:
        return False
    if tuple(row) != (upload_id, request_hash):
        raise AppError("This Idempotency-Key was already used for something else.", 409)
    return True


def _check_currency(member: Member, upload_id: UUID, currency: str | None, confirmed: str | None) -> None:
    """A currency that the app only found in the files is not enough to save anything."""
    if currency is None:
        return
    with member.transaction() as connection:
        row = connection.execute(
            "select member_currency from app.upload_batches where organization_id = %s and id = %s",
            [member.organization_id, upload_id],
        ).fetchone()
    if confirmed is None and not (row and row[0]):
        raise AppError(f"The files say {currency}. Confirm this currency, or choose another one, before saving.", 409)
    if confirmed and confirmed != currency:
        raise AppError(f"This preview is in {currency}. Read the files in {confirmed} first.", 409)


def _stored_fingerprint(connection: Connection, member: Member, upload_id: UUID) -> str | None:
    row = connection.execute(
        "select preview_fingerprint from app.upload_batches where organization_id = %s and id = %s",
        [member.organization_id, upload_id],
    ).fetchone()
    return row[0] if row else None


def _keep_period(member: Member, upload_id: UUID, period: tuple[date, date]) -> None:
    with member.transaction() as connection:
        if lock_upload(connection, member.organization_id, upload_id) != "validated":
            raise AppError("The period can only be given before the first preview.", 409)
        choices = identified_as(connection, member.organization_id, upload_id).choices
        connection.execute(
            "update app.upload_batches set member_choices = %s::jsonb where organization_id = %s and id = %s",
            [choices.model_copy(update={"period": period}).stored(), member.organization_id, upload_id],
        )


def _set_labels_apart(book: Book, labels: list[LabelDecision]) -> dict[Place, Classification]:
    """The rows keep what the report says. The decision is saved next to them, as for every held row."""
    if not labels:
        return {}
    wanted = {item.label: item.classification for item in labels}
    rows = [
        row
        for row in book.kept_rows()
        if len(row["lines"]) == 1 and row["lines"][0][0] == "unmapped" and row["lines"][0][2] in wanted
    ]
    if {row["lines"][0][2] for row in rows} != set(wanted) or len(wanted) != len(labels):
        raise AppError("One of the labels is not in this preview. Open the preview again.", 409)
    for row in rows:
        book.keep_apart(row, row["lines"][0][2])
    return {place_of(row): wanted[row["lines"][0][2]] for row in rows}


def _decide_new_rows(
    connection: Connection,
    member: Member,
    upload_id: UUID,
    rows: list[RowDecision],
    by_label: dict[Place, Classification],
) -> None:
    said: dict[Place, Decide] = {}
    for item in rows:
        place = (str(item.file_id), item.sheet_number, item.row_number)
        if place in said:
            raise AppError("There are two decisions about one row.", 422)
        said[place] = Decide.model_construct(row_ids=[], classification=item.classification, amount=item.amount)
    for place, classification in by_label.items():
        said[place] = Decide.model_construct(row_ids=[], classification=classification, amount=None)
    if said:
        decide_saved(connection, member, upload_id, said)


# What to save


def _statements(book: Book) -> Iterator[tuple[str | None, str, StatementCheck]]:
    """The name in the rows, the reference to save, and the facts. One without any date has no converted row."""
    for name, statement in book.statements.items():
        found = book.check(name, statement)
        if not found.period_start or not found.period_end:
            continue
        if name is None:
            yield name, f"export-{found.period_start:%Y%m%d}-{found.period_end:%Y%m%d}", found
        elif book.kind == "noon_payout_summary":  # must not take the place of the statement with the same number
            yield name, f"payout-{name}", found
        elif book.kind == "settlement_overview":  # nor of the marketplace's own report
            yield name, f"overview-{name}", found
        else:
            yield name, name, found


def _plan(
    connection: Connection,
    member: Member,
    book: Book,
    upload_id: UUID,
    files: list[WaitingFile],
    identified: Identified,
    use_report: Collection[UUID] = (),
) -> _Plan:
    """Also puts the decisions of members into the book, so call it once for each book."""
    organization = member.organization_id
    refs = {name: ref for name, ref, _ in _statements(book)}
    rebuilds = earlier_uploads(
        connection,
        organization,
        upload_id,
        files,
        book.account_id,
        book.kind,
        replace=identified.choices.replace,
    ).rebuilds
    old = connection.execute(
        """select s.id, s.statement_ref, count(l.id), coalesce(sum(l.amount_inc_vat), 0), u.currency
           from app.statements s
           join app.upload_batches u on u.organization_id = s.organization_id and u.id = s.upload_batch_id
           left join app.statement_lines l on l.organization_id = s.organization_id and l.statement_id = s.id
           where s.organization_id = %s and s.superseded_at is null
             and ((s.marketplace_account_id = %s and s.statement_ref = any(%s)) or s.upload_batch_id = any(%s))
           group by s.id, s.statement_ref, u.currency order by s.statement_ref, s.id""",
        [organization, book.account_id, list(refs.values()), rebuilds],
    ).fetchall()
    orders = sides = 0
    orders_digest = sides_digest = ""
    if book.kind in SIDE_REPORTS:
        _load_sides(connection, book)
        row = connection.execute(
            f"select count(*), coalesce(md5(string_agg(s.id::text, ',' order by s.id)), '') {_OLD_SIDES}",
            [organization, book.account_id, rebuilds],
        ).fetchone()
        assert row
        sides, sides_digest = row
    if book.kind in ORDER_REPORTS:
        _load_orders(connection, book)
        row = connection.execute(
            f"select count(*), coalesce(md5(string_agg(o.id::text, ',' order by o.id)), '') {_OLD_ORDERS}",
            [organization, book.account_id, rebuilds],
        ).fetchone()
        assert row
        orders, orders_digest = row
    statement_ids = [row[0] for row in old]
    decisions = earlier_decisions(connection, organization, statement_ids)
    seller = _seller(connection, organization, upload_id, book)
    repeated = _saved_numbers(connection, book, statement_ids) if book.kind == "noon_statement_detail" else []
    for again in repeated:
        book.keep_apart(again, again["refs"]["record"], "duplicate_reference")
    compare(book, decisions, refs, {str(file[0]): file[2] for file in files})
    raw = book.fingerprint(
        [
            [str(row[0]) for row in old],
            orders,
            orders_digest,
            [str(upload) for upload in rebuilds],
            [[str(item.id), item.fate] for item in decisions],
            [sides, sides_digest],
            [place_of(again) for again in repeated],
            seller.is_other,
        ]
    )
    prior = prior_reading(connection, organization, rebuilds) if rebuilds else None
    apply(book, decisions, use_report)
    return _Plan(
        statement_ids=statement_ids,
        replaces=Replaces(
            statements=[
                ReplacedStatement(statement_ref=ref, lines=lines, total=total, currency=currency)
                for _, ref, lines, total, currency in old
            ],
            order_lines=orders,
            side_records=sides,
        ),
        fingerprint=raw,
        decisions=decisions,
        rebuild=_rebuild(book, rebuilds, prior, decisions) if prior else None,
        seller=seller,
    )


def _seller(connection: Connection, organization: UUID, upload_id: UUID, book: Book) -> SellerCheck:
    row = connection.execute(
        """select coalesce(array_agg(distinct number order by number), '{}') from app.upload_batches b,
             unnest(b.seller_refs) as number
           where b.organization_id = %s and b.marketplace_account_id = %s and b.state = 'processed' and b.id <> %s""",
        [organization, book.account_id, upload_id],
    ).fetchone()
    assert row
    found, known = sorted(book.reader.sellers), list(row[0])
    return SellerCheck(found=found, known=known, is_other=not set(found) <= set(known) if known else len(found) > 1)


def _saved_numbers(connection: Connection, book: Book, replaced: list[UUID]) -> list["Row"]:
    """The rows whose reference number, item and amount are saved already on another statement of this account."""
    connection.execute("create temp table new_numbers (record text, item text, amount numeric) on commit drop")
    rows = [row for row in book.kept_rows() if row["lines"] and row["refs"] and row["refs"]["record"]]
    for some in batched(rows, _AT_ONCE):
        connection.execute(
            "insert into pg_temp.new_numbers select * from unnest(%s::text[], %s::text[], %s::numeric[])",
            [
                [row["refs"]["record"] for row in some],
                [row["refs"]["item"] or row["order_ref"] for row in some],
                [row["amount"] for row in some],
            ],
        )
    saved = connection.execute(
        """select distinct new.record, new.item, new.amount from pg_temp.new_numbers new
           join lateral (
             select sum(l.amount_inc_vat) as amount, min(coalesce(l.item_ref, l.order_ref)) as item
             from app.statement_lines l join app.statements s
               on s.organization_id = l.organization_id and s.id = l.statement_id
             where l.organization_id = (select organization_id from app.marketplace_accounts where id = %s)
               and l.record_ref = new.record and s.marketplace_account_id = %s and s.superseded_at is null
               and s.id <> all(%s)
             group by l.upload_file_id, l.sheet_number, l.row_number
           ) old on old.amount = new.amount and old.item is not distinct from new.item""",
        [book.account_id, book.account_id, replaced],
    ).fetchall()
    known = {(record, item, amount) for record, item, amount in saved}
    return [
        row
        for row in rows
        if known and (row["refs"]["record"], row["refs"]["item"] or row["order_ref"], Decimal(row["amount"])) in known
    ]


# The order lines that an import replaces
_OLD_ORDERS = """
    from app.order_lines o
    where o.organization_id = %s and o.superseded_at is null
      and ((o.marketplace_account_id = %s and (o.order_ref, coalesce(o.marketplace_sku, '')) in
              (select order_ref, coalesce(sku, '') from pg_temp.new_orders))
        or o.upload_file_id in (select f.id from app.upload_files f where f.organization_id = o.organization_id
                                  and f.upload_batch_id = any(%s)))
"""


# What makes two rows of such lists the same thing: its own number, or else its statement, or else order, SKU and day
_SIDE_KEY = """case when s.record_ref is not null then 'record ' || s.record_ref
                     when s.statement_ref is not null then 'statement ' || s.statement_ref
                     else concat_ws(' ', 'row', s.order_ref, s.marketplace_sku, s.happened_on) end"""
# The rows that an import replaces, such as a refund that was pending and is now paid
_OLD_SIDES = f"""
    from app.side_records s
    where s.organization_id = %s and s.superseded_at is null
      and ((s.marketplace_account_id = %s and (s.kind, {_SIDE_KEY}) in (select kind, same from pg_temp.new_sides))
        or s.upload_file_id in (select f.id from app.upload_files f where f.organization_id = s.organization_id
                                  and f.upload_batch_id = any(%s)))
"""


def _side_key(row: "Row") -> str:
    """The same as _SIDE_KEY."""
    side = row["side"]
    if side["record_ref"]:
        return f"record {side['record_ref']}"
    if side["statement_ref"]:
        return f"statement {side['statement_ref']}"
    return " ".join(filter(None, ("row", row["order_ref"], _safe_sku(row["sku"]), row["posted_on"])))


def _side_keys(rows: Iterable["Row"]) -> Iterator[tuple[str, str]]:
    for row in rows:
        side = row["side"]
        yield side["kind"], _side_key(row)
        if side["kind"] == "payout" and side["record_ref"] and side["statement_ref"]:
            yield "payout", f"statement {side['statement_ref']}"  # it was only expected until now


def _load_sides(connection: Connection, book: Book) -> None:
    connection.execute("create temp table new_sides (kind text, same text) on commit drop")
    for rows in batched((row for row in book.kept_rows() if row["side"]), _AT_ONCE):
        connection.execute(
            "insert into pg_temp.new_sides select distinct * from unnest(%s::text[], %s::text[])",
            [list(column) for column in zip(*_side_keys(rows), strict=True)],
        )


def _rebuild(book: Book, rebuilds: list[UUID], prior: ReadingBefore, decisions: list[Earlier]) -> Rebuild:
    now = read_now(book, [(ref, found, _stated(book, name)) for name, ref, found in _statements(book)])
    carried = [item for item in decisions if item.is_carried]
    with money_context():
        by_hand = sum(
            (item.saved["amount"] for item in carried if item.saved["classification"] != "left_out"), Decimal(0)
        )
        # Rows with a carried decision are among the held ones here, and do not wait.
        read = sum((item.saved["read_amount"] or Decimal(0) for item in carried if item.fate == "kept"), Decimal(0))
        read += sum(
            (Decimal(item.row["amount"] or 0) for item in carried if item.fate != "kept" and item.row), Decimal(0)
        )
        exact = book.exact()
        rebuilt = Side(
            converted_rows=exact.converted,
            converted_amount=sum((amount for _, amount in exact.lines.values()), Decimal(0)),
            waiting_rows=exact.held[0] - len(carried),
            waiting_amount=exact.held[1] - read,
            manual_rows=len(carried),
            manual_amount=by_hand,
        )
    return Rebuild(
        replaced_uploads=rebuilds,
        prior=prior.side,
        prior_currencies=prior.currencies,
        rebuilt=rebuilt,
        changes_nothing=now == prior.content,
    )


def _stated(book: Book, name: str | None) -> Decimal | None:
    facts = book.reader.amazon.statements.get(name)
    return facts.total_in(book.currency) if facts else None


def _load_orders(connection: Connection, book: Book) -> None:
    connection.execute("create temp table new_orders (order_ref text, sku text) on commit drop")
    for rows in batched((row for row in book.kept_rows() if row["order"]), _AT_ONCE):
        connection.execute(
            "insert into pg_temp.new_orders select distinct * from unnest(%s::text[], %s::text[])",
            [[row["order_ref"] for row in rows], [row["sku"] for row in rows]],
        )


def _save(connection: Connection, member: Member, upload_id: UUID, book: Book, plan: _Plan) -> None:
    organization = member.organization_id
    connection.execute(
        "update app.statements set superseded_at = now() where organization_id = %s and id = any(%s)",
        [organization, plan.statement_ids],
    )
    replaced = plan.rebuild.replaced_uploads if plan.rebuild else []
    if book.kind in SIDE_REPORTS:
        connection.execute(
            f"update app.side_records set superseded_at = now() where id in (select s.id {_OLD_SIDES})",
            [organization, book.account_id, replaced],
        )
    if book.kind in ORDER_REPORTS:
        connection.execute(
            f"update app.order_lines set superseded_at = now() where id in (select o.id {_OLD_ORDERS})",
            [organization, book.account_id, replaced],
        )
    statements: dict[str | None, UUID] = {}
    for name, ref, found in _statements(book):
        statements[name] = uuid4()
        facts = book.reader.amazon.statements.get(name)
        connection.execute(
            """insert into app.statements
                 (id, organization_id, marketplace_account_id, upload_batch_id, statement_ref, period_start, period_end,
                  period_is_from_rows, stated_total, currency)
               values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            [
                statements[name],
                organization,
                book.account_id,
                upload_id,
                ref,
                found.period_start,
                found.period_end,
                found.period_is_from_rows,
                stated := facts.total_in(book.currency) if facts else None,
                book.currency.code,
            ],
        )
        if name and facts and stated is not None:
            _insert(
                connection,
                "payouts",
                _PAYOUTS,
                [(organization, statements[name], name, stated, facts.paid_on, book.currency.code)],
            )
    vat = VatReader(book.kind)
    if vat.must_look:
        for row in book.kept_rows():
            vat.look(row)
    for rows in batched(book.kept_rows(), _AT_ONCE):
        _insert(connection, "payouts", _PAYOUTS, _payouts(organization, statements, book.currency.code, rows))
        _insert(connection, "statement_lines", _LINES, _lines(organization, statements, book.currency.code, vat, rows))
        _insert(connection, "order_lines", _ORDERS, _orders(organization, book.account_id, book.currency.code, rows))
        _insert(
            connection, "side_records", _SIDES, _side_records(organization, book.account_id, book.currency.code, rows)
        )
        _insert(connection, "quarantined_lines", _HELD, _held(organization, statements, rows))
    if book.currency.code:
        costs = (row for row in book.kept_rows() if row["cost"])
        save_costs(connection, member, book.account_id, book.currency.code, costs)
    connection.execute(
        "update app.upload_batches set seller_refs = %s where organization_id = %s and id = %s",
        [plan.seller.found, organization, upload_id],
    )

    carry_over(connection, member, upload_id, plan.decisions)
    rebuilt = [str(upload) for upload in replaced]
    for upload in rebuilt:
        details = {"replaced_upload": upload}
        record(
            connection,
            organization,
            member.user_id,
            "upload.rebuilt",
            entity=("upload_batch", upload_id),
            details=details,
        )

    reading = Reading(**book.result())
    results = reading.model_dump(mode="json") | {
        "replaced": plan.replaces.model_dump(mode="json"),
        "rebuild": plan.rebuild and plan.rebuild.model_dump(mode="json"),
        "decisions": [item.review().model_dump(mode="json") for item in plan.decisions],
    }
    outcomes = check_saved(connection, organization, upload_id, book) | {
        "statement_balance": {found.statement_ref or "": found.balance for found in reading.converted.statements},
    }
    connection.execute(
        """insert into app.calculation_runs
             (organization_id, upload_batch_id, engine_version, rules_version, status, inputs, results,
              test_outcomes, started_by, finished_at)
           values (%s, %s, %s, %s, 'succeeded', %s, %s, %s, %s, now())""",
        [
            organization,
            upload_id,
            ENGINE_VERSION,
            RULES_VERSION,
            Jsonb({"rebuilds": rebuilt} if rebuilt else {}),
            Jsonb(_without_numbers(results)),
            Jsonb(outcomes),
            member.user_id,
        ],
    )


def _without_numbers(value: Any) -> Any:
    """The database refuses JSON numbers in results. Reading turns the counts back."""
    if isinstance(value, dict):
        return {name: _without_numbers(item) for name, item in value.items()}
    if isinstance(value, list):
        return [_without_numbers(item) for item in value]
    return str(value) if isinstance(value, int) and not isinstance(value, bool) else value


Columns = dict[str, str]
Row = dict[str, Any]
_PAYOUTS: Columns = {
    "organization_id": "uuid",
    "statement_id": "uuid",
    "payout_ref": "text",
    "amount": "numeric",
    "paid_on": "date",
    "currency": "text",
}
_PLACE: Columns = {
    "organization_id": "uuid",
    "upload_file_id": "uuid",
    "sheet_number": "int2",
    "row_number": "int4",
}
_LINES: Columns = _PLACE | {
    "component": "int2",
    "statement_id": "uuid",
    "order_ref": "text",
    "marketplace_sku": "text",
    "line_type": "text",
    "fee_name": "text",
    "posted_at": "timestamptz",
    "posted_on": "date",
    "amount_inc_vat": "numeric",
    "amount_ex_vat": "numeric",
    "vat_amount": "numeric",
    "vat_rate": "numeric",
    "vat_treatment": "text",
    "vat_source": "text",
    "currency": "text",
    "item_ref": "text",
    "awb_ref": "text",
    "record_ref": "text",
    "other_sku": "text",
    "shipped_on": "date",
    "delivered_on": "date",
}
_ORDERS: Columns = _PLACE | {
    "marketplace_account_id": "uuid",
    "order_ref": "text",
    "marketplace_sku": "text",
    "quantity": "int4",
    "sold_on": "date",
    "amount_inc_vat": "numeric",
    "printed_vat": "numeric",
    "order_status": "text",
    "other_sku": "text",
    "shipping_amount": "numeric",
    "discount_amount": "numeric",
    "currency": "text",
    "item_ref": "text",
    "awb_ref": "text",
    "delivered_on": "date",
}
_SIDES: Columns = _PLACE | {
    "marketplace_account_id": "uuid",
    "kind": "text",
    "state": "text",
    "status_text": "text",
    "record_ref": "text",
    "statement_ref": "text",
    "order_ref": "text",
    "marketplace_sku": "text",
    "other_sku": "text",
    "label": "text",
    "quantity": "int4",
    "happened_on": "date",
    "period_start": "date",
    "period_end": "date",
    "amount": "numeric",
    "vat_amount": "numeric",
    "currency": "text",
    "units": "int4",
}
_HELD: Columns = _PLACE | {
    "statement_id": "uuid",
    "reason": "text",
    "order_ref": "text",
    "marketplace_sku": "text",
    "fee_name": "text",
    "posted_on": "date",
    "amount": "numeric",
    "currency_text": "text",
}


def _insert(connection: Connection, table: str, columns: Columns, rows: Iterable[tuple[Any, ...]]) -> None:
    values = list(zip(*rows, strict=True))
    if values:
        query = sql.SQL("insert into app.{} ({}) select * from unnest({})").format(
            sql.Identifier(table),
            sql.SQL(", ").join(map(sql.Identifier, columns)),
            sql.SQL(", ").join(sql.SQL("%s::{}[]").format(sql.Identifier(kind)) for kind in columns.values()),
        )
        connection.execute(query, [list(column) for column in values])


def _place(organization: UUID, row: Row) -> tuple[Any, ...]:
    return organization, UUID(row["file"]), row["sheet"], row["row"]


def _payouts(
    organization: UUID, statements: dict[str | None, UUID], currency: str | None, rows: Iterable[Row]
) -> Iterator[tuple[Any, ...]]:
    for row in rows:
        if row["payout"]:
            ref, paid_on, amount = row["payout"]
            yield organization, statements[row["statement"]], ref, amount, paid_on, currency


def _lines(
    organization: UUID, statements: dict[str | None, UUID], currency: str | None, vat: VatReader, rows: Iterable[Row]
) -> Iterator[tuple[Any, ...]]:
    for row in rows:
        found = zip(row["lines"], vat.read(row), strict=True)
        for component, ((line_type, amount, name, _), known) in enumerate(found, start=1):
            yield (
                *_place(organization, row),
                component,
                statements[row["statement"]],
                row["order_ref"],
                _safe_sku(row["sku"]),
                line_type,
                name,
                row["posted_at"],
                row["posted_on"],
                amount,
                known.ex_vat,
                known.vat,
                known.rate,
                known.treatment,
                known.source,
                currency,
                *_refs(row, "item", "awb", "record"),
                _safe_sku(_refs(row, "other_sku")[0]),
                *_refs(row, "shipped_on", "delivered_on"),
            )


def _refs(row: Row, *names: str) -> list[str | None]:
    return [(row["refs"] or {}).get(name) for name in names]


def _orders(
    organization: UUID, account_id: UUID, currency: str | None, rows: Iterable[Row]
) -> Iterator[tuple[Any, ...]]:
    for row in rows:
        if row["order"]:
            order = row["order"]
            yield (
                *_place(organization, row),
                account_id,
                row["order_ref"],
                row["sku"],
                order["quantity"],
                row["posted_on"],
                order["item_price"],
                order["vat"],
                order["status"],
                _safe_sku(order["other_sku"]),
                order["shipping"],
                order["discount"],
                currency,
                *_refs(row, "item", "awb", "delivered_on"),
            )


def _side_records(
    organization: UUID, account_id: UUID, currency: str | None, rows: Iterable[Row]
) -> Iterator[tuple[Any, ...]]:
    for row in rows:
        if side := row["side"]:
            yield (
                *_place(organization, row),
                account_id,
                side["kind"],
                side["state"],
                side["status"],
                side["record_ref"],
                side["statement_ref"],
                row["order_ref"],
                _safe_sku(row["sku"]),
                _safe_sku(side["other_sku"]),
                side["label"],
                side["quantity"],
                row["posted_on"],
                *(side["period"] or (None, None)),
                side["amount"],
                side["vat"],
                None if side["amount"] is None else currency,
                side["units"],
            )


def _safe_sku(sku: str | None) -> str | None:
    """These columns take no at sign, so that no email address can get in."""
    return sku if sku and "@" not in sku else None


def _held(organization: UUID, statements: dict[str | None, UUID], rows: Iterable[Row]) -> Iterator[tuple[Any, ...]]:
    for row in rows:
        if row["reason"]:
            yield (
                *_place(organization, row),
                statements.get(row["statement"]),
                row["reason"],
                row["order_ref"],
                _safe_sku(row["sku"]),
                row["name"],
                row["posted_on"],
                row["amount"],
                row["currency"],
            )
