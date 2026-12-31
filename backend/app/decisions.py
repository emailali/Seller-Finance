"""What members decide about held rows, and what becomes of those decisions when a report is read again.

A decision is saved next to the held row and never changes it. A member can accept a row as it was read, skip it, or
type its amount. A typed amount is a manual adjustment: the amount of the report stays on the row, and the checks go on
to use that one, so typing never makes a statement balance.
An import that replaces a statement carries its decisions over. Where the new reading differs, the preview says so.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, get_args
from uuid import UUID, uuid4

from fastapi import APIRouter
from psycopg import Connection
from psycopg.errors import LockNotAvailable
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from app.analytics import Classification, meaning
from app.audit import record
from app.errors import AppError
from app.lines import Reason
from app.money import Money, MoneyInput
from app.requests import RequestBody
from app.sessions import CurrentMember, Member
from app.uploads import read_upload
from app.validation import REASONS, Action, Book, Place, action_for, place_of

MAX_ROWS = 500

Kind = Literal["classification", "adjustment"]
Fate = Literal[
    "kept",  # the row is still held
    "no_longer_needed",  # the app now reads the row as the member did
    "conflict",  # the app now reads it differently. The member's decision stays unless they choose the report's
    "cannot_be_kept",  # the row is gone, or is now something that no decision fits
]


def lock_account(connection: Connection, account_id: UUID) -> None:
    """Two uploads must not both find that a statement is new, and no decision may slip in while one is replaced."""
    connection.execute("set local lock_timeout = '30s'")
    try:
        connection.execute("select pg_advisory_xact_lock(hashtextextended('import:' || %s, 0))", [str(account_id)])
    except LockNotAvailable:
        raise AppError("An upload is being saved. Nothing was changed here. Please try again.", 409) from None


# One held row


class Decision(BaseModel):
    kind: Kind
    classification: Classification
    amount: Money
    decided_at: datetime
    is_carried: bool  # it was made on an earlier import of this statement


class HeldRowState(BaseModel):
    id: UUID
    file_id: UUID
    sheet_number: int
    row_number: int
    statement_ref: str | None
    reason: Reason
    detail: str
    label: str | None
    order_ref: str | None
    posted_on: date | None
    amount: Money | None
    action: Action  # what can be done about it
    choices: list[Classification]
    decision: Decision | None  # null if the row still waits


class HeldRows(BaseModel):
    can_change: bool  # false once a newer import replaced this one
    waiting: int
    decided: int
    rows: list[HeldRowState]  # those that wait come first


class Decide(RequestBody):
    row_ids: Annotated[list[UUID], Field(min_length=1, max_length=MAX_ROWS)]
    classification: Classification
    amount: MoneyInput | None = None  # to type the amount instead. Above zero raises the payout


class Reopen(RequestBody):
    row_ids: Annotated[list[UUID], Field(min_length=1, max_length=MAX_ROWS)]


router = APIRouter(prefix="/v1/uploads", tags=["held rows"])


@router.get("/{upload_id}/held-rows")
def list_held_rows(upload_id: UUID, member: CurrentMember) -> HeldRows:
    """As they are now. The result of an upload shows them as they were when it was saved."""
    with member.transaction() as connection:
        return _held_rows(connection, member, upload_id)


@router.post("/{upload_id}/held-rows/decide")
def decide(upload_id: UUID, body: Decide, member: CurrentMember) -> HeldRows:
    """Says what held rows are. All of them or none. Sending the same again changes nothing."""
    with member.transaction() as connection:
        rows = _to_change(connection, member, upload_id, body.row_ids)
        if body.amount is not None and len(rows) != 1:
            raise AppError("An amount belongs to one row. Enter manual adjustments one at a time.", 409)
        for row in rows:
            _decide_one(connection, member, row, body)
        return _held_rows(connection, member, upload_id)


@router.post("/{upload_id}/held-rows/reopen")
def reopen(upload_id: UUID, body: Reopen, member: CurrentMember) -> HeldRows:
    """Takes decisions back. The rows wait again, and count nowhere."""
    with member.transaction() as connection:
        for row in _to_change(connection, member, upload_id, body.row_ids):
            if row["decision_id"] is None:
                continue
            connection.execute(
                """update app.held_row_decisions set voided_at = now(), voided_by = %s
                   where organization_id = %s and id = %s""",
                [member.user_id, member.organization_id, row["decision_id"]],
            )
            _log(connection, member, "held_row.reopened", row["id"], {})
        return _held_rows(connection, member, upload_id)


_ROWS = """
    select held.id, held.upload_file_id, held.sheet_number, held.row_number, statement.statement_ref, held.reason,
           held.fee_name, held.order_ref, held.posted_on, held.amount, statement.superseded_at,
           batch.report_type, batch.marketplace_account_id,
           decision.id as decision_id, decision.kind, decision.classification, decision.amount as decided_amount,
           decision.decided_at, decision.carried_from
    from app.quarantined_lines held
    join app.upload_files file on file.organization_id = held.organization_id and file.id = held.upload_file_id
    join app.upload_batches batch on batch.organization_id = file.organization_id and batch.id = file.upload_batch_id
    left join app.statements statement
      on statement.organization_id = held.organization_id and statement.id = held.statement_id
    left join app.held_row_decisions decision on decision.organization_id = held.organization_id
      and decision.quarantined_line_id = held.id and decision.voided_at is null
    where held.organization_id = %s and batch.id = %s
"""


def _held_rows(connection: Connection, member: Member, upload_id: UUID) -> HeldRows:
    with connection.cursor(row_factory=dict_row) as cursor:
        upload = read_upload(cursor, member.organization_id, upload_id)
        rows = cursor.execute(
            _ROWS + "order by decision.id is not null, file.created_at, file.id, held.sheet_number, held.row_number "
            "limit %s",
            [member.organization_id, upload_id, MAX_ROWS],
        ).fetchall()
        counts = cursor.execute(
            """select count(*) filter (where held.resolution is null) as waiting,
                      count(*) filter (where held.resolution is not null) as decided,
                      exists (select from app.statements s where s.organization_id = %(organization)s
                                and s.upload_batch_id = %(upload)s and s.superseded_at is not null) as is_replaced
               from app.quarantined_lines held
               join app.upload_files file on file.organization_id = held.organization_id
                 and file.id = held.upload_file_id
               where held.organization_id = %(organization)s and file.upload_batch_id = %(upload)s""",
            {"organization": member.organization_id, "upload": upload_id},
        ).fetchone()
    assert counts
    return HeldRows(
        can_change=upload.state == "processed" and not counts["is_replaced"],
        waiting=counts["waiting"],
        decided=counts["decided"],
        rows=[_state(row) for row in rows],
    )


def _state(row: dict[str, Any]) -> HeldRowState:
    action = _action(row)
    return HeldRowState(
        id=row["id"],
        file_id=row["upload_file_id"],
        sheet_number=row["sheet_number"],
        row_number=row["row_number"],
        statement_ref=row["statement_ref"],
        reason=row["reason"],
        detail=REASONS[row["reason"]],
        label=row["fee_name"],
        order_ref=row["order_ref"],
        posted_on=row["posted_on"],
        amount=row["amount"],
        action=action,
        choices=_choices(action),
        decision=Decision(
            kind=row["kind"],
            classification=row["classification"],
            amount=row["decided_amount"],
            decided_at=row["decided_at"],
            is_carried=row["carried_from"] is not None,
        )
        if row["decision_id"]
        else None,
    )


def _action(row: dict[str, Any]) -> Action:
    return action_for(row["report_type"], row["reason"], row["amount"], has_statement=row["statement_ref"] is not None)


def _choices(action: Action) -> list[Classification]:
    return ["left_out"] if action in ("upload_again", "skip_only") else list(get_args(Classification))


def _to_change(connection: Connection, member: Member, upload_id: UUID, ids: Collection[UUID]) -> list[dict[str, Any]]:
    with connection.cursor(row_factory=dict_row) as cursor:
        upload = read_upload(cursor, member.organization_id, upload_id)
        if upload.state != "processed":
            raise AppError("This upload was not saved.", 409)
        account = cursor.execute(
            "select marketplace_account_id from app.upload_batches where organization_id = %s and id = %s",
            [member.organization_id, upload_id],
        ).fetchone()
        assert account
        lock_account(connection, account["marketplace_account_id"])
        rows = cursor.execute(
            _ROWS + "and held.id = any(%s)", [member.organization_id, upload_id, list(ids)]
        ).fetchall()
    if len(rows) != len(set(ids)):
        raise AppError("One of these rows was not found in this upload.", 404)
    if any(row["superseded_at"] for row in rows):
        raise AppError("A newer import replaced this statement. Open the newer one to change its rows.", 409)
    return rows


def _decide_one(connection: Connection, member: Member, row: dict[str, Any], body: Decide) -> None:
    action = _action(row)
    is_skipped = body.classification == "left_out"
    if body.classification not in _choices(action):
        raise AppError("This row can only be skipped. A better file can be uploaded in its place.", 409)
    if is_skipped and body.amount is not None:
        raise AppError("A skipped row counts nowhere, so it needs no amount.", 422)
    if action == "adjust" and body.amount is None and not is_skipped:
        raise AppError(
            "No amount in the currency of this upload could be read from this row, so it cannot be accepted as it is. "
            "Enter the amount, or skip the row.",
            409,
        )
    if body.amount is not None and not body.amount:
        raise AppError("The amount must not be zero. Skip the row instead.", 422)
    is_typed = body.amount is not None and (action == "adjust" or body.amount != row["amount"])
    kind: Kind = "adjustment" if is_typed else "classification"
    amount = body.amount if is_typed else row["amount"] or Decimal(0)
    if row["decision_id"]:
        if (row["kind"], row["classification"], row["decided_amount"]) == (kind, body.classification, amount):
            return
        raise AppError("There is already a decision about this row. Take it back first.", 409)
    connection.execute(
        """insert into app.held_row_decisions
             (organization_id, quarantined_line_id, kind, classification, amount, decided_by)
           values (%s, %s, %s, %s, %s, %s)""",
        [member.organization_id, row["id"], kind, body.classification, amount, member.user_id],
    )
    event = (
        "held_row.skipped" if is_skipped else "held_row.classified" if kind == "classification" else "held_row.adjusted"
    )
    _log(connection, member, event, row["id"], {"classification": body.classification})


def decide_saved(connection: Connection, member: Member, upload_id: UUID, said: dict[Place, Decide]) -> None:
    """What the member already said in the preview, about rows that this transaction saved."""
    with connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(_ROWS, [member.organization_id, upload_id]).fetchall()
    found = {(str(row["upload_file_id"]), row["sheet_number"], row["row_number"]): row for row in rows}
    if set(said) - set(found):
        raise AppError("One of the rows is not held in this preview. Open the preview again.", 409)
    for place, body in said.items():
        _decide_one(connection, member, found[place], body)


def _log(connection: Connection, member: Member, event: str, row_id: UUID, details: dict[str, str]) -> None:
    record(
        connection, member.organization_id, member.user_id, event, entity=("quarantined_line", row_id), details=details
    )


# When the statement is imported again


class ReadAs(BaseModel):
    classification: Classification | None  # null if the row is still held, but its amount can be read now
    amount: Money


class DecisionReview(BaseModel):
    """An earlier decision, next to what the app now reads."""

    decision_id: UUID
    fate: Fate
    follows_report: bool  # true if the member gave the decision up for the new reading, or it says the same
    statement_ref: str
    row_number: int
    label: str | None
    order_ref: str | None
    kind: Kind
    classification: Classification
    amount: Money
    report: list[ReadAs]  # empty if the reading has nothing for this row


@dataclass
class Earlier:
    """A live decision on a statement that is about to be replaced."""

    saved: dict[str, Any]
    row: dict[str, Any] | None = None  # the same row in the new reading
    fate: Fate = "cannot_be_kept"
    report: list[ReadAs] | None = None
    follows_report: bool = False

    @property
    def id(self) -> UUID:
        found: UUID = self.saved["id"]
        return found

    @property
    def is_carried(self) -> bool:
        return self.fate == "kept" or (self.fate == "conflict" and not self.follows_report)

    def review(self) -> DecisionReview:
        return DecisionReview(
            decision_id=self.id,
            fate=self.fate,
            follows_report=self.follows_report,
            report=self.report or [],
            **{
                name: self.saved[name]
                for name in ("statement_ref", "row_number", "label", "order_ref", "kind", "classification", "amount")
            },
        )


def earlier_decisions(connection: Connection, organization_id: UUID, statement_ids: list[UUID]) -> list[Earlier]:
    with connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(
            """select decision.id, decision.kind, decision.classification, decision.amount, decision.decided_by,
                      decision.decided_at, held.sheet_number, held.row_number, held.fee_name as label, held.order_ref,
                      held.marketplace_sku, held.posted_on, held.amount as read_amount, file.sha256,
                      batch.currency,
                      statement.statement_ref, account.marketplace
               from app.held_row_decisions decision
               join app.quarantined_lines held
                 on held.organization_id = decision.organization_id and held.id = decision.quarantined_line_id
               join app.upload_files file
                 on file.organization_id = held.organization_id and file.id = held.upload_file_id
               join app.upload_batches batch
                 on batch.organization_id = file.organization_id and batch.id = file.upload_batch_id
               join app.statements statement
                 on statement.organization_id = held.organization_id and statement.id = held.statement_id
               join app.marketplace_accounts account on account.organization_id = statement.organization_id
                 and account.id = statement.marketplace_account_id
               where decision.organization_id = %s and decision.voided_at is null and statement.id = any(%s)
               order by statement.statement_ref, held.sheet_number, held.row_number, decision.id""",
            [organization_id, statement_ids],
        ).fetchall()
    return [Earlier(row) for row in rows]


def compare(book: Book, earlier: list[Earlier], refs: dict[str | None, str], sha256_of: dict[str, str]) -> None:
    """Finds each decided row in the new reading, and settles what becomes of the decision.

    In the same file it is the same row. In another file it is the only row with the same facts, if there is one.
    """
    if not earlier:
        return
    same_file = set(sha256_of.values())
    by_place = {_place(item): item for item in earlier if item.saved["sha256"] in same_file}
    by_facts: dict[tuple[Any, ...], list[Earlier]] = {}
    for item in earlier:
        if item.saved["sha256"] not in same_file:
            by_facts.setdefault(_facts(item), []).append(item)
    found: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for row in book.kept_rows():
        ref = refs.get(row["statement"])
        if ref is None:
            continue  # a row that belongs to no statement cannot carry a decision
        file_id, sheet, number = place_of(row)
        if same := by_place.get((sha256_of[file_id], sheet, number)):
            same.row = row
        facts = (ref, row["order_ref"], row["sku"], row["posted_on"], _amount(row))
        if facts in by_facts and len(found.setdefault(facts, [])) < 2:
            found[facts].append(row)
    for facts, items in by_facts.items():
        rows = found.get(facts, [])
        if len(items) == len(rows) == 1:
            items[0].row = rows[0]
    for item in earlier:
        # An amount that was typed in dirhams is not the same number of dollars, so that decision ends
        if item.saved["kind"] == "classification" or item.saved["currency"] == book.currency.code:
            _settle(item)


def _place(item: Earlier) -> Place:
    return item.saved["sha256"], item.saved["sheet_number"], item.saved["row_number"]


def _facts(item: Earlier) -> tuple[Any, ...]:
    saved = item.saved
    day = saved["posted_on"] and str(saved["posted_on"])
    return saved["statement_ref"], saved["order_ref"], saved["marketplace_sku"], day, saved["read_amount"]


def _amount(row: dict[str, Any]) -> Decimal | None:
    return None if row["amount"] is None else Decimal(row["amount"])


def _settle(item: Earlier) -> None:
    row, saved = item.row, item.saved
    if row is None or row["payout"] or row["order"]:
        return
    amount = _amount(row)
    is_typed = saved["kind"] == "adjustment"
    # The database asks the same: a classification keeps the amount that was read, and no currency is assumed.
    is_skipped = saved["classification"] == "left_out"
    same = (amount or Decimal(0)) == saved["amount"] if is_skipped else amount == saved["amount"]
    fits = (is_typed or same) and row["reason"] != "other_marketplace"
    if row["reason"]:
        if is_typed and amount is not None and amount != saved["read_amount"]:
            item.report = [ReadAs(classification=None, amount=amount)]
            item.fate = "conflict" if fits else "cannot_be_kept"
        elif row["reason"] == "other_marketplace":
            item.fate = "kept" if saved["classification"] == "left_out" else "cannot_be_kept"
        elif row["reason"] == "unsupported_currency" and not (is_typed or is_skipped):
            item.fate = "cannot_be_kept"
        else:
            item.fate = "kept" if fits else "cannot_be_kept"
        return
    item.report = [
        ReadAs(classification=meaning(saved["marketplace"], kind, name, Decimal(text)), amount=Decimal(text))
        for kind, text, name, _ in row["lines"]
    ]
    if [(line.classification, line.amount) for line in item.report] == [(saved["classification"], saved["amount"])]:
        item.fate, item.follows_report = "no_longer_needed", True
    else:
        item.fate = "conflict" if fits and amount is not None else "cannot_be_kept"


def apply(book: Book, earlier: Iterable[Earlier], use_report: Collection[UUID]) -> None:
    """A member's decision goes first, unless they chose the new reading for that row."""
    items = list(earlier)
    if set(use_report) - {item.id for item in items if item.fate == "conflict"}:
        raise AppError("One of the choices is not about this preview. Open the preview again.", 409)
    for item in items:
        if item.fate != "conflict":
            continue
        item.follows_report = item.id in use_report
        if not item.follows_report and item.row and not item.row["reason"]:
            book.keep_apart(item.row, item.saved["label"])


def carry_over(connection: Connection, member: Member, upload_id: UUID, earlier: Iterable[Earlier]) -> None:
    """Copies the decisions to the new rows. The old ones stay with the old rows, as they were."""
    for item in earlier:
        details = {"upload": str(upload_id), "fate": item.fate}
        if not item.is_carried:
            _log_decision(connection, member, "held_row.decision_ended", item.id, details)
            continue
        assert item.row
        file_id, sheet, number = place_of(item.row)
        new_id = uuid4()
        connection.execute(
            """insert into app.held_row_decisions
                 (id, organization_id, quarantined_line_id, kind, classification, amount, decided_by, decided_at,
                  carried_from)
               select %s, held.organization_id, held.id, %s, %s, %s, %s, %s, %s from app.quarantined_lines held
               where held.organization_id = %s and held.upload_file_id = %s and held.sheet_number = %s
                 and held.row_number = %s""",
            [
                new_id,
                *(item.saved[name] for name in ("kind", "classification", "amount", "decided_by", "decided_at", "id")),
                member.organization_id,
                UUID(file_id),
                sheet,
                number,
            ],
        )
        _log_decision(connection, member, "held_row.decision_carried", new_id, details)


def _log_decision(
    connection: Connection, member: Member, event: str, decision_id: UUID, details: dict[str, str]
) -> None:
    entity = ("held_row_decision", decision_id)
    record(connection, member.organization_id, member.user_id, event, entity=entity, details=details)
