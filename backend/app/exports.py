"""Downloads as CSV files, and one ZIP file with every saved record.

Text from marketplaces and members can start like a formula, and a spreadsheet program would run it. So every text cell
that starts that way gets a quote mark in front. Amounts are written from Decimal and stay numbers. The rule is in
docs/SECURITY_THREAT_MODEL.md, and `cell` is the only way into a file.

A file is written to the end before the first byte is sent. So a problem is an error message and never half a file,
and a slow download holds no database connection.
"""

import threading
import time
import zipfile
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from tempfile import SpooledTemporaryFile
from typing import IO, Annotated, Any, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from psycopg import Connection, Cursor
from psycopg.rows import dict_row

from app.analytics import NotCounted, Source, check_range, choose, fill, load_sources
from app.audit import record
from app.currencies import AskedCurrency, shown_currency
from app.errors import AppError
from app.expenses import BusinessDate
from app.lifecycle import MarketplaceFilter, orders_of_range
from app.limits import RecentCounts
from app.money import FILS
from app.payouts import Payout, payouts_of
from app.products import Known, build_products, load_catalog
from app.sessions import CurrentMember, CurrentOwner, Member
from app.validation import REASONS

MAX_ROWS = 500_000
AT_ONCE = 2
WINDOW_SECONDS = 60 * 60
PER_MEMBER = 60
PER_ORGANIZATION = 120
EVERYTHING_PER_ORGANIZATION = 6
_IN_MEMORY = 4 * 1024 * 1024
_CHUNK = 64 * 1024

Kind = Literal["statement-lines", "held-rows", "orders", "payouts", "products", "expenses"]
type Cell = str | Decimal | int | bool | date | datetime | UUID | None
type Table = tuple[Sequence[str], Iterable[Sequence[Cell]]]

_FORMULA_STARTS = frozenset("=+-@\t\r\n＝＋－＠")


# Cells


def cell(value: Cell) -> str:
    """Only text can hide a formula, so the type decides. An amount such as -12.50 must stay a number."""
    match value:
        case None:
            return ""
        case bool():
            return "Yes" if value else "No"
        case Decimal():
            return _amount(value)
        case int():
            return str(value)
        case datetime():
            return value.isoformat(timespec="seconds")
        case date():
            return value.isoformat()
        case UUID():
            return str(value)
        case str():
            return _text(value)
    raise TypeError(f"No cell for {type(value).__name__}")


def _text(value: str) -> str:
    starts = value[:1] in _FORMULA_STARTS or value.lstrip()[:1] in _FORMULA_STARTS
    if value and starts:
        value = "'" + value
    return '"' + value.replace('"', '""') + '"'


def _amount(value: Decimal) -> str:
    """Two decimals, and more only where a report printed more. Never rounded, so the rows still add up."""
    if not value.is_finite():
        raise ValueError("An amount must be a finite number")
    short = value.quantize(FILS)
    exact = short if short == value else value.normalize()
    return format(exact.copy_abs() if exact.is_zero() else exact, "f")


def write_csv(file: IO[bytes], table: Table, limit: int | None = MAX_ROWS) -> int:
    """Returns the number of rows below the header."""
    header, rows = table
    # Excel reads Arabic text correctly only if the file starts with this mark
    file.write(b"\xef\xbb\xbf" + _line(header))
    count = 0
    for row in rows:
        count += 1
        if limit is not None and count > limit:
            raise AppError(f"This file would have more than {limit:,} rows. Choose a shorter date range.", 422)
        if len(row) != len(header):
            raise ValueError("A row does not fit its header")
        file.write(_line(row))
    return count


def _line(cells: Iterable[Cell]) -> bytes:
    return (",".join(map(cell, cells)) + "\r\n").encode()


# The files of a date range


class Asked:
    """What the person chose, inside a transaction of theirs."""

    def __init__(
        self,
        connection: Connection,
        organization_id: UUID,
        start: date,
        end: date,
        marketplace: MarketplaceFilter,
        currency: str,
    ) -> None:
        self.connection = connection
        self.organization_id = organization_id
        self.start = start
        self.end = end
        self.marketplace = marketplace
        self.currency = currency  # of every amount in the file, and in the header of its column

    def cursor(self) -> Cursor[dict[str, Any]]:
        return self.connection.cursor(row_factory=dict_row)

    def sources(self, cursor: Cursor[dict[str, Any]]) -> tuple[list[Source], list[Source]]:
        """All, and those that end in the range, as on every page."""
        everything = load_sources(cursor, self.organization_id, self.marketplace, self.currency)
        choose(everything)
        return everything, [source for source in everything if self.start <= source.end <= self.end]

    def stream(self, query: str, values: dict[str, Any]) -> Iterator[dict[str, Any]]:
        return _stream(self.connection, query, values)


def _stream(connection: Connection, query: str, values: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Fetches part by part, so a large table never has to fit in memory."""
    with connection.cursor(name="export", row_factory=dict_row) as cursor:
        cursor.itersize = 2000
        cursor.execute(query, values)
        yield from cursor


_COUNTS: dict[NotCounted | None, str] = {
    None: "Yes",
    "same_money": "No, another report has the same money",
    "payout_list": "No, a list of payouts",
    "orders": "No, an orders report",
    "side_list": "No, a list",
    "no_statement": "No, it names no statement",
}
_STATEMENT = ("Marketplace", "Account", "Statement", "Period start", "Period end")


def _of_statement(source: Source) -> tuple[Cell, ...]:
    return source.marketplace, source.account, source.ref, source.start, source.end


def statement_lines(asked: Asked) -> Table:
    """The rows that count add up to the net payout of the same range on the Analytics page."""
    header = (
        *_STATEMENT, "Report type", "Sheet", "Row", "Posted on", "Order", "Product code", "Line type", "Label",
        "Amount without VAT ({})", "VAT ({})", "Amount with VAT ({})", "VAT treatment", "VAT source",
        "Where it comes from", "Counts in the figures", "Item", "Shipment", "Reference number",
        "Marketplace SKU", "Shipped on", "Delivered on",
    )  # fmt: skip
    with asked.cursor() as cursor:
        _, now = asked.sources(cursor)
    by_id = {source.id: source for source in now if source.id}
    origins = {
        "report": "Report",
        "classification": "Held row, classified by hand",
        "adjustment": "Held row, amount entered by hand",
    }

    def rows() -> Iterator[Sequence[Cell]]:
        found = asked.stream(
            """select l.statement_id, l.sheet_number, l.row_number, l.component, l.posted_on, l.order_ref,
                      l.marketplace_sku, l.line_type, l.fee_name, l.amount_ex_vat, l.vat_amount, l.amount_inc_vat,
                      l.vat_treatment, l.vat_source, 'report' as origin, l.id, l.item_ref, l.awb_ref, l.record_ref,
                      l.other_sku, l.shipped_on, l.delivered_on
               from app.statement_lines l
               where l.organization_id = %(organization)s and l.statement_id = any(%(statements)s)
               union all
               select held.statement_id, held.sheet_number, held.row_number, 0, held.posted_on, held.order_ref,
                      held.marketplace_sku, decision.classification, held.fee_name, null, null, decision.amount,
                      'unknown', null, decision.kind, decision.id, null, null, null, null, null, null
               from app.held_row_decisions decision
               join app.quarantined_lines held
                 on held.organization_id = decision.organization_id and held.id = decision.quarantined_line_id
               where held.organization_id = %(organization)s and held.statement_id = any(%(statements)s)
                 and decision.voided_at is null
               order by statement_id, sheet_number, row_number, component, id""",
            {"organization": asked.organization_id, "statements": list(by_id)},
        )
        for row in found:
            source = by_id[row["statement_id"]]
            yield (
                *_of_statement(source), source.kind, row["sheet_number"], row["row_number"], row["posted_on"],
                row["order_ref"], row["marketplace_sku"], row["line_type"], row["fee_name"], row["amount_ex_vat"],
                row["vat_amount"], row["amount_inc_vat"], row["vat_treatment"], row["vat_source"],
                origins[row["origin"]], _COUNTS[source.not_counted], row["item_ref"], row["awb_ref"],
                row["record_ref"], row["other_sku"], row["shipped_on"], row["delivered_on"],
            )  # fmt: skip

    return header, rows()


def held_rows(asked: Asked) -> Table:
    header = (
        *_STATEMENT, "Report type", "Sheet", "Row", "Posted on", "Order", "Product code", "Label",
        "Amount ({})", "Currency in the file", "Why it is held", "State", "Decided as", "Decided amount ({})",
        "Decided at",
    )  # fmt: skip
    with asked.cursor() as cursor:
        _, now = asked.sources(cursor)
    by_id = {source.id: source for source in now if source.id}
    by_upload = {source.upload_id: source for source in now if not source.id}

    def rows() -> Iterator[Sequence[Cell]]:
        found = asked.stream(
            """select held.statement_id, file.upload_batch_id, held.sheet_number, held.row_number, held.posted_on,
                      held.order_ref, held.marketplace_sku, held.fee_name, held.amount, held.currency_text, held.reason,
                      held.resolution, decision.classification, decision.amount as decided, decision.decided_at
               from app.quarantined_lines held
               join app.upload_files file on file.organization_id = held.organization_id
                 and file.id = held.upload_file_id
               left join app.held_row_decisions decision on decision.organization_id = held.organization_id
                 and decision.quarantined_line_id = held.id and decision.voided_at is null
               where held.organization_id = %(organization)s
                 and (held.statement_id = any(%(statements)s)
                      or held.statement_id is null and file.upload_batch_id = any(%(uploads)s))
               order by held.statement_id, file.upload_batch_id, held.sheet_number, held.row_number, held.id""",
            {"organization": asked.organization_id, "statements": list(by_id), "uploads": list(by_upload)},
        )
        for row in found:
            source = by_id[row["statement_id"]] if row["statement_id"] else by_upload[row["upload_batch_id"]]
            yield (
                *_of_statement(source), source.kind, row["sheet_number"], row["row_number"], row["posted_on"],
                row["order_ref"], row["marketplace_sku"], row["fee_name"], row["amount"], row["currency_text"],
                REASONS[row["reason"]], "Decided" if row["resolution"] else "Waiting, in no figure",
                row["classification"], row["decided"], row["decided_at"],
            )  # fmt: skip

    return header, rows()


def orders(asked: Asked) -> Table:
    header = (
        "Marketplace", "Account", "Order", "Product code", "Other product code", "Quantity", "Sold on",
        "Last posted on", "Stage", "Why", "Match", "What the match rests on", "Price in the orders report ({})",
        "Paid in this range ({})", "Paid on all statements ({})", "Refunds ({})", "Refunds requested ({})",
        "Held rows", "Held amount ({})", "Rows decided by hand", "Statements",
    )  # fmt: skip
    with asked.cursor() as cursor:
        found = orders_of_range(
            cursor, asked.organization_id, asked.marketplace, asked.currency, asked.start, asked.end
        )
    items = [found.view.show(item) for item in found.found]
    items.sort(key=lambda one: (one.sold_on or one.last_posted_on or date.min, one.order_ref, one.sku or ""))
    return header, (
        (
            one.marketplace, one.account, one.order_ref, one.sku, one.other_sku, one.quantity, one.sold_on,
            one.last_posted_on, _words(one.stage), _words(one.stage_reason), _words(one.match),
            " | ".join(_words(why) or "" for why in one.match_reasons), one.order_price, one.net_in_range,
            one.net_total, one.refund_total, one.refund_requested, one.held_rows, one.held_amount, one.manual_rows,
            " | ".join(link.statement_ref for link in one.statements),
        )
        for one in items
    )  # fmt: skip


def payouts(asked: Asked) -> Table:
    header = (
        "Marketplace", "Account", "Payout", "Period start", "Period end", "Paid on", "Sum of the rows ({})",
        "Stated by the statement ({})", "Stated by the list of payouts ({})", "Expected ({})", "FeeDiff",
        "FeeDiff amount ({})", "Held rows", "Held amount ({})", "Bank", "Received ({})", "Received on",
        "Received less expected ({})", "Where it comes from",
    )  # fmt: skip
    origins = {"list": "List of payouts only, in no total"}
    with asked.cursor() as cursor:
        everything, now = asked.sources(cursor)
        fill(cursor, asked.organization_id, now)
        found = payouts_of(cursor, asked.organization_id, everything, now)

    def row(one: Payout) -> Sequence[Cell]:
        said = one.confirmation
        return (
            one.marketplace, one.account, one.payout_ref, one.period_start, one.ended_on, one.paid_on, one.net_payout,
            one.stated, one.listed, one.expected, _words(one.report_check), one.report_difference, one.held_rows,
            one.held_amount, _words(one.state), said.bank_amount if said else None,
            said.received_on if said else None, said.difference if said else None, origins.get(one.origin, "Report"),
        )  # fmt: skip

    return header, map(row, found)


def products(asked: Asked) -> Table:
    header = (
        "Product codes", "Sold items", "Units", "Net sales, lowest ({})", "Net sales, highest ({})",
        "Contribution, lowest ({})", "Contribution, highest ({})", "Product costs ({})",
        "Contribution after product costs, lowest ({})", "Contribution after product costs, highest ({})",
        "Product cost", "Latest unit cost ({})", "Latest unit cost from",
    )  # fmt: skip
    with asked.cursor() as cursor:
        sold = orders_of_range(
            cursor, asked.organization_id, asked.marketplace, asked.currency, asked.start, asked.end, filled=True
        )
        catalog = load_catalog(cursor, asked.organization_id, asked.currency)
    found, _ = build_products(sold, catalog, catalog.product_of)

    def ends(known: Known | None) -> tuple[Cell, Cell]:
        return (known.lowest, known.highest) if known else (None, None)

    return header, (
        (
            " | ".join(f"{code.sku} ({code.account})" for code in one.listings), one.sold_items, one.units,
            *ends(one.net_sales), *ends(one.contribution), one.product_costs,
            *ends(one.contribution_after_product_costs), _words(one.cost_state),
            one.costs[0].unit_cost if one.costs else None, one.costs[0].effective_from if one.costs else None,
        )
        for one in found
    )  # fmt: skip


def expenses(asked: Asked) -> Table:
    """Both marketplaces, because an expense belongs to none."""
    header = (
        "Date", "Description", "Category", "Treatment", "Amount ({})", "VAT in it ({})", "Note", "Scheduled",
        "Reverses the entry", "Entry",
    )  # fmt: skip
    found = asked.stream(
        """select id, expense_date, description, category, treatment, amount, vat_amount, note, is_scheduled,
                  reversal_of
           from app.live_expenses
           where organization_id = %(organization)s and currency = %(currency)s
             and expense_date between %(start)s and %(end)s
           order by expense_date, created_at, id""",
        {
            "organization": asked.organization_id,
            "currency": asked.currency,
            "start": asked.start,
            "end": asked.end,
        },
    )
    return header, (
        (
            row["expense_date"], row["description"], row["category"], _words(row["treatment"]), row["amount"],
            row["vat_amount"], row["note"], row["is_scheduled"], row["reversal_of"], row["id"],
        )
        for row in found
    )  # fmt: skip


def _words(code: str | None) -> str | None:
    return code and code.replace("_", " ").capitalize()


TABLES: dict[Kind, Callable[[Asked], Table]] = {
    "statement-lines": statement_lines,
    "held-rows": held_rows,
    "orders": orders,
    "payouts": payouts,
    "products": products,
    "expenses": expenses,
}

# Every record of the organization, as it is saved. Also what was replaced, taken back or deleted, because this is what
# a seller keeps when an account closes. Raw files are not in it: the app does not keep them.
RECORDS: dict[str, tuple[str, tuple[str, ...], str]] = {
    "accounts": ("marketplace_accounts", ("id", "marketplace", "display_name", "created_at", "archived_at"), "id"),
    "members": ("organization_members", ("user_id", "role", "created_at", "removed_at"), "created_at, id"),
    "uploads": (
        "upload_batches",
        (
            "id", "marketplace_account_id", "state", "report_type", "failure_code", "currency", "currency_found",
            "currency_note", "member_currency", "created_by",
            "created_at", "confirmed_by", "confirmed_at", "seller_refs",
        ),
        "created_at, id",
    ),
    "files": (
        "upload_files",
        (
            "id", "upload_batch_id", "sha256", "size_bytes", "file_type", "created_at", "raw_expires_at",
            "raw_deleted_at", "refused_code",
        ),
        "created_at, id",
    ),
    "statements": (
        "statements",
        (
            "id", "marketplace_account_id", "upload_batch_id", "statement_ref", "period_start", "period_end",
            "period_is_from_rows", "opening_balance", "closing_balance", "stated_total", "currency", "created_at",
            "superseded_at",
        ),
        "period_end, id",
    ),
    "statement-lines": (
        "statement_lines",
        (
            "id", "statement_id", "upload_file_id", "sheet_number", "row_number", "component", "posted_on",
            "order_ref", "marketplace_sku", "line_type", "fee_name", "amount_ex_vat", "vat_amount", "amount_inc_vat",
            "vat_rate", "vat_treatment", "vat_source", "currency", "item_ref", "awb_ref", "record_ref", "other_sku",
            "shipped_on", "delivered_on",
        ),
        "statement_id, sheet_number, row_number, component, id",
    ),
    "held-rows": (
        "quarantined_lines",
        (
            "id", "statement_id", "upload_file_id", "sheet_number", "row_number", "reason", "order_ref",
            "marketplace_sku", "fee_name", "posted_on", "amount", "currency_text", "resolution", "resolved_at",
        ),
        "created_at, id",
    ),
    "held-row-decisions": (
        "held_row_decisions",
        (
            "id", "quarantined_line_id", "kind", "classification", "amount", "decided_by", "decided_at",
            "carried_from", "voided_by", "voided_at",
        ),
        "decided_at, id",
    ),
    "order-lines": (
        "order_lines",
        (
            "id", "marketplace_account_id", "upload_file_id", "sheet_number", "row_number", "order_ref",
            "marketplace_sku", "other_sku", "quantity", "sold_on", "amount_inc_vat", "price_includes_vat",
            "printed_vat", "shipping_amount", "discount_amount", "order_status", "currency", "superseded_at",
            "item_ref", "awb_ref", "delivered_on",
        ),
        "sold_on, id",
    ),
    "lists": (
        "side_records",
        (
            "id", "marketplace_account_id", "upload_file_id", "sheet_number", "row_number", "kind", "state",
            "status_text", "record_ref", "statement_ref", "order_ref", "marketplace_sku", "other_sku", "label",
            "quantity", "happened_on", "period_start", "period_end", "amount", "vat_amount", "currency",
            "superseded_at", "units",
        ),
        "happened_on, id",
    ),
    "payouts": (
        "payouts",
        ("id", "statement_id", "payout_ref", "amount", "paid_on", "currency", "created_at"),
        "created_at, id",
    ),
    "bank-confirmations": (
        "payout_confirmations",
        (
            "id", "marketplace_account_id", "payout_ref", "bank_amount", "received_on", "currency", "confirmed_by",
            "created_at", "voided_by", "voided_at",
        ),
        "created_at, id",
    ),
    "products": ("products", ("id", "sku", "name", "created_at", "archived_at"), "created_at, id"),
    "product-codes": (
        "product_listings",
        ("id", "marketplace_account_id", "marketplace_sku", "product_id", "created_at"),
        "created_at, id",
    ),
    "product-costs": (
        "product_costs",
        (
            "id", "product_id", "unit_cost", "currency", "effective_from", "created_by", "created_at", "voided_by",
            "voided_at",
        ),
        "created_at, id",
    ),
    "expenses": (
        "expenses",
        (
            "id", "expense_date", "description", "category", "treatment", "amount", "vat_amount", "currency", "note",
            "reversal_of", "version", "created_by", "created_at", "updated_by", "updated_at", "deleted_by",
            "deleted_at",
        ),
        "expense_date, id",
    ),
    "expense-history": (
        "expense_revisions",
        ("id", "expense_id", "version", "action", "snapshot", "actor_id", "created_at"),
        "created_at, id",
    ),
    "security-events": (
        "audit_events",
        ("id", "event_type", "entity_type", "entity_id", "details", "actor_id", "created_at"),
        "created_at, id",
    ),
}  # fmt: skip

_READ_ME = """Every record that LedgerPulse holds for this organization, as it was saved.

- Amounts have a point before the decimals. The currency column of uploads.csv says what the amounts of a report are in
  now. The one next to an amount is what it was at the moment of saving. Never add up two currencies.
- Times are in UTC.
- Rows with a date under superseded_at, voided_at or deleted_at were replaced, taken back or deleted. They count in no
  figure, and are here for your history. So do not add up a whole column.
- A text that starts like a formula has a quote mark (') in front, so that a spreadsheet program does not run it.
- People are shown by an id, because the app stores no names or email addresses of members.
- The files you uploaded are not here, because the app does not keep them. Keep your own originals: UAE rules ask for
  records to be kept for years, and this file does not replace them.
"""


def write_everything(file: IO[bytes], connection: Connection, organization_id: UUID) -> int:
    count = 0
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr("README.txt", _READ_ME)
        for name, (table, columns, order) in RECORDS.items():
            # Names from the list above only, never from a request
            chosen = ", ".join(
                f"{one}::text" if one in ("snapshot", "details", "seller_refs") else one for one in columns
            )
            query = f"select {chosen} from app.{table} where organization_id = %(organization)s order by {order}"
            found = _stream(connection, query, {"organization": organization_id})
            with archive.open(f"{name}.csv", "w", force_zip64=True) as part:
                count += write_csv(part, (columns, (tuple(row.values()) for row in found)), limit=None)
    return count


# Limits


class ExportLimits:
    """An export is the heaviest thing that a member can ask for."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._counts = RecentCounts(clock)
        self._places = threading.BoundedSemaphore(AT_ONCE)

    def count(self, member: Member, *, is_everything: bool = False) -> None:
        organization = str(member.organization_id)
        limits = {("member", str(member.user_id)): PER_MEMBER, ("organization", organization): PER_ORGANIZATION}
        if is_everything:
            limits["everything", organization] = EVERYTHING_PER_ORGANIZATION
        self._counts.take(limits, WINDOW_SECONDS, "Too many downloads in the last hour. Please try again later.")

    @contextmanager
    def place(self) -> Iterator[None]:
        if not self._places.acquire(timeout=10):
            raise AppError("Other files are being prepared. Please try again in a minute.", 503, {"Retry-After": "60"})
        try:
            yield
        finally:
            self._places.release()


# Endpoints

router = APIRouter(prefix="/v1/exports", tags=["exports"])


# Before the address with {kind}, which would take this one too
@router.get("/everything", response_class=StreamingResponse)
def export_everything(request: Request, member: CurrentOwner) -> StreamingResponse:
    """For owners: a ZIP file with every saved record, whatever its date."""

    def write(file: IO[bytes], connection: Connection) -> tuple[int, dict[str, str]]:
        return write_everything(file, connection, member.organization_id), {"kind": "everything"}

    return _answer(request, member, write, "ledgerpulse-all-records.zip", "application/zip")


@router.get("/{kind}", response_class=StreamingResponse)
def export_table(
    kind: Kind,
    request: Request,
    member: CurrentMember,
    from_date: Annotated[BusinessDate, Query(alias="from")],
    to_date: Annotated[BusinessDate, Query(alias="to")],
    marketplace: MarketplaceFilter = "all",
    currency: AskedCurrency = None,
) -> StreamingResponse:
    """The rows behind a page, for the same range and marketplace."""
    check_range(from_date, to_date)

    def write(file: IO[bytes], connection: Connection) -> tuple[int, dict[str, str]]:
        with connection.cursor(row_factory=dict_row) as cursor:
            shown = shown_currency(cursor, member.organization_id, currency)
        asked = Asked(connection, member.organization_id, from_date, to_date, marketplace, shown)
        details = {
            "kind": kind, "from": from_date.isoformat(), "to": to_date.isoformat(), "marketplace": marketplace,
            "currency": shown,
        }  # fmt: skip
        header, rows = TABLES[kind](asked)
        named = [name.replace("({})", f"({shown})") for name in header]  # "Amount ({})" is of one currency
        return write_csv(file, (named, rows)), details

    name = f"ledgerpulse-{kind}-{from_date}-to-{to_date}.csv"
    return _answer(request, member, write, name, "text/csv; charset=utf-8")


type Write = Callable[[IO[bytes], Connection], tuple[int, dict[str, str]]]


def _answer(request: Request, member: Member, write: Write, name: str, media_type: str) -> StreamingResponse:
    limits: ExportLimits = request.app.state.export_limits
    limits.count(member, is_everything=media_type == "application/zip")
    file = cast(IO[bytes], SpooledTemporaryFile(max_size=_IN_MEMORY))  # noqa: SIM115, closed after the last byte
    try:
        with limits.place(), member.transaction() as connection:
            rows, details = write(file, connection)
            record(
                connection, member.organization_id, member.user_id, "export.created",
                details=details | {"rows": str(rows)},
            )  # fmt: skip
        size = file.tell()
        file.seek(0)
    except BaseException:
        file.close()
        raise
    return StreamingResponse(
        _parts(file),
        media_type=media_type,
        # An answer that an endpoint builds itself does not get the headers that main.py adds to the others
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Content-Length": str(size),
            "Cache-Control": "no-store",
        },
    )


def _parts(file: IO[bytes]) -> Iterator[bytes]:
    with file:
        while part := file.read(_CHUNK):
            yield part
