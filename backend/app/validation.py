"""Step 5, second half: reads every row, runs the balance tests, and shows what was not understood.

Nothing of it is stored. Process reads the rows again in the same way, and writes them after the member confirmed.
None of these figures is a profit, and a statement that balances says nothing about profit.
"""

from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import BinaryIO, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.identification import (
    Problems,
    ReportFileProblem,
    column_problems,
    first_code,
    identified_as,
    used_sheets,
)
from app.inspection import PROBLEMS, Findings, Pick, Rows, Sheet, read_rows
from app.lines import ZERO, CannotValidate, Fields, LineType, Outcome, Reader, Reason
from app.money import Money, money_context
from app.reports import ReportType, field_of
from app.sessions import CurrentMember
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

SHOWN = 100
MAX_STATEMENTS = 1000  # statements and payouts of one upload. A real one has a few
MAX_LABELS = 1000

REASONS: dict[Reason, str] = {
    "unknown_line_type": "The app does not know this label, so it cannot tell what the amount is.",
    "unreadable_amount": "An amount is missing or cannot be read for certain.",
    "unreadable_date": "The date is missing or cannot be read for certain.",
    "unreadable_reference": "The order or statement number is missing or has unexpected signs.",
    "unsupported_currency": "The currency is not AED.",
    "amounts_do_not_add_up": "The amounts of this row do not give the total that the row states.",
}


class RowCounts(BaseModel):
    """read = understood + ignored + quarantined, always."""

    read: int
    understood: int
    ignored: dict[str, int]
    quarantined: int


class LineTotal(BaseModel):
    line_type: LineType
    lines: int
    amount: Money


class StatementCheck(BaseModel):
    statement_ref: str | None  # null if the report does not name one
    period_start: date | None
    period_end: date | None
    totals: list[LineTotal]  # without quarantined lines
    quarantined_amount: Money
    read_total: Money  # quarantined lines included, so that a gap stays visible
    stated_total: Money | None
    difference: Money | None
    balance: Literal["passed", "failed", "not_possible"]  # not possible if the report states no total


class PayoutFound(BaseModel):
    payout_ref: str
    paid_on: date | None
    amount: Money


class OrdersFound(BaseModel):
    orders: int
    quantity: int
    item_price: Money
    vat: Money
    item_price_includes_vat: None = None  # not known until it is checked on a real export


class QuarantinedRow(BaseModel):
    file_id: UUID
    sheet: str | None
    row_number: int
    reason: Reason
    detail: str
    label: str | None
    order_ref: str | None
    amount: Money | None


class UnknownLabel(BaseModel):
    label: str | None
    rows: int
    amount: Money  # of the rows whose amount can be read


class Validation(BaseModel):
    upload: Upload
    marketplace_account_id: UUID
    report_type: ReportType
    problems: dict[UUID, ReportFileProblem]  # by file. If there is one, the upload has ended and the rest is empty
    rows: RowCounts
    statements: list[StatementCheck]
    payouts: list[PayoutFound]
    orders: OrdersFound | None
    quarantined: list[QuarantinedRow]  # the first ones
    unknown_labels: list[UnknownLabel]  # the most frequent ones


@dataclass
class _Statement:
    totals: dict[LineType, list[Decimal]] = field(default_factory=lambda: defaultdict(lambda: [ZERO, ZERO]))
    read: Decimal = ZERO
    quarantined: Decimal = ZERO
    first: date | None = None
    last: date | None = None


class Book:
    """Adds up what the rows are. Its size does not grow with the number of rows."""

    def __init__(self, kind: ReportType) -> None:
        self.reader = Reader(kind)
        self._kind = kind
        self._read = self._understood = 0
        self._ignored: Counter[str] = Counter()
        self._reasons = 0
        self._statements: dict[str | None, _Statement] = {}
        self._payouts: list[PayoutFound] = []
        self._orders = OrdersFound(orders=0, quantity=0, item_price=ZERO, vat=ZERO)
        self._quarantined: list[QuarantinedRow] = []
        self._labels: dict[str | None, list[Decimal]] = {}

    def add_file(self, file_id: UUID, sheets: list[Sheet], picks: list[Pick], rows: Rows) -> int:
        names = {pick.sheet: _fields(self._kind, sheets[pick.sheet]) for pick in picks}

        place = (0, 0)

        def fields() -> Iterator[Fields]:
            nonlocal place
            for sheet, number, cells in rows:
                place = sheet, number
                yield dict(zip(names[sheet], cells, strict=True))

        before = self._read
        # The reader takes one row at a time, so `place` belongs to the outcome that it just gave.
        for outcome in self.reader.read(fields, dates_from_1904=rows.dates_from_1904):
            with money_context():
                self._add(outcome)
            if outcome.reason and len(self._quarantined) < SHOWN:
                self._quarantined.append(_shown(file_id, sheets[place[0]].name, place[1], outcome))
        return self._read - before

    def _add(self, row: Outcome) -> None:
        self._read += 1
        if max(len(self._payouts), len(self._statements), len(self.reader.amazon.statements)) > MAX_STATEMENTS:
            raise CannotValidate("too_many_statements", f"This report has more than {MAX_STATEMENTS:,} statements.")
        if row.ignored:
            self._ignored[row.ignored] += 1
            return
        if row.reason:
            self._reasons += 1
            if row.reason == "unknown_line_type":
                name = row.name if row.name in self._labels or len(self._labels) < MAX_LABELS else None
                seen = self._labels.setdefault(name, [ZERO, ZERO])
                seen[0] += 1
                seen[1] += row.amount or ZERO
        else:
            self._understood += 1
        if row.order:
            self._orders.orders += 1
            self._orders.quantity += row.order.quantity
            self._orders.item_price += row.order.item_price
            self._orders.vat += row.order.vat or ZERO
        if row.payout:
            found = PayoutFound(payout_ref=row.payout.payout_ref, paid_on=row.payout.paid_on, amount=row.payout.amount)
            self._payouts.append(found)
        if self._kind in ("amazon_ae_all_orders", "noon_payout_summary") or row.payout:
            return  # these are not the lines of a statement
        statement = self._statements.setdefault(row.statement, _Statement())
        statement.read += row.amount or ZERO
        if row.reason:
            statement.quarantined += row.amount or ZERO
        for line in row.lines:
            total = statement.totals[line.line_type]
            total[0] += 1
            total[1] += line.amount
        if row.posted_on:
            statement.first = min(statement.first or row.posted_on, row.posted_on)
            statement.last = max(statement.last or row.posted_on, row.posted_on)

    def result(self) -> dict[str, object]:
        with money_context():
            statements = [self._check(name, statement) for name, statement in self._statements.items()]
        labels = sorted(self._labels.items(), key=lambda item: -item[1][0])[:SHOWN]
        return {
            "rows": RowCounts(
                read=self._read, understood=self._understood, ignored=dict(self._ignored), quarantined=self._reasons
            ),
            "statements": statements,
            "payouts": self._payouts
            + [
                PayoutFound(payout_ref=name, paid_on=facts.paid_on, amount=facts.total)
                for name, facts in self.reader.amazon.statements.items()
                if facts.total is not None
            ],
            "orders": self._orders if self._kind == "amazon_ae_all_orders" else None,
            "quarantined": self._quarantined,
            "unknown_labels": [
                UnknownLabel(label=label, rows=int(count), amount=amount) for label, (count, amount) in labels
            ],
        }

    def _check(self, name: str | None, statement: _Statement) -> StatementCheck:
        facts = self.reader.amazon.statements.get(name) if name else None
        stated = facts.total if facts else None
        difference = None if stated is None else statement.read - stated
        return StatementCheck(
            statement_ref=name,
            period_start=facts.period_start if facts else statement.first,
            period_end=facts.period_end if facts else statement.last,
            totals=[
                LineTotal(line_type=kind, lines=int(count), amount=amount)
                for kind, (count, amount) in sorted(statement.totals.items())
            ],
            quarantined_amount=statement.quarantined,
            read_total=statement.read,
            stated_total=stated,
            difference=difference,
            balance="not_possible" if difference is None else "failed" if difference else "passed",
        )


router = APIRouter(prefix="/v1/uploads", tags=["uploads"])


@router.post("/{upload_id}/validate")
def validate_upload(upload_id: UUID, member: CurrentMember, store: RawFiles, request: Request) -> Validation:
    """Step 5. Unknown rows are quarantined and do not end the upload. A statement without a readable total does."""
    steps: tuple[State, ...] = ("mapped", "validated")
    files = files_to_open(member, upload_id, steps)
    with member.transaction() as connection:
        account_id, kind = identified_as(connection, member.organization_id, upload_id)
    book = Book(kind)
    problems: Problems = {}

    def visit(
        file_id: UUID, file_type: str, found: Findings, content: BinaryIO, seconds: float, allow_no_limits: bool
    ) -> None:
        if wrong := column_problems({file_id: found}, kind):  # the app may have changed since Map
            problems.update(wrong)
            return
        used = used_sheets(found, kind)
        picks = [
            Pick(sheet=index, header_row=sheet.header_row or 0, columns=_positions(kind, sheet))
            for index, sheet in enumerate(found.sheets)
            if sheet in used
        ]
        if not picks:
            return
        with read_rows(file_type, content, picks, seconds, allow_no_limits=allow_no_limits) as rows:
            if isinstance(rows, str):
                problems[file_id] = ReportFileProblem(code=rows, detail=PROBLEMS[rows])
                return
            try:
                if not book.add_file(file_id, found.sheets, picks, rows):
                    problems[file_id] = ReportFileProblem(code="no_rows", detail="This report has no rows.")
            except CannotValidate as problem:
                problems[file_id] = ReportFileProblem(code=problem.code, detail=problem.detail)

    findings = open_files(files, store, request, visit)
    problems = (
        column_problems({file_id: found for file_id, found in findings.items() if found.problem}, kind) | problems
    )
    if not problems:
        try:
            book.reader.amazon.check()
        except CannotValidate as problem:
            problems[files[0][0]] = ReportFileProblem(code=problem.code, detail=problem.detail)
    if problems:
        refuse_upload(member, upload_id, files, steps, first_code(problems), store)
        book = Book(kind)
    else:
        with member.transaction() as connection:
            if lock_step(connection, member.organization_id, upload_id, files, steps) == "mapped":
                move_on(connection, member, upload_id, "validated")
    return Validation.model_validate(
        {
            "upload": get_upload(upload_id, member),
            "marketplace_account_id": account_id,
            "report_type": kind,
            "problems": problems,
        }
        | book.result()
    )


def _positions(kind: ReportType, sheet: Sheet) -> list[int]:
    return [position for position, header in enumerate(sheet.headers, start=1) if field_of(kind, header)]


def _fields(kind: ReportType, sheet: Sheet) -> list[str]:
    return [name for header in sheet.headers if (name := field_of(kind, header))]


def _shown(file_id: UUID, sheet: str | None, number: int, row: Outcome) -> QuarantinedRow:
    assert row.reason
    return QuarantinedRow(
        file_id=file_id,
        sheet=sheet,
        row_number=number,
        reason=row.reason,
        detail=REASONS[row.reason],
        label=row.name,
        order_ref=row.order_ref,
        amount=row.amount,
    )
