"""Step 5, second half: reads every row, runs the balance tests, and shows both sides: what was converted, and what is
held for review with the reason.

Nothing of it is stored. Preview and Confirm read the rows again in the same way (see importing.py).
None of these figures is a profit, and a statement that balances says nothing about profit.
"""

import hashlib
import json
import tempfile
from collections import Counter, defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, BinaryIO, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.choices import Choices, arrange_as_stored, is_partial, used_sheets
from app.identification import (
    Identified,
    Problems,
    ReportFileProblem,
    earlier_uploads,
    file_problems,
    first_code,
    identified_as,
)
from app.inspection import NOTES, PROBLEMS, Findings, Note, Pick, Rows, Sheet, read_rows
from app.lines import (
    RULES_VERSION,
    ZERO,
    Currency,
    Layout,
    LineType,
    Outcome,
    Reader,
    Reason,
    Record,
    SideKind,
    SideState,
)
from app.money import Money, money_context
from app.raw_files import RawFileStore
from app.reports import COST_LISTS, ORDER_REPORTS, REPORTS, SIDE_REPORTS, ReportType
from app.sessions import CurrentMember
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

SHOWN = 100
MAX_STATEMENTS = 1000  # statements and payouts of one upload. A real one has a few
MAX_LABELS = 1000

REASONS: dict[Reason, str] = {
    "unknown_line_type": "The app does not know this label, so it cannot tell what the amount is.",
    "unreadable_amount": "The amount that the row needs is empty or is not a number.",
    "unreadable_date": "The row has no date that can be read, and it cannot be placed in time without one.",
    "unreadable_reference": "A number that the row needs is missing or unusable. The label says which one and why.",
    "missing_sku": "The product code is missing or cannot be used.",
    "unsupported_currency": "The row is not in the currency of this upload, and the app does not convert money.",
    "amounts_do_not_add_up": "The amounts of this row do not give the total that the row states.",
    "conflicting_signs": "The plus or minus signs of this row do not fit the other rows of this file.",
    "conflicting_columns": "Two columns for the same thing have different values, so it is unclear which one counts.",
    "conflicting_statement_facts": "The statement gives its period or total in two different ways.",
    "duplicate_payout": "This payout number appears more than once.",
    "period_already_imported": "An earlier import ends on this day, so this row may already be saved.",
    "other_marketplace": "This row is from another marketplace, so it must not count for this account.",
    "duplicate_row": "Another file or sheet of this upload has exactly the same row.",
    "duplicate_reference": "Another row has the same reference number, item and amount, so this money may count twice.",
    "broken_row": "The cells of this row cannot be told apart, because a quotation mark is in the wrong place.",
    "member_decision": "The app can read this row now, but an earlier decision of a member took its place.",
}

ToCheck = Literal[
    "noon_fee_sign",
    "noon_partner_sku_header",
    "amazon_item_price_vat",
    "date_format",
    "amazon_labels",
    "noon_sales_vat",
    "amazon_fee_vat",
    "noon_orders_layout",
    "amazon_side_layouts",
    "noon_account_layouts",
    "noon_partial_refunds",
]
_ALL_NOON: tuple[ReportType, ...] = (
    "noon_statement_detail",
    "noon_transactions",
    "noon_statement_report",
    "noon_payout_summary",
)
# Open until they are compared with real exports. They never stop a conversion.
TO_CHECK: tuple[tuple[ToCheck, tuple[ReportType, ...], str], ...] = (
    ("noon_fee_sign", _ALL_NOON, "Whether Noon writes fees as negative numbers. The app takes it from the row totals."),
    ("noon_partner_sku_header", _ALL_NOON[:3], "Which header real Noon exports use for the partner SKU."),
    ("amazon_item_price_vat", ("amazon_ae_all_orders",), "Whether item-price includes VAT. It is shown as printed."),
    (
        "date_format",
        tuple(REPORTS),
        "How real exports write dates. The day comes first in 01/02/2026, unless the file shows otherwise.",
    ),
    ("amazon_labels", ("amazon_ae_settlement_v2",), "Which labels real settlements use. Unknown ones stay unmapped."),
    ("noon_sales_vat", _ALL_NOON[:3], "Whether Noon's sales amounts include VAT. Until then it is unknown."),
    ("amazon_fee_vat", ("amazon_ae_settlement_v2",), "Whether Amazon's fees include VAT. Until then it is unknown."),
    ("noon_orders_layout", ("noon_orders",), "Which headers and statuses Noon's orders export really has."),
    (
        "amazon_side_layouts",
        ("amazon_fba_returns", "amazon_fba_reimbursements"),
        "Whether the returns and reimbursements reports of Amazon.ae have the headers that Amazon documents.",
    ),
    (
        "noon_account_layouts",
        ("noon_statement_of_account", "noon_fee_documents", "noon_stock_report"),
        "Which sheets and headers this report of Noon really has. Noon does not publish them.",
    ),
    (
        "noon_partial_refunds",
        ("noon_statement_detail",),
        "How Noon shows a partial refund, and whether it gives the referral fee back when an item is returned.",
    ),
)


class RowCounts(BaseModel):
    """read = converted + ignored + held_for_review, always."""

    read: int
    converted: int
    ignored: dict[str, int]
    held_for_review: int


class LineTotal(BaseModel):
    line_type: LineType
    lines: int
    amount: Money


class StatementCheck(BaseModel):
    statement_ref: str | None  # null if the report does not name one
    period_start: date | None
    period_end: date | None
    period_is_from_rows: bool  # true if the report does not state it clearly
    rows_without_date: int  # converted rows without a day of their own. They belong to the stated period
    unclear: list[str]  # facts of the statement that are unreadable or contradict each other, and are not used
    totals: list[LineTotal]  # converted lines only
    held_amount: Money
    read_total: Money  # held rows included, so that a gap stays visible
    stated_total: Money | None
    difference: Money | None
    balance: Literal["passed", "failed", "not_possible"]  # not possible if the report states no clear total


class PayoutFound(BaseModel):
    payout_ref: str
    paid_on: date | None
    amount: Money


class OrdersFound(BaseModel):
    orders: int
    quantity: int
    item_price: Money  # the value of all units, before discounts
    without_price: int = 0  # rows of an export that has no amounts
    discount: Money | None = None  # apart from it, and never taken off. Null if the report does not say it
    vat: Money
    item_price_includes_vat: None = None  # not known until it is checked on a real export


class CostsFound(BaseModel):
    """Products with what one unit costs. No money of a statement."""

    products: int


class SideTotal(BaseModel):
    """Rows of a list next to the statements. Their amounts are in no other total."""

    kind: SideKind
    state: SideState
    rows: int
    amount: Money
    rows_without_amount: int


class Converted(BaseModel):
    totals: list[LineTotal]
    statements: list[StatementCheck]
    payouts: list[PayoutFound]
    orders: OrdersFound | None
    side_records: list[SideTotal] = []
    costs: CostsFound | None = None
    unmapped_labels: list["UnknownLabel"] = []  # in the lines of type "unmapped". The most frequent ones


class FileNote(BaseModel):
    file_id: UUID
    code: Note
    detail: str


class HeldReason(BaseModel):
    reason: Reason
    detail: str
    rows: int
    amount: Money  # of the rows whose amount can be read


class HeldRow(BaseModel):
    file_id: UUID
    sheet_number: int = 1
    sheet: str | None
    row_number: int
    reason: Reason
    detail: str
    label: str | None  # the label, columns or fact that the reason is about
    order_ref: str | None
    posted_on: date | None = None
    amount: Money | None
    action: "Action" = "upload_again"


Action = Literal[
    "classify",  # the amount was read. It can be accepted, corrected or skipped
    "adjust",  # no amount in the currency of the upload was read, so a member can type it, or skip the row
    "skip_only",  # another marketplace's money cannot count here
    "upload_again",  # it belongs to no statement that is saved. A better file helps, or the row is skipped
]


def action_for(kind: ReportType, reason: Reason, amount: Decimal | None, *, has_statement: bool) -> Action:
    if kind in (*ORDER_REPORTS, *SIDE_REPORTS, *COST_LISTS, "noon_payout_summary") or not has_statement:
        return "upload_again"
    if reason == "other_marketplace":
        return "skip_only"
    return "adjust" if amount is None or reason == "unsupported_currency" else "classify"


class UnknownLabel(BaseModel):
    """The app does not know it, so its amounts are in the payout and in no other figure."""

    label: str | None
    rows: int
    amount: Money


class HeldForReview(BaseModel):
    """In none of the converted totals."""

    rows: int
    amount: Money
    reasons: list[HeldReason]
    items: list[HeldRow]  # the first ones


class LiveCheck(BaseModel):
    code: ToCheck
    detail: str


class Reading(BaseModel):
    marketplace_account_id: UUID
    report_type: ReportType
    rows: RowCounts
    converted: Converted
    held_for_review: HeldForReview
    to_check_on_a_live_export: list[LiveCheck]
    file_notes: list[FileNote] = []  # what was odd about a file that was read all the same


class Validation(Reading):
    upload: Upload
    problems: dict[UUID, ReportFileProblem]  # by file. The upload goes on with the other files, if there are any


class TooManyStatements(Exception):
    pass


Place = tuple[str, int, int]  # file id, sheet and row
Totals = dict[LineType, list[Decimal]]  # number of lines, and amount


def _no_totals() -> Totals:
    return defaultdict(lambda: [ZERO, ZERO])


@dataclass
class Statement:
    totals: Totals = field(default_factory=_no_totals)
    read: Decimal = ZERO
    held: Decimal = ZERO
    without_date: int = 0
    first: date | None = None
    last: date | None = None


@dataclass(frozen=True)
class Exact:
    """Counts, and sums of money. Each pair is a number of rows or lines and their amount."""

    rows_read: int
    converted: int
    ignored: int
    held: tuple[int, Decimal]
    lines: dict[LineType, tuple[int, Decimal]]
    orders: tuple[int, Decimal]
    sides: tuple[int, Decimal, Decimal]  # with their VAT


class Book:
    """Adds up what the rows are, and keeps the rows themselves in a file. Its memory does not grow with them."""

    def __init__(
        self,
        account_id: UUID,
        kind: ReportType,
        imported: list[tuple[date, date]],
        currency: Currency | None = None,
        rows: BinaryIO | None = None,
        choices: Choices | None = None,
    ) -> None:
        self.account_id = account_id
        self.kind = kind
        said = choices or Choices()
        self.period = said.period
        self.currency = currency or Currency(None)
        self.reader = Reader(kind, imported, currency=self.currency, month_first=said.month_first)
        self.statements: dict[str | None, Statement] = {}
        self.payouts: list[PayoutFound] = []
        self._rows = rows
        self._kept_apart: dict[Place, tuple[Reason, str | None]] = {}
        basis = [RULES_VERSION, kind, str(account_id), self.currency.code, self.currency.stated, said.model_dump_json()]
        self._digest = hashlib.sha256(json.dumps(basis).encode())
        self.rows_read = self._converted = 0
        self._ignored: Counter[str] = Counter()
        self._totals = _no_totals()
        self._reasons: dict[Reason, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
        self._labels: dict[str | None, list[Decimal]] = {}
        self._held: list[tuple[str | None, HeldRow]] = []  # with the statement
        self._orders = OrdersFound(orders=0, quantity=0, item_price=ZERO, vat=ZERO)
        self._sides: dict[tuple[SideKind, SideState], list[Decimal]] = defaultdict(lambda: [ZERO, ZERO, ZERO])
        self._side_vat = ZERO
        self.notes: list[FileNote] = []

    def add_file(self, file_id: UUID, sheets: list[Sheet], picks: list[Pick], rows: Rows) -> int:
        layouts = {
            pick.sheet: Layout(
                [(name, REPORTS[self.kind].fields[name]) for name in sheets[pick.sheet].names if name],
                is_partial=is_partial(self.kind, sheets[pick.sheet]),
            )
            for pick in picks
        }
        place = (0, 0)

        def records() -> Iterator[Record]:
            nonlocal place
            for sheet, number, cells in rows:
                place = sheet, number
                yield layouts[sheet].record(cells)

        before = self.rows_read
        # The reader takes one row at a time, so `place` belongs to the outcome that it just gave.
        for outcome in self.reader.read(
            records, dates_from_1904=rows.dates_from_1904, place=lambda: (file_id, place[0])
        ):
            with money_context():
                self._add(outcome)
            self._keep(file_id, *place, outcome)
            if outcome.reason and len(self._held) < SHOWN:
                shown = _shown(file_id, place[0] + 1, sheets[place[0]].name, place[1], outcome)
                self._held.append((outcome.statement, shown))
        return self.rows_read - before

    def _keep(self, file_id: UUID, sheet: int, number: int, row: Outcome) -> None:
        kept = {
            "file": str(file_id),
            "sheet": sheet + 1,
            "row": number,
            "statement": row.statement,
            "lines": [[line.line_type, str(line.amount), line.name, line.including_vat] for line in row.lines],
            "payout": row.payout and [row.payout.payout_ref, _text(row.payout.paid_on), str(row.payout.amount)],
            "order": row.order and {name: _json(value) for name, value in vars(row.order).items()},
            "side": row.side and {name: _json(value) for name, value in vars(row.side).items()},
            "cost": row.cost and {name: _json(value) for name, value in vars(row.cost).items()},
            "refs": row.refs and {name: _json(value) for name, value in vars(row.refs).items()},
            "ignored": row.ignored,
            "reason": row.reason,
            "name": row.name,
            "amount": _text(row.amount),
            "order_ref": row.order_ref,
            "sku": row.sku,
            "posted_on": _text(row.posted_on),
            "posted_at": _text(row.posted_at),
            "currency": row.currency,
        }
        line = json.dumps(kept, separators=(",", ":")).encode() + b"\n"
        self._digest.update(line)
        if self._rows and not row.ignored:
            self._rows.write(line)

    def kept_rows(self) -> Iterator[dict[str, Any]]:
        if self._rows is None:
            raise RuntimeError("The rows were not kept")
        self._rows.seek(0)
        for line in self._rows:
            row = json.loads(line)
            place = place_of(row)
            if place in self._kept_apart:
                reason, name = self._kept_apart[place]
                row |= {"lines": [], "reason": reason, "name": name}
            yield row

    def keep_apart(self, row: dict[str, Any], label: str | None, reason: Reason = "member_decision") -> None:
        """Holds a row that was converted, because a member's decision about it goes first, or because the same money is
        saved already. Call it once for a row."""
        self._kept_apart[place_of(row)] = reason, label
        amount = Decimal(row["amount"])
        statement = self.statements[row["statement"]]
        with money_context():
            for line_type, text, name, _ in row["lines"]:
                if line_type == "unmapped":
                    self._label(name, -1, -Decimal(text))
                for total in (statement.totals, self._totals):
                    total[line_type][0] -= 1
                    total[line_type][1] -= Decimal(text)
                    if not total[line_type][0]:
                        del total[line_type]
            self._converted -= 1
            statement.without_date -= row["posted_on"] is None
            statement.held += amount
            self._reasons[reason][0] += 1
            self._reasons[reason][1] += amount
        if len(self._held) < SHOWN:
            held = HeldRow(
                file_id=UUID(row["file"]),
                sheet_number=row["sheet"],
                sheet=None,
                row_number=row["row"],
                reason=reason,
                detail=REASONS[reason],
                label=label,
                order_ref=row["order_ref"],
                posted_on=row["posted_on"],
                amount=amount,
            )
            self._held.append((row["statement"], held))

    def _add(self, row: Outcome) -> None:
        self.rows_read += 1
        if max(len(self.payouts), len(self.statements), len(self.reader.amazon.statements)) > MAX_STATEMENTS:
            raise TooManyStatements
        if row.ignored:
            self._ignored[row.ignored] += 1
            if row.ignored == "statement_header":
                self.statements.setdefault(row.statement, Statement())
            return
        if row.reason:
            reason = self._reasons[row.reason]
            reason[0] += 1
            reason[1] += row.amount or ZERO
        else:
            self._converted += 1
        if row.order:
            self._orders.orders += 1
            self._orders.quantity += row.order.quantity
            self._orders.item_price += row.order.item_price or ZERO
            self._orders.without_price += row.order.item_price is None
            self._orders.vat += row.order.vat or ZERO
            if row.order.discount is not None:
                self._orders.discount = (self._orders.discount or ZERO) + row.order.discount
        if row.side:
            total = self._sides[row.side.kind, row.side.state]
            total[0] += 1
            total[1] += row.side.amount or ZERO
            total[2] += row.side.amount is None
            self._side_vat += row.side.vat or ZERO
        if row.payout:
            found = PayoutFound(payout_ref=row.payout.payout_ref, paid_on=row.payout.paid_on, amount=row.payout.amount)
            self.payouts.append(found)
        if self.kind not in ORDER_REPORTS + SIDE_REPORTS + COST_LISTS:
            self._add_to_statement(self.statements.setdefault(row.statement, Statement()), row)

    def _add_to_statement(self, statement: Statement, row: Outcome) -> None:
        if not row.payout:
            statement.read += row.amount or ZERO
        if row.reason:
            statement.held += row.amount or ZERO
            return  # a date of a held row must not stretch the period
        for line in row.lines:
            for total in (statement.totals[line.line_type], self._totals[line.line_type]):
                total[0] += 1
                total[1] += line.amount
            if line.line_type == "unmapped":
                self._label(line.name, 1, line.amount)
        statement.without_date += row.posted_on is None
        dates = row.period or (row.posted_on, row.posted_on)
        if dates[0] and dates[1]:
            statement.first = min(statement.first or dates[0], dates[0])
            statement.last = max(statement.last or dates[1], dates[1])

    def _label(self, name: str | None, rows: int, amount: Decimal) -> None:
        known = name if name in self._labels or len(self._labels) < MAX_LABELS else None
        total = self._labels.setdefault(known, [ZERO, ZERO])
        total[0] += rows
        total[1] += amount
        if not total[0]:
            del self._labels[known]

    def fingerprint(self, also: object) -> str:
        """Of every row and what it was read as. `also` is what saving would change in the database."""
        digest = self._digest.copy()
        digest.update(json.dumps(also).encode())
        return digest.hexdigest()

    def exact(self) -> "Exact":
        """What saving has to give, without rounding."""
        held = self._reasons.values()
        with money_context():
            return Exact(
                rows_read=self.rows_read,
                converted=self._converted,
                ignored=sum(self._ignored.values()),
                held=(sum(int(count) for count, _ in held), sum((total for _, total in held), ZERO)),
                lines={kind: (int(count), total) for kind, (count, total) in self._totals.items()},
                orders=(self._orders.orders, self._orders.item_price),
                sides=(
                    sum(int(total[0]) for total in self._sides.values()),
                    sum((total[1] for total in self._sides.values()), ZERO),
                    self._side_vat,
                ),
            )

    def result(self) -> dict[str, Any]:
        with money_context():
            statements = [
                self.check(name, statement)
                for name, statement in self.statements.items()
                if self.kind != "noon_payout_summary" and (statement.totals or name or statement.held)
            ]
            held = sum((total for _, total in self._reasons.values()), ZERO)
        stated = [
            PayoutFound(payout_ref=name, paid_on=facts.paid_on, amount=total)
            for name, facts in self.reader.amazon.statements.items()
            if name and (total := facts.total_in(self.currency)) is not None
        ]
        labels = sorted(self._labels.items(), key=lambda item: -item[1][0])[:SHOWN]
        return {
            "marketplace_account_id": self.account_id,
            "report_type": self.kind,
            "rows": RowCounts(
                read=self.rows_read,
                converted=self._converted,
                ignored=dict(self._ignored),
                held_for_review=sum(int(count) for count, _ in self._reasons.values()),
            ),
            "converted": Converted(
                totals=_totals(self._totals),
                statements=statements,
                payouts=self.payouts + stated,
                unmapped_labels=[
                    UnknownLabel(label=label, rows=int(count), amount=amount) for label, (count, amount) in labels
                ],
                orders=self._orders if self.kind in ORDER_REPORTS else None,
                side_records=[
                    SideTotal(kind=kind, state=state, rows=int(rows), amount=amount, rows_without_amount=int(without))
                    for (kind, state), (rows, amount, without) in sorted(self._sides.items())
                ],
                costs=CostsFound(products=self._converted) if self.kind in COST_LISTS else None,
            ),
            "held_for_review": HeldForReview(
                rows=sum(int(count) for count, _ in self._reasons.values()),
                amount=held,
                reasons=[
                    HeldReason(reason=reason, detail=REASONS[reason], rows=int(count), amount=amount)
                    for reason, (count, amount) in sorted(self._reasons.items(), key=lambda item: -item[1][0])
                ],
                items=[
                    row.model_copy(
                        update={
                            "action": action_for(
                                self.kind, row.reason, row.amount, has_statement=self.will_save(statement)
                            )
                        }
                    )
                    for statement, row in self._held
                ],
            ),
            "to_check_on_a_live_export": [
                LiveCheck(code=code, detail=detail) for code, kinds, detail in TO_CHECK if self.kind in kinds
            ],
            "file_notes": self.notes,
        }

    def will_save(self, name: str | None) -> bool:
        """Whether this statement can be saved. Without any date, no period can be told."""
        statement = self.statements.get(name)
        return statement is not None and self.check(name, statement).period_start is not None

    @property
    def needs_period(self) -> bool:
        """True if rows were converted that have no date anywhere, so that a member has to say the period."""
        return self._converted > 0 and any(
            (statement.totals or name) and self.check(name, statement).period_start is None
            for name, statement in self.statements.items()
        )

    def check(self, name: str | None, statement: Statement) -> StatementCheck:
        facts = self.reader.amazon.statements.get(name)
        start, end, is_from_rows = facts.period_start if facts else None, facts.period_end if facts else None, False
        if start is None or end is None or start > end:
            start, end, is_from_rows = statement.first, statement.last, True
            if (start is None or end is None) and self.period and (statement.totals or name):
                (start, end), is_from_rows = self.period, False
        stated = facts.total_in(self.currency) if facts else None
        difference = None if stated is None else statement.read - stated
        return StatementCheck(
            statement_ref=name,
            period_start=start,
            period_end=end,
            period_is_from_rows=is_from_rows,
            rows_without_date=statement.without_date,
            unclear=facts.unclear if facts else [],
            totals=_totals(statement.totals),
            held_amount=statement.held,
            read_total=statement.read,
            stated_total=stated,
            difference=difference,
            balance="not_possible" if difference is None else "failed" if difference else "passed",
        )


def place_of(row: dict[str, Any]) -> Place:
    """Of a row from `Book.kept_rows`."""
    return row["file"], row["sheet"], row["row"]


def _json(value: object) -> object:
    if isinstance(value, tuple):
        return [str(item) for item in value]
    return value if isinstance(value, int) else _text(value)


def _text(value: object) -> str | None:
    return None if value is None else str(value)


def _totals(totals: Totals) -> list[LineTotal]:
    return [LineTotal(line_type=kind, lines=int(count), amount=sum_) for kind, (count, sum_) in sorted(totals.items())]


@contextmanager
def read_everything(
    files: list[WaitingFile],
    store: RawFileStore,
    request: Request,
    identified: Identified,
    imported: list[tuple[date, date]],
) -> Iterator[tuple[Book, Problems, dict[UUID, Findings]]]:
    """The rows stay readable until the end of the `with` block."""
    account_id, kind, currency, choices = identified
    with tempfile.TemporaryFile() as kept:
        book = Book(account_id, kind, imported, currency, kept, choices)
        problems: Problems = {}
        empty: Problems = {}

        def visit(
            file_id: UUID, file_type: str, found: Findings, content: BinaryIO, seconds: float, allow_no_limits: bool
        ) -> None:
            arrange_as_stored(file_id, found, kind, choices)
            used = used_sheets(found, kind)
            picks = [
                Pick(
                    sheet=index,
                    header_row=sheet.header_row or 0,
                    columns=[number for number, name in enumerate(sheet.names, start=1) if name],
                )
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
                        empty[file_id] = ReportFileProblem(code="no_rows", detail="This report has no rows.")
                except TooManyStatements:
                    detail = f"This report has more than {MAX_STATEMENTS:,} statements or payouts."
                    problems[file_id] = ReportFileProblem(code="too_many_statements", detail=detail)
                if book.reader.has_unclear_days:
                    found.notes.append("month_first" if choices.month_first else "day_first")
                if book.reader.has_unread_currency:
                    found.notes.append("currency_unread")
                if book.reader.amazon.has_positive_fees:
                    found.notes.append("fees_positive")

        findings = open_files(files, store, request, visit)
        problems = file_problems(findings) | problems
        book.notes = [
            FileNote(file_id=file_id, code=note, detail=NOTES[note])
            for file_id, found in findings.items()
            for note in found.notes
        ]
        if not problems and not book.rows_read:
            problems = empty
        yield (Book(account_id, kind, imported) if problems else book), problems, findings


router = APIRouter(prefix="/v1/uploads", tags=["uploads"])


@router.post("/{upload_id}/validate")
def validate_upload(upload_id: UUID, member: CurrentMember, store: RawFiles, request: Request) -> Validation:
    """Step 5. Converts every row that is understood. All others are held for review and do not end the upload."""
    steps: tuple[State, ...] = ("mapped", "validated")
    files = files_to_open(member, upload_id, steps)
    with member.transaction() as connection:
        identified = identified_as(connection, member.organization_id, upload_id)
        imported = periods_in_the_way(connection, member.organization_id, upload_id, files, identified)
    with read_everything(files, store, request, identified, imported) as (book, problems, _):
        if problems and len(problems) == len(files):
            refuse_upload(member, upload_id, files, steps, first_code(problems), store)
        elif not problems:
            with member.transaction() as connection:
                if lock_step(connection, member.organization_id, upload_id, files, steps) == "mapped":
                    move_on(connection, member, upload_id, "validated")
        else:
            go_on_without(member, upload_id, files, steps, problems, store)
            again = validate_upload(upload_id, member, store, request)
            return again.model_copy(update={"problems": problems | again.problems})
        return Validation(upload=get_upload(upload_id, member), problems=problems, **book.result())


def go_on_without(
    member: CurrentMember,
    upload_id: UUID,
    files: list[WaitingFile],
    steps: tuple[State, ...],
    problems: Problems,
    store: RawFileStore,
) -> None:
    """One file that cannot be read must not stop the others."""
    with member.transaction() as connection:
        lock_step(connection, member.organization_id, upload_id, files, steps)
        set_aside(connection, member, upload_id, {file_id: problem.code for file_id, problem in problems.items()})
    delete_raw_files(member, upload_id, store, only=list(problems))


def periods_in_the_way(
    connection: Any, organization_id: UUID, upload_id: UUID, files: list[WaitingFile], identified: Identified
) -> list[Any]:
    account_id, kind, _, choices = identified
    again = earlier_uploads(
        connection, organization_id, upload_id, files, account_id, kind, replace=choices.replace
    ).rebuilds
    return imported_periods(connection, organization_id, account_id, kind, again)


def imported_periods(
    connection: Any, organization_id: UUID, account_id: UUID, kind: ReportType, rebuilds: list[UUID]
) -> list[Any]:
    """Of the saved exports of this report that name no statement. One that is read again does not stand in its way."""
    rows = connection.execute(
        """select s.period_start, s.period_end from app.statements s
           join app.upload_batches b on b.organization_id = s.organization_id and b.id = s.upload_batch_id
           where s.organization_id = %s and s.marketplace_account_id = %s and s.superseded_at is null
             and b.report_type = %s and s.statement_ref like 'export-%%'
             and s.upload_batch_id <> all(%s)
           order by 1, 2, s.id""",
        [organization_id, account_id, kind, rebuilds],
    ).fetchall()
    return [(row[0], row[1]) for row in rows]


def _shown(file_id: UUID, sheet_number: int, sheet: str | None, number: int, row: Outcome) -> HeldRow:
    assert row.reason
    return HeldRow(
        file_id=file_id,
        sheet_number=sheet_number,
        sheet=sheet,
        row_number=number,
        reason=row.reason,
        detail=REASONS[row.reason],
        label=row.name,
        order_ref=row.order_ref,
        posted_on=row.posted_on,
        amount=row.amount,
    )
