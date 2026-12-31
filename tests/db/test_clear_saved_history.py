"""The one function that lets the backend delete reports: who gets through, and what it leaves alone."""

import uuid

import pytest
from psycopg import errors
from support import add_member, insert, seed_tenant, set_context

CLEARED = [
    "upload_batches", "upload_files", "statements", "statement_lines", "order_lines", "payouts", "payout_confirmations",
    "quarantined_lines", "held_row_decisions", "side_records", "calculation_runs",
]  # fmt: skip
KEPT = [
    "marketplace_accounts", "column_mappings", "products", "product_listings", "product_costs", "expenses",
    "expense_revisions", "audit_events", "organization_members",
]  # fmt: skip


@pytest.fixture
def shops(owner):
    found = [seed_tenant(owner, name) for name in ("Clear me", "Leave me")]
    for shop in found:
        batch = shop.rows["upload_batches"]
        owner.execute("update app.upload_files set raw_deleted_at = now() where upload_batch_id = %s", [batch])
        owner.execute("update app.upload_batches set state = 'cancelled' where id = %s", [batch])
        owner.execute(
            """insert into app.calculation_runs (organization_id, upload_batch_id, engine_version, rules_version)
               values (%s, %s, 'import-1', '1')""",
            [shop.org, batch],
        )
        owner.execute(
            "delete from app.calculation_runs where organization_id = %s and upload_batch_id is null", [shop.org]
        )
    return found


def counts(owner, shop, tables) -> dict[str, int]:
    return {
        table: owner.execute(f"select count(*) from app.{table} where organization_id = %s", [shop.org]).fetchone()[0]
        for table in tables
    }


def clear(backend, user, org, account=None) -> int:
    with backend.transaction():
        set_context(backend, user, org)
        return backend.execute("select app.clear_saved_history(%s)", [account]).fetchone()[0]


def test_it_deletes_the_reports_of_one_workspace_and_nothing_else(owner, backend, shops):
    mine, other = shops
    everything = counts(owner, other, CLEARED + KEPT)
    kept = counts(owner, mine, KEPT)
    assert all(counts(owner, mine, CLEARED).values()), "each table has a row to lose"
    assert clear(backend, mine.user, mine.org) == 1
    assert counts(owner, mine, CLEARED) == dict.fromkeys(CLEARED, 0)
    assert counts(owner, mine, KEPT) == kept
    assert counts(owner, other, CLEARED + KEPT) == everything
    assert clear(backend, mine.user, mine.org) == 0


def test_only_an_owner_of_this_workspace_gets_through(owner, backend, shops):
    mine, other = shops
    before = [counts(owner, shop, CLEARED) for shop in shops]
    viewer, accountant = (add_member(owner, mine.org, role=role) for role in ("viewer", "accountant"))
    removed = add_member(owner, mine.org)
    owner.execute("update app.organization_members set removed_at = now() where user_id = %s", [removed])
    for user, org, account in [
        (viewer, mine.org, None),
        (accountant, mine.org, None),
        (removed, mine.org, None),
        (other.user, mine.org, None),
        (other.user, other.org, mine.rows["marketplace_accounts"]),
        (mine.user, mine.org, uuid.uuid4()),
    ]:
        with pytest.raises(errors.InsufficientPrivilege):
            clear(backend, user, org, account)
    with pytest.raises(errors.InsufficientPrivilege):
        backend.execute("select app.clear_saved_history(null)")
    assert [counts(owner, shop, CLEARED) for shop in shops] == before


def test_it_waits_for_raw_files_and_leaves_open_uploads(owner, backend, shops):
    mine, _ = shops
    account = mine.rows["marketplace_accounts"]
    insert(owner, "upload_batches", organization_id=mine.org, created_by=mine.user, marketplace_account_id=account)
    batch = insert(owner, "upload_batches", organization_id=mine.org, created_by=mine.user)
    insert(
        owner, "upload_files", organization_id=mine.org, upload_batch_id=batch, sha256="c" * 64, size_bytes=1,
        file_type="csv", storage_key=uuid.uuid4().hex,
    )  # fmt: skip
    owner.execute("update app.upload_batches set state = 'cancelled' where id = %s", [batch])
    with pytest.raises(errors.ObjectInUse):
        clear(backend, mine.user, mine.org)
    assert clear(backend, mine.user, mine.org, account) == 1, "the stored file is of no account"
    assert counts(owner, mine, ["upload_batches"]) == {"upload_batches": 2}


def test_a_batch_that_is_read_again_starts_empty(owner, shops):
    mine, _ = shops
    batch = insert(
        owner, "upload_batches", organization_id=mine.org, created_by=mine.user,
        marketplace_account_id=mine.rows["marketplace_accounts"],
    )  # fmt: skip
    for state in ("inspected", "identified"):
        owner.execute("update app.upload_batches set state = %s where id = %s", [state, batch])
    with pytest.raises(errors.CheckViolation, match="starts empty"):
        owner.execute("update app.upload_batches set state = 'inspected' where id = %s", [batch])
    owner.execute(
        "update app.upload_batches set state = 'inspected', marketplace_account_id = null where id = %s", [batch]
    )
