"""The five functions of the raw-file cleanup: what they reach, and above all what they do not."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from psycopg import errors
from support import HASH, insert

FUNCTIONS = {
    "expire_overdue_uploads": "()",
    "raw_files_to_delete": "(null)",
    "raw_file_is_deleted": "(gen_random_uuid())",
    "unexpected_raw_files": "(array['x'])",
    "raw_files_are_late": "()",
}


def add_upload(owner, tenant, state="uploaded", hours=25, limit=24) -> tuple[uuid.UUID, uuid.UUID, str]:
    created = datetime.now(UTC) - timedelta(hours=hours)
    batch = insert(owner, "upload_batches", organization_id=tenant.org, created_by=tenant.user, created_at=created)
    key = uuid.uuid4().hex
    file = insert(
        owner,
        "upload_files",
        organization_id=tenant.org,
        upload_batch_id=batch,
        sha256=HASH,
        size_bytes=1,
        file_type="csv",
        storage_key=key,
        created_at=created,
        raw_expires_at=created + timedelta(hours=limit),
    )
    if state != "uploaded":
        owner.execute("update app.upload_batches set state = %s where id = %s", [state, batch])
    return batch, file, key


def state_of(owner, batch) -> str:
    return owner.execute("select state from app.upload_batches where id = %s", [batch]).fetchone()[0]


def listed(connection) -> dict[uuid.UUID, str]:
    found, after = {}, None
    while rows := connection.execute("select * from app.raw_files_to_delete(%s)", [after]).fetchall():
        found |= dict(rows)
        after = rows[-1][0]
    return found


def test_it_reaches_every_organization_and_only_overdue_files(owner, backend, org_a, org_b):
    old = [add_upload(owner, tenant) for tenant in (org_a, org_b)]
    new = add_upload(owner, org_a, hours=23)
    ended = add_upload(owner, org_b, state="cancelled", hours=1)
    before = listed(backend)
    assert ended[1] in before
    assert not {file for _, file, _ in [*old, new]} & set(before), "an open upload has to end first"

    assert backend.execute("select app.expire_overdue_uploads()").fetchone()[0] >= 2
    after = listed(backend)
    assert [after.get(file) for _, file, _ in old] == [key for _, _, key in old]
    assert new[1] not in after


def test_a_file_of_an_open_upload_cannot_be_marked(owner, backend, org_a):
    marked = "select raw_deleted_at is not null from app.upload_files where id = %s"
    for state, expected in (("uploaded", False), ("cancelled", True)):
        _, file, _ = add_upload(owner, org_a, state=state, hours=1)
        backend.execute("select app.raw_file_is_deleted(%s)", [file])
        backend.commit()
        assert owner.execute(marked, [file]).fetchone()[0] is expected


def test_unexpected_files(owner, backend, org_a):
    _, _, waiting = add_upload(owner, org_a, hours=1)
    _, file, deleted = add_upload(owner, org_a, state="cancelled", hours=1)
    owner.execute("update app.upload_files set raw_deleted_at = now() where id = %s", [file])
    rows = backend.execute("select app.unexpected_raw_files(%s)", [[waiting, deleted, "unknown"]]).fetchall()
    assert sorted(rows) == sorted([(deleted,), ("unknown",)])


def test_an_upload_that_hangs_in_a_confirmation_fails(owner, backend, org_a):
    batch, file, _ = add_upload(owner, org_a)
    account = org_a.rows["marketplace_accounts"]
    for state in ("inspected", "identified", "mapped", "validated", "previewed"):
        owner.execute(
            """update app.upload_batches set state = %s, marketplace_account_id = %s, preview_fingerprint = %s
               where id = %s""",
            [state, account, HASH if state == "previewed" else None, batch],
        )
    owner.execute(
        """update app.upload_batches set state = 'confirmed', confirmed_at = now(), confirmed_by = %s,
             confirm_idempotency_key = %s, confirm_request_hash = %s where id = %s""",
        [org_a.user, str(batch), HASH, batch],
    )
    backend.execute("select app.expire_overdue_uploads()")
    backend.commit()
    assert state_of(owner, batch) == "failed"
    assert file in listed(backend)


def test_it_opens_no_other_door(backend):
    """The same transaction, without a user, still sees no row of any upload."""
    backend.execute("select app.expire_overdue_uploads()")
    for table in ("upload_batches", "upload_files", "statements", "audit_events", "organizations"):
        assert backend.execute(f"select count(*) from app.{table}").fetchone()[0] == 0


@pytest.mark.parametrize("name", FUNCTIONS)
@pytest.mark.parametrize("role", ["anon", "authenticated", "service_role"])
def test_nobody_else_can_call_them(owner, role, name):
    if owner.execute("select from pg_roles where rolname = %s", [role]).fetchone() is None:
        pytest.skip("Only Supabase has this role")
    with pytest.raises(errors.InsufficientPrivilege), owner.transaction():
        owner.execute(f"set local role {role}")
        owner.execute(f"select app.{name}{FUNCTIONS[name]}")


def test_two_cleanups_at_once_do_not_wait_for_each_other(owner, connect, org_a):
    batch, _, _ = add_upload(owner, org_a)
    with connect() as one, connect() as other:
        one.execute("select app.expire_overdue_uploads()")
        other.execute("set local lock_timeout = '1s'")
        other.execute("select app.expire_overdue_uploads()")
        other.commit()
        assert state_of(owner, batch) == "uploaded", "not committed yet"
        one.commit()
        assert state_of(owner, batch) == "expired"
