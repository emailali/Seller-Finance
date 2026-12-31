"""A rebuild reads a saved file again with the rules of today, and replaces what was saved from it.

This compares the two readings: for the member to see before saving, for the audit trail afterwards, and to refuse a
rebuild that would save exactly the same again. Nothing of the earlier import is changed or deleted.
"""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from psycopg import Connection
from pydantic import BaseModel

from app.money import Money, money_context
from app.validation import Book, StatementCheck

ZERO = Decimal(0)


class Side(BaseModel):
    converted_rows: int
    converted_amount: Money
    waiting_rows: int  # held, without a decision
    waiting_amount: Money
    manual_rows: int
    manual_amount: Money


class Rebuild(BaseModel):
    replaced_uploads: list[UUID]
    prior: Side
    rebuilt: Side
    prior_currencies: list[str]  # what the replaced uploads are in. Not added to the new one
    changes_nothing: bool  # true if both readings are the same. It is then not saved


@dataclass(frozen=True)
class ReadingBefore:
    side: Side
    content: "Content"
    currencies: list[str]


@dataclass(frozen=True)
class Content:
    """What a reading says, apart from where it is saved."""

    statements: frozenset[tuple[Any, ...]]  # reference, period, and stated total
    payouts: tuple[tuple[str, Decimal], ...]
    lines: dict[tuple[str, str | None], tuple[int, Decimal]]  # by type and name: how many, and their sum
    held: dict[tuple[str, str | None], tuple[int, Decimal]]  # by reason and label
    orders: tuple[Any, ...]
    sides: tuple[Any, ...]
    lines_with_sku: int
    currencies: frozenset[str]


def prior_reading(connection: Connection, organization_id: UUID, uploads: list[UUID]) -> ReadingBefore:
    asked = {"organization": organization_id, "uploads": uploads}

    def rows(query: str) -> list[Any]:
        return connection.execute(query, asked).fetchall()

    source = """join app.upload_files f on f.organization_id = t.organization_id and f.id = t.upload_file_id
                where t.organization_id = %(organization)s and f.upload_batch_id = any(%(uploads)s)"""
    of_statements = "where s.organization_id = %(organization)s and s.upload_batch_id = any(%(uploads)s)"
    lines = rows(
        f"select line_type, fee_name, count(*), sum(amount_inc_vat) from app.statement_lines t {source} group by 1, 2"
    )
    held = rows(
        f"""select reason, fee_name, count(*), coalesce(sum(amount), 0)
            from app.quarantined_lines t {source} group by 1, 2"""
    )
    (found_orders,) = rows(
        f"""select count(*), coalesce(sum(quantity), 0), coalesce(sum(amount_inc_vat), 0),
              count(*) filter (where order_status <> 'shipped'), count(other_sku), coalesce(sum(shipping_amount), 0),
              coalesce(sum(discount_amount), 0)
            from app.order_lines t {source}"""
    )
    (sides,) = rows(
        f"""select count(*), coalesce(sum(amount), 0), coalesce(sum(vat_amount), 0),
              count(*) filter (where state = 'pending'), count(*) filter (where state = 'done')
            from app.side_records t {source}"""
    )
    ((with_sku,),) = rows(f"select count(marketplace_sku) from app.statement_lines t {source}")
    ((waiting, waiting_amount),) = rows(
        f"select count(*), coalesce(sum(amount), 0) from app.quarantined_lines t {source} and t.resolution is null"
    )
    ((decided, decided_amount),) = rows(
        f"""select count(*), coalesce(sum(d.amount) filter (where d.classification <> 'left_out'), 0)
            from app.held_row_decisions d
            join app.quarantined_lines t on t.organization_id = d.organization_id and t.id = d.quarantined_line_id
            {source} and d.voided_at is null"""
    )
    ((converted, amount),) = rows(
        f"""select count(distinct (t.upload_file_id, t.sheet_number, t.row_number)), coalesce(sum(t.amount_inc_vat), 0)
            from app.statement_lines t {source}"""
    )
    payouts = rows(
        f"""select p.payout_ref, p.amount from app.payouts p
            join app.statements s on s.organization_id = p.organization_id and s.id = p.statement_id
            {of_statements}"""
    )
    paid_rows = rows(
        f"""select count(*) from app.payouts p
            join app.statements s on s.organization_id = p.organization_id and s.id = p.statement_id
            join app.upload_batches b on b.organization_id = s.organization_id and b.id = s.upload_batch_id
            {of_statements} and b.report_type in ('noon_payout_summary', 'noon_transactions')"""
    )
    statements = rows(
        f"select statement_ref, period_start, period_end, stated_total from app.statements s {of_statements}"
    )
    currencies = [
        found
        for (found,) in rows(
            """select distinct currency from app.upload_batches
               where organization_id = %(organization)s and id = any(%(uploads)s) and currency is not null order by 1"""
        )
    ]
    return ReadingBefore(
        currencies=currencies,
        side=Side(
            converted_rows=converted + found_orders[0] + sides[0] + paid_rows[0][0],
            converted_amount=amount,
            waiting_rows=waiting,
            waiting_amount=waiting_amount,
            manual_rows=decided,
            manual_amount=decided_amount,
        ),
        content=Content(
            statements=frozenset(tuple(row) for row in statements),
            payouts=tuple(sorted((ref, total) for ref, total in payouts)),
            lines={(kind, name): (count, total) for kind, name, count, total in lines},
            held={(reason, name): (count, total) for reason, name, count, total in held},
            orders=tuple(found_orders),
            sides=tuple(sides),
            lines_with_sku=with_sku,
            currencies=frozenset(currencies),
        ),
    )


def read_now(book: Book, statements: list[tuple[str, StatementCheck, Decimal | None]]) -> Content:
    """`statements` has the reference to save, the facts, and the stated total."""
    lines: dict[tuple[str, str | None], list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
    held: dict[tuple[str, str | None], list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
    payouts = [(found.statement_ref or "", stated) for _, found, stated in statements if stated is not None]
    orders, sides, with_sku = [ZERO] * 7, [ZERO] * 5, 0
    with money_context():
        for row in book.kept_rows():
            for kind, text, name, _ in row["lines"]:
                lines[kind, name][0] += 1
                lines[kind, name][1] += Decimal(text)
            if row["reason"]:
                held[row["reason"], row["name"]][0] += 1
                held[row["reason"], row["name"]][1] += Decimal(row["amount"] or 0)
            if row["payout"]:
                payouts.append((row["payout"][0], Decimal(row["payout"][2])))
            with_sku += len(row["lines"]) if row["sku"] else 0
            if order := row["order"]:
                found = (
                    *(1, order["quantity"], order["item_price"] or 0, order["status"] != "shipped"),
                    *(order["other_sku"] is not None, order["shipping"] or 0, order["discount"] or 0),
                )
                orders = [total + Decimal(value) for total, value in zip(orders, found, strict=True)]
            if side := row["side"]:
                is_state = side["state"] == "pending", side["state"] == "done"
                numbers = 1, side["amount"] or 0, side["vat"] or 0, *is_state
                sides = [total + Decimal(value) for total, value in zip(sides, numbers, strict=True)]
    return Content(
        statements=frozenset((ref, found.period_start, found.period_end, stated) for ref, found, stated in statements),
        payouts=tuple(sorted(payouts)),
        lines={what: (int(count), total) for what, (count, total) in lines.items()},
        held={what: (int(count), total) for what, (count, total) in held.items()},
        orders=tuple(orders),
        sides=tuple(sides),
        lines_with_sku=with_sku,
        currencies=frozenset(filter(None, [book.currency.code])),
    )
