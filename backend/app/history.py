"""Undoing what was saved: take one report back to save it again, or clear the history of an account or workspace.

Reset keeps the rows of a saved report and marks them as replaced, so they count nowhere and the audit trail stays.
Clear really deletes, through the one function of the database that can, and only for an owner who typed the word.
"""

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter
from psycopg import Connection, Cursor
from psycopg.errors import ForeignKeyViolation, LockNotAvailable, ObjectInUse
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from app.audit import record
from app.decisions import lock_account
from app.errors import AppError
from app.requests import RequestBody
from app.sessions import CurrentMember, CurrentOwner, Member
from app.uploads import (
    FINAL_STATES,
    RawFiles,
    Upload,
    delete_raw_files,
    lock_upload,
    move_on,
    read_upload,
)

router = APIRouter(prefix="/v1", tags=["saved history"])


class SavedHistory(BaseModel):
    """What clearing would delete. Uploads that are not saved yet are not among them."""

    marketplace_account_id: UUID | None  # null for the whole workspace
    uploads: int  # every one that has ended, also cancelled and refused ones
    saved_reports: int
    decisions: int  # made by hand about held rows
    confirmed_payouts: int


class ClearHistory(RequestBody):
    marketplace_account_id: UUID | None  # must be sent, so that nobody clears the whole workspace by leaving it out
    uploads: int = Field(ge=0)  # what the person saw. Refused if it is no longer true
    confirm: Literal["CLEAR"]


class ResetUpload(RequestBody):
    was_saved: bool  # what the person saw


_COUNTS = """
    with ended as (
      select id, state from app.upload_batches
      where organization_id = %(organization)s and state = any(%(ended)s)
        and (%(account)s::uuid is null or marketplace_account_id = %(account)s)
    )
    select (select count(*) from ended) as uploads,
      (select count(*) from ended where state = 'processed') as saved_reports,
      (select count(*) from app.held_row_decisions d
         join app.quarantined_lines q on q.organization_id = d.organization_id and q.id = d.quarantined_line_id
         join app.upload_files f on f.organization_id = q.organization_id and f.id = q.upload_file_id
         join ended on ended.id = f.upload_batch_id and ended.state = 'processed'
         where d.organization_id = %(organization)s and d.voided_at is null) as decisions,
      (select count(*) from app.payout_confirmations c
         join app.statements s on s.organization_id = c.organization_id and s.id = c.statement_id
         join ended on ended.id = s.upload_batch_id
         where c.organization_id = %(organization)s and c.voided_at is null) as confirmed_payouts"""


def _history(cursor: Cursor[dict[str, Any]], organization_id: UUID, account_id: UUID | None) -> SavedHistory:
    row = cursor.execute(
        _COUNTS, {"organization": organization_id, "account": account_id, "ended": FINAL_STATES}
    ).fetchone()
    assert row
    return SavedHistory(marketplace_account_id=account_id, **row)


def _accounts(connection: Connection, member: Member, account_id: UUID | None) -> list[UUID]:
    """In one order, so that nobody waits for a lock forever."""
    rows = connection.execute(
        """select id from app.marketplace_accounts
           where organization_id = %s and (%s::uuid is null or id = %s) order by id""",
        [member.organization_id, account_id, account_id],
    ).fetchall()
    if account_id and not rows:
        raise AppError("This marketplace account was not found.", 404)
    return [row[0] for row in rows]


@router.get("/saved-history")
def get_history(member: CurrentMember, marketplace_account_id: UUID | None = None) -> SavedHistory:
    with member.transaction() as connection:
        _accounts(connection, member, marketplace_account_id)
        with connection.cursor(row_factory=dict_row) as cursor:
            return _history(cursor, member.organization_id, marketplace_account_id)


@router.post("/saved-history/clear")
def clear_history(body: ClearHistory, member: CurrentOwner, store: RawFiles) -> SavedHistory:
    """Deletes the uploads that have ended and all that was saved from them, and says how much that was. Expenses,
    product costs, accounts and uploads that wait for a confirmation stay. A retry finds nothing left to delete."""
    account = body.marketplace_account_id
    _delete_leftover_files(member, account, store)
    try:
        with member.transaction() as connection:
            for one in _accounts(connection, member, account):
                lock_account(connection, one)
            with connection.cursor(row_factory=dict_row) as cursor:
                found = _history(cursor, member.organization_id, account)
            if not found.uploads:
                return found
            if found.uploads != body.uploads:
                raise AppError("The history changed meanwhile. Nothing was deleted. Look at the numbers again.", 409)
            row = connection.execute("select app.clear_saved_history(%s)", [account]).fetchone()
            if not row or row[0] != found.uploads:
                raise AppError("The history changed meanwhile. Nothing was deleted. Look at the numbers again.", 409)
            record(
                connection,
                member.organization_id,
                member.user_id,
                "history.cleared",
                entity=("marketplace_account", account) if account else None,
                details={
                    name: str(getattr(found, name))
                    for name in ("uploads", "saved_reports", "decisions", "confirmed_payouts")
                },
            )
            return found
    except ObjectInUse:
        raise AppError(
            "A raw file could not be deleted yet, so nothing was cleared. Please try again in a moment.", 503
        ) from None
    except (ForeignKeyViolation, LockNotAvailable):
        raise AppError("Something was saved at the same moment. Nothing was deleted. Please try again.", 409) from None


def _delete_leftover_files(member: Member, account_id: UUID | None, store: RawFiles) -> None:
    """Without its row, nobody would know where a stored file is."""
    with member.transaction() as connection:
        waiting = connection.execute(
            """select distinct b.id from app.upload_batches b
               join app.upload_files f on f.organization_id = b.organization_id and f.upload_batch_id = b.id
               where b.organization_id = %s and b.state = any(%s) and f.raw_deleted_at is null
                 and (%s::uuid is null or b.marketplace_account_id = %s)""",
            [member.organization_id, FINAL_STATES, account_id, account_id],
        ).fetchall()
    for (upload_id,) in waiting:
        delete_raw_files(member, upload_id, store)


@router.post("/uploads/{upload_id}/reset")
def reset_upload(upload_id: UUID, body: ResetUpload, member: CurrentMember) -> Upload:
    """Takes a saved report back, so that its files can be uploaded and saved again. One that is not saved yet goes back
    to its files. Doing it twice changes nothing."""
    with member.transaction() as connection, connection.cursor(row_factory=dict_row) as cursor:
        account = cursor.execute(
            "select marketplace_account_id as id from app.upload_batches where organization_id = %s and id = %s",
            [member.organization_id, upload_id],
        ).fetchone()
        if account and account["id"]:  # before the upload itself, in the same order as Confirm
            lock_account(connection, account["id"])
        state = lock_upload(connection, member.organization_id, upload_id)
        if state == "reset" if body.was_saved else state in ("uploaded", "inspected"):
            return read_upload(cursor, member.organization_id, upload_id)
        if state in FINAL_STATES and state != "processed":
            raise AppError("This upload has ended and nothing of it is saved. Upload the files again.", 409)
        if (state == "processed") != body.was_saved or state in ("confirmed", "processing"):
            raise AppError("This upload changed meanwhile. Reload the page and look at it again.", 409)
        if state == "processed":
            _take_back(connection, member, upload_id)
        else:
            _forget_reading(connection, member, upload_id)
        return read_upload(cursor, member.organization_id, upload_id)


def _take_back(connection: Connection, member: Member, upload_id: UUID) -> None:
    asked = [member.organization_id, upload_id]
    connection.execute(
        """update app.statements set superseded_at = now()
           where organization_id = %s and upload_batch_id = %s and superseded_at is null""",
        asked,
    )
    for table in ("order_lines", "side_records"):
        connection.execute(
            f"""update app.{table} t set superseded_at = now() from app.upload_files f
                where t.organization_id = %s and f.upload_batch_id = %s and t.superseded_at is null
                  and f.organization_id = t.organization_id and f.id = t.upload_file_id""",
            asked,
        )
    move_on(connection, member, upload_id, "reset")


def _forget_reading(connection: Connection, member: Member, upload_id: UUID) -> None:
    connection.execute(
        """update app.upload_batches
           set state = 'inspected', marketplace_account_id = null, report_type = null, preview_fingerprint = null,
               member_currency = null, member_choices = '{}', seller_refs = '{}', currency = null,
               currency_found = null, currency_note = null, currency_note_is_unread = false
           where organization_id = %s and id = %s""",
        [member.organization_id, upload_id],
    )
    record(connection, member.organization_id, member.user_id, "upload.read_again", entity=("upload_batch", upload_id))
