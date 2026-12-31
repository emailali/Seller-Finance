"""The month check: do the statements, the statement of account, the invoices, the bank, the orders and the stock
payments of an account say the same?

Everything is compared when it is asked for, so the reports can be uploaded in any order. Nothing here changes a figure
or confirms a payout. A check without its report says so and never passes.
"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from psycopg import Cursor
from psycopg.rows import dict_row
from pydantic import BaseModel

from app.analytics import Range, Source, check_range, choose, fill, load_sources
from app.currencies import AskedCurrency, of_currency, shown_currency
from app.expenses import BusinessDate
from app.lifecycle import MarketplaceFilter
from app.lines import TOLERANCE
from app.money import Money, money_context, to_money
from app.sessions import CurrentMember
from app.vat import ZERO

MAX_MISSING = 100
BANK_DAYS = 5  # a transfer can take these days, so it is not missing before
SAME_AMOUNT_DAYS = 14

Outcome = Literal["matches", "differs", "cannot_check"]
Arrival = Literal[
    "arrived",
    "amount_differs",
    "not_due",  # expected after the last day of the bank statement
    "on_the_way",  # sent at the end of the bank statement
    "missing",  # the bank statement covers the days, and has no such deposit
    "no_bank_statement",
]


class StatementCheck(BaseModel):
    account_id: UUID
    account: str
    statement_ref: str
    ended_on: date
    is_saved: bool  # false if only the statement of account has it
    read: Money | None  # the rows, without held ones
    stated: Money | None  # by the statement of account
    difference: Money | None
    held_rows: int
    charged: Money | None  # fees with their VAT, less credits: what the rows take off the sales and refunds
    invoiced: Money | None  # the invoices, credit notes and claim notes of the statement
    invoice_difference: Money | None
    payout: Outcome
    invoices: Outcome


class PayoutCheck(BaseModel):
    account_id: UUID
    account: str
    statement_ref: str | None
    bank_ref: str | None
    amount: Money
    day: date  # sent, or expected
    is_sent: bool
    state: Arrival
    received: Money | None
    received_on: date | None
    by_amount: bool  # the bank statement has no such number, but one deposit of just this amount in these days


class BalanceCheck(BaseModel):
    account_id: UUID
    account: str
    opening: Money | None
    closing: Money | None
    calculated: Money | None  # opening + the statements - the payouts. Null if a report is missing
    difference: Money | None
    outcome: Outcome


class MissingItem(BaseModel):
    account: str
    order_ref: str
    item_ref: str | None
    delivered_on: date


class OrdersCheck(BaseModel):
    """Items that an orders export shows as delivered in the range."""

    delivered: int
    on_statements: int
    not_yet: int  # delivered after the last statement
    missing: int
    items: list[MissingItem]
    outcome: Outcome


class StockCheck(BaseModel):
    """What a stock report says that was paid for lost and damaged stock."""

    payments: int
    amount: Money
    on_statements: int
    amount_on_statements: Money
    difference: Money
    units_lost: int | None  # null without a stock count
    units_found: int | None
    outcome: Outcome


class Reconciliation(BaseModel):
    period: Range
    marketplace: MarketplaceFilter
    currency: str  # of every amount here
    state: Literal["empty", "differs", "incomplete", "matches"]
    problems: int  # statements, payouts, balances, items and payments that do not match
    statements: list[StatementCheck]
    payouts: list[PayoutCheck]
    arrived: int
    arrived_amount: Money
    not_due: int
    not_due_amount: Money
    bank_until: date | None  # the last day that a bank statement covers
    balances: list[BalanceCheck]
    orders: OrdersCheck | None  # null without an orders export that has delivery dates
    stock: StockCheck | None


Side = dict[str, Any]


def _sum(amounts: Any) -> Decimal:
    with money_context():
        return sum(amounts, ZERO)


def _outcome(difference: Decimal | None) -> Outcome:
    if difference is None:
        return "cannot_check"
    return "matches" if abs(difference) <= TOLERANCE else "differs"


def _less(one: Decimal | None, other: Decimal | None) -> Decimal | None:
    with money_context():
        return None if one is None or other is None else one - other


def _statements(
    sources: Sequence[Source], sides: Sequence[Side], names: dict[UUID, str], start: date, end: date
) -> list[StatementCheck]:
    stated: defaultdict[tuple[UUID, str], list[Side]] = defaultdict(list)
    invoiced: defaultdict[tuple[UUID, str], list[Decimal]] = defaultdict(list)
    for row in sides:
        if row["statement_ref"] and row["kind"] == "statement_total":
            stated[row["account_id"], row["statement_ref"]].append(row)
        elif row["statement_ref"] and row["kind"] == "fee_invoice" and row["amount"] is not None:
            invoiced[row["account_id"], row["statement_ref"]].append(row["amount"])
    found = []
    saved = {(s.account_id, s.ref): s for s in sources if s.ref and s.marketplace == "noon" and s.counts}
    for source in saved.values():
        if not start <= source.end <= end or source.kind not in ("noon_statement_detail", "noon_statement_report"):
            continue
        name = (source.account_id, str(source.ref))
        with money_context():
            sold = _sum(p.amount_inc_vat for p in source.parts if p.line_type in ("sale", "refund"))
            charged = sold - source.net
        total = _sum(row["amount"] for row in stated[name]) if name in stated else source.stated
        documents = _sum(invoiced[name]) if name in invoiced else None
        difference, on_invoices = _less(source.net, total), _less(charged, documents)
        found.append(
            StatementCheck(
                account_id=source.account_id,
                account=source.account,
                statement_ref=name[1],
                ended_on=source.end,
                is_saved=True,
                read=source.net,
                stated=total,
                difference=difference,
                held_rows=source.held_rows,
                charged=charged,
                invoiced=documents,
                invoice_difference=on_invoices,
                payout=_outcome(difference),
                invoices=_outcome(on_invoices),
            )
        )
    for (account_id, ref), rows in stated.items():
        day = max(row["happened_on"] for row in rows)
        if (account_id, ref) not in saved and start <= day <= end:
            found.append(
                StatementCheck(
                    account_id=account_id,
                    account=names[account_id],
                    statement_ref=ref,
                    ended_on=day,
                    is_saved=False,
                    read=None,
                    stated=_sum(row["amount"] for row in rows),
                    difference=None,
                    held_rows=0,
                    charged=None,
                    invoiced=_sum(invoiced[account_id, ref]) if (account_id, ref) in invoiced else None,
                    invoice_difference=None,
                    payout="cannot_check",
                    invoices="cannot_check",
                )
            )
    return sorted(found, key=lambda one: (one.ended_on, one.statement_ref))


def _arrival(payout: Side, days: list[tuple[date, date]]) -> Arrival:
    """Of a payout that is not among the deposits."""
    day = payout["happened_on"]
    if not days or day < min(first for first, _ in days):
        return "no_bank_statement"
    if day > max(last for _, last in days):
        return "on_the_way" if payout["state"] == "done" else "not_due"
    if any(first <= day and day + timedelta(BANK_DAYS) <= last for first, last in days):
        return "missing"
    return "on_the_way" if any(first <= day <= last for first, last in days) else "no_bank_statement"


def _payouts(sides: Sequence[Side], in_range: set[tuple[UUID, str]], start: date, end: date) -> list[PayoutCheck]:
    credits: defaultdict[UUID, list[Side]] = defaultdict(list)
    for row in sides:
        if row["kind"] == "bank_credit" and row["amount"] is not None:
            credits[row["account_id"]].append(row)
    found, taken = [], set()
    payouts = [row for row in sides if row["kind"] == "payout" and row["amount"] is not None]
    # Those with a number first, so that a guess by amount never takes the deposit of another payout
    matches: dict[UUID, tuple[Side, bool]] = {}
    for row in payouts:
        same = next(
            (c for c in credits[row["account_id"]] if row["record_ref"] and c["record_ref"] == row["record_ref"]), None
        )
        if same and same["id"] not in taken:
            taken.add(same["id"])
            matches[row["id"]] = same, False
    for row in payouts:
        if row["id"] in matches:
            continue
        last = row["happened_on"] + timedelta(SAME_AMOUNT_DAYS)
        alike = [
            c
            for c in credits[row["account_id"]]
            if c["id"] not in taken
            and to_money(c["amount"]) == to_money(row["amount"])
            and row["happened_on"] - timedelta(1) <= c["happened_on"] <= last
        ]
        if len(alike) == 1:
            taken.add(alike[0]["id"])
            matches[row["id"]] = alike[0], True
    for row in payouts:
        name = (row["account_id"], row["statement_ref"])
        if name not in in_range and not start <= row["happened_on"] <= end:
            continue
        deposit, by_amount = matches.get(row["id"], (None, False))
        days = {(c["period_start"], c["period_end"]) for c in credits[row["account_id"]] if c["period_start"]}
        if deposit:
            is_same = to_money(deposit["amount"]) == to_money(row["amount"])
            state: Arrival = "arrived" if is_same else "amount_differs"
        else:
            state = _arrival(row, sorted(days))
        found.append(
            PayoutCheck(
                account_id=row["account_id"],
                account=row["account"],
                statement_ref=row["statement_ref"],
                bank_ref=row["record_ref"],
                amount=row["amount"],
                day=row["happened_on"],
                is_sent=row["state"] == "done",
                state=state,
                received=deposit["amount"] if deposit else None,
                received_on=deposit["happened_on"] if deposit else None,
                by_amount=by_amount,
            )
        )
    return sorted(found, key=lambda one: (one.day, one.amount))


def _balances(sources: Sequence[Source], sides: Sequence[Side], start: date, end: date) -> list[BalanceCheck]:
    rows: defaultdict[UUID, list[Side]] = defaultdict(list)
    for row in sides:
        if row["kind"] in ("balance", "statement_total", "payout") and start <= row["happened_on"] <= end:
            rows[row["account_id"]].append(row)
    net = {(source.account_id, source.ref): source for source in sources if source.ref and source.counts}
    found = []
    for account_id, own in rows.items():
        balances = sorted((row for row in own if row["kind"] == "balance"), key=lambda row: row["happened_on"])
        opening = next((row["amount"] for row in balances if "opening" in row["status_text"].lower()), None)
        closing = next((row["amount"] for row in reversed(balances) if "closing" in row["status_text"].lower()), None)
        if opening is None and closing is None:
            continue
        refs = {row["statement_ref"] for row in own if row["kind"] == "statement_total"}
        calculated = None
        if opening is not None and refs and all((account_id, ref) in net for ref in refs):
            with money_context():
                earned = _sum(net[account_id, ref].net for ref in refs)
                paid = _sum(row["amount"] for row in own if row["kind"] == "payout" and row["state"] == "done")
                calculated = opening + earned - paid
        difference = _less(calculated, closing)
        found.append(
            BalanceCheck(
                account_id=account_id,
                account=own[0]["account"],
                opening=opening,
                closing=closing,
                calculated=calculated,
                difference=difference,
                outcome=_outcome(difference),
            )
        )
    return sorted(found, key=lambda one: one.account)


_DELIVERED = f"""
    with item as (
      select distinct on (o.marketplace_account_id, coalesce(o.item_ref, o.id::text))
             o.marketplace_account_id as account_id, a.display_name as account, o.order_ref, o.item_ref, o.delivered_on
      from app.order_lines o join app.marketplace_accounts a
        on a.organization_id = o.organization_id and a.id = o.marketplace_account_id
      where o.organization_id = %(organization)s and o.superseded_at is null
        and o.delivered_on between %(start)s and %(end)s and (%(place)s = 'all' or a.marketplace = %(place)s)
        and {of_currency("o")}
    ), settled as (
      select s.marketplace_account_id as account_id, l.order_ref, l.item_ref
      from app.statement_lines l join app.statements s
        on s.organization_id = l.organization_id and s.id = l.statement_id
      where l.organization_id = %(organization)s and s.superseded_at is null and l.line_type = 'sale'
        and {of_currency("l")}
      union
      -- a held row is on the statement too
      select s.marketplace_account_id, h.order_ref, null
      from app.quarantined_lines h join app.statements s
        on s.organization_id = h.organization_id and s.id = h.statement_id
      where h.organization_id = %(organization)s and s.superseded_at is null and h.order_ref is not null
        and {of_currency("h")}
    ), judged as (
      select item.*,
             exists (select from settled s where s.account_id = item.account_id and s.item_ref = item.item_ref)
             or exists (select from settled s where s.account_id = item.account_id and s.order_ref = item.order_ref
                          and (s.item_ref is null or item.item_ref is null)) as is_settled,
             item.delivered_on > coalesce((select max(s.period_end) from app.statements s
               join app.upload_batches b on b.organization_id = s.organization_id and b.id = s.upload_batch_id
               where s.organization_id = %(organization)s and s.marketplace_account_id = item.account_id
                 and b.currency = %(currency)s and s.superseded_at is null), item.delivered_on - 1) as is_later
      from item
    )
    select *, count(*) over () as delivered, count(*) filter (where is_settled) over () as settled,
           count(*) filter (where is_later and not is_settled) over () as later
    from judged order by is_settled or is_later, delivered_on, order_ref limit %(limit)s"""


def _orders(cursor: Cursor[Side], asked: dict[str, Any], has_statements: bool) -> OrdersCheck | None:
    rows = cursor.execute(_DELIVERED, asked | {"limit": MAX_MISSING}).fetchall()
    if not rows:
        return None
    delivered, settled, later = (rows[0][name] for name in ("delivered", "settled", "later"))
    missing = delivered - settled - later if has_statements else 0
    return OrdersCheck(
        delivered=delivered,
        on_statements=settled,
        not_yet=later if has_statements else 0,
        missing=missing,
        items=[
            MissingItem(**{name: row[name] for name in MissingItem.model_fields})
            for row in rows
            if has_statements and not row["is_settled"] and not row["is_later"]
        ],
        outcome="cannot_check" if not has_statements else "differs" if missing else "matches",
    )


def _stock(
    cursor: Cursor[Side], asked: dict[str, Any], sides: Sequence[Side], in_range: set[tuple[UUID, str]],
    known: set[tuple[UUID, str]], start: date, end: date,
) -> StockCheck | None:  # fmt: skip
    payments = []
    for row in sides:
        name = (row["account_id"], row["statement_ref"])
        if row["report_type"] == "noon_stock_report" and row["kind"] == "reimbursement":
            if name in in_range or (name not in known and start <= row["happened_on"] <= end):
                payments.append(row)
    if not payments:
        return None
    on_lines = {
        (row["account_id"], row["record_ref"]): row["amount"]
        for row in cursor.execute(
            f"""select s.marketplace_account_id as account_id, l.record_ref, sum(l.amount_inc_vat) as amount
               from app.statement_lines l join app.statements s
                 on s.organization_id = l.organization_id and s.id = l.statement_id
               where l.organization_id = %(organization)s and s.superseded_at is null
                 and l.record_ref = any(%(records)s) and {of_currency("l")} group by 1, 2""",
            asked | {"records": [row["record_ref"] for row in payments if row["record_ref"]]},
        )
    }
    matched = [on_lines.get((row["account_id"], row["record_ref"])) for row in payments]
    uploads = {row["upload_id"] for row in payments}
    units = [r["units"] for r in sides if r["kind"] == "stock_count" and r["upload_id"] in uploads]
    amount, there = _sum(row["amount"] for row in payments), _sum(one for one in matched if one is not None)
    is_same = all(one == row["amount"] for one, row in zip(matched, payments, strict=True))
    return StockCheck(
        payments=len(payments),
        amount=amount,
        on_statements=sum(one is not None for one in matched),
        amount_on_statements=there,
        difference=amount - there,
        units_lost=-sum(one for one in units if one < 0) if units else None,
        units_found=sum(one for one in units if one > 0) if units else None,
        outcome="matches" if is_same else "differs" if any(r["statement_ref"] for r in payments) else "cannot_check",
    )


router = APIRouter(prefix="/v1/reconciliation", tags=["reconciliation"])


@router.get("")
def get_reconciliation(
    member: CurrentMember,
    from_date: Annotated[BusinessDate, Query(alias="from")],
    to_date: Annotated[BusinessDate, Query(alias="to")],
    marketplace: MarketplaceFilter = "all",
    currency: AskedCurrency = None,
) -> Reconciliation:
    """The statements that end in the range, with everything that the other reports say about them."""
    check_range(from_date, to_date)
    organization = member.organization_id
    asked: dict[str, Any] = {"organization": organization, "place": marketplace, "start": from_date, "end": to_date}
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        asked["currency"] = shown = shown_currency(cursor, organization, currency)
        sources = load_sources(cursor, organization, marketplace, shown)
        choose(sources)
        saved = [source for source in sources if source.id and source.counts]
        fill(cursor, organization, [source for source in saved if from_date <= source.end <= to_date])
        sides = cursor.execute(
            """select r.id, r.marketplace_account_id as account_id, a.display_name as account, r.kind, r.state,
                      coalesce(r.label, r.status_text, '') as status_text, r.record_ref, r.statement_ref, r.happened_on,
                      r.amount, r.units, r.period_start, r.period_end, b.id as upload_id, b.report_type
               from app.side_records r
               join app.marketplace_accounts a on a.organization_id = r.organization_id
                 and a.id = r.marketplace_account_id
               join app.upload_files f on f.organization_id = r.organization_id and f.id = r.upload_file_id
               join app.upload_batches b on b.organization_id = f.organization_id and b.id = f.upload_batch_id
               where r.organization_id = %(organization)s and r.superseded_at is null
                 and r.kind in ('statement_total', 'balance', 'stock_count', 'payout', 'reimbursement', 'fee_invoice',
                                'bank_credit')
                 and coalesce(b.currency, %(currency)s) = %(currency)s
                 and (%(place)s = 'all' or a.marketplace = %(place)s)
               order by r.happened_on, r.id""",
            asked,
        ).fetchall()
        in_range = {(s.account_id, s.ref) for s in saved if s.ref and from_date <= s.end <= to_date}
        known = {(s.account_id, s.ref) for s in saved if s.ref}
        for row in sides:  # a statement that only the statement of account has
            name = (row["account_id"], row["statement_ref"])
            if row["kind"] == "statement_total" and name not in known and from_date <= row["happened_on"] <= to_date:
                in_range.add(name)
        orders = _orders(cursor, asked, bool(known))
        stock = _stock(cursor, asked, sides, in_range, known | in_range, from_date, to_date)
    names = {row["account_id"]: row["account"] for row in sides}
    statements = _statements(saved, sides, names, from_date, to_date)
    payouts = _payouts(sides, in_range, from_date, to_date)
    balances = _balances([source for source in saved if from_date <= source.end <= to_date], sides, from_date, to_date)
    arrived = [one for one in payouts if one.state in ("arrived", "amount_differs")]
    not_due = [one for one in payouts if one.state == "not_due"]
    outcomes: list[Outcome] = [
        *(one.payout for one in statements),
        *(one.invoices for one in statements),
        *(one.outcome for one in balances),
        *(one.outcome for one in (stock,) if one),
    ]
    problems = (
        outcomes.count("differs")
        + sum(one.state in ("amount_differs", "missing") for one in payouts)
        + (orders.missing if orders else 0)
    )
    is_open = (
        "cannot_check" in outcomes
        or any(one.state == "no_bank_statement" for one in payouts)
        or not (statements and payouts and balances and orders and orders.outcome != "cannot_check" and stock)
    )
    is_empty = not (statements or payouts or balances or orders or stock)
    return Reconciliation(
        period=Range(from_=from_date, to=to_date),
        marketplace=marketplace,
        currency=shown,
        state="empty" if is_empty else "differs" if problems else "incomplete" if is_open else "matches",
        problems=problems,
        statements=statements,
        payouts=payouts,
        arrived=len(arrived),
        arrived_amount=_sum(one.received or ZERO for one in arrived),
        not_due=len(not_due),
        not_due_amount=_sum(one.amount for one in not_due),
        bank_until=max(
            (r["period_end"] for r in sides if r["kind"] == "bank_credit" and r["period_end"]), default=None
        ),
        balances=balances,
        orders=orders,
        stock=stock,
    )
