"""A row can never point to a parent in another organization, whoever writes it."""

import pytest
from psycopg import errors
from support import set_context

# (table, column, parent table). test_the_list_is_complete keeps it in step with the schema.
COMPOSITE_KEYS = [
    ("audit_events", "actor_id", "organization_members"),
    ("calculation_runs", "started_by", "organization_members"),
    ("calculation_runs", "upload_batch_id", "upload_batches"),
    ("column_mappings", "confirmed_by", "organization_members"),
    ("column_mappings", "marketplace_account_id", "marketplace_accounts"),
    ("expense_revisions", "actor_id", "organization_members"),
    ("expense_revisions", "expense_id", "expenses"),
    ("expenses", "created_by", "organization_members"),
    ("expenses", "deleted_by", "organization_members"),
    ("expenses", "reversal_of", "expenses"),
    ("expenses", "updated_by", "organization_members"),
    ("held_row_decisions", "carried_from", "held_row_decisions"),
    ("held_row_decisions", "decided_by", "organization_members"),
    ("held_row_decisions", "quarantined_line_id", "quarantined_lines"),
    ("held_row_decisions", "voided_by", "organization_members"),
    ("order_lines", "marketplace_account_id", "marketplace_accounts"),
    ("order_lines", "product_listing_id", "product_listings"),
    ("order_lines", "upload_file_id", "upload_files"),
    ("payout_confirmations", "confirmed_by", "organization_members"),
    ("payout_confirmations", "marketplace_account_id", "marketplace_accounts"),
    ("payout_confirmations", "payout_id", "payouts"),
    ("payout_confirmations", "statement_id", "statements"),
    ("payout_confirmations", "voided_by", "organization_members"),
    ("payouts", "statement_id", "statements"),
    ("product_costs", "created_by", "organization_members"),
    ("product_costs", "product_id", "products"),
    ("product_costs", "voided_by", "organization_members"),
    ("product_listings", "marketplace_account_id", "marketplace_accounts"),
    ("product_listings", "product_id", "products"),
    ("quarantined_lines", "resolved_by", "organization_members"),
    ("quarantined_lines", "statement_id", "statements"),
    ("quarantined_lines", "upload_file_id", "upload_files"),
    ("sessions", "user_id", "organization_members"),
    ("side_records", "marketplace_account_id", "marketplace_accounts"),
    ("side_records", "upload_file_id", "upload_files"),
    ("statement_lines", "order_line_id", "order_lines"),
    ("statement_lines", "statement_id", "statements"),
    ("statement_lines", "upload_file_id", "upload_files"),
    ("statements", "marketplace_account_id", "marketplace_accounts"),
    ("statements", "upload_batch_id", "upload_batches"),
    ("upload_batches", "confirmed_by", "organization_members"),
    ("upload_batches", "created_by", "organization_members"),
    ("upload_batches", "marketplace_account_id", "marketplace_accounts"),
    ("upload_files", "upload_batch_id", "upload_batches"),
]

# Columns that must change together with the key, so that no check constraint hides the foreign key.
ALSO_SET = {
    ("expenses", "deleted_by"): "deleted_at = now()",
    ("expenses", "reversal_of"): "amount = -amount",
    ("held_row_decisions", "voided_by"): "voided_at = now()",
    ("payout_confirmations", "voided_by"): "voided_at = now()",
    ("product_costs", "voided_by"): "voided_at = now()",
    ("quarantined_lines", "resolved_by"): "resolution = 'member', resolved_at = now()",
    ("upload_batches", "confirmed_by"): (
        "confirmed_at = now(), confirm_idempotency_key = 'confirm-key', confirm_request_hash = repeat('a', 64)"
    ),
}


def test_the_list_is_complete(owner):
    found = owner.execute(
        """select child.relname, a.attname, parent.relname
           from pg_constraint k
           join pg_class child on child.oid = k.conrelid
           join pg_class parent on parent.oid = k.confrelid
           join pg_attribute a on a.attrelid = k.conrelid and a.attnum = k.conkey[2]
           where k.connamespace = 'app'::regnamespace and k.contype = 'f' and cardinality(k.conkey) = 2"""
    ).fetchall()
    assert set(found) == set(COMPOSITE_KEYS)


@pytest.mark.parametrize(("table", "column", "parent"), COMPOSITE_KEYS, ids=lambda value: value)
def test_parent_in_another_organization_is_refused(owner_transaction, org_a, org_b, table, column, parent):
    """Runs as the owner with triggers off, so neither policies nor triggers can do the work of the key."""
    foreign_id = org_b.user if parent == "organization_members" else org_b.rows[parent]
    also = ALSO_SET.get((table, column))
    owner_transaction.execute(f"alter table app.{table} disable trigger user")
    with pytest.raises(errors.ForeignKeyViolation):
        owner_transaction.execute(
            f"update app.{table} set {column} = %s{', ' + also if also else ''} where id = %s",
            [foreign_id, org_a.rows[table]],
        )


def test_backend_cannot_link_to_another_organization(as_a, org_b):
    with pytest.raises(errors.ForeignKeyViolation):
        as_a.execute("update app.product_listings set product_id = %s", [org_b.rows["products"]])


def test_parent_with_children_cannot_be_deleted(owner_transaction, org_a):
    set_context(owner_transaction, org_a.user, org_a.org)
    with pytest.raises(errors.ForeignKeyViolation):
        owner_transaction.execute("delete from app.products where id = %s", [org_a.rows["products"]])
