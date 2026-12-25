"""Every table: a member reads and writes their own organization and nothing else."""

import uuid

import pytest
from psycopg import errors
from support import ALL_TABLES, TENANT_TABLES, add_member, count, insert, set_context


def organizations_seen(connection, table: str) -> set:
    column = "id" if table == "organizations" else "organization_id"
    return {row[0] for row in connection.execute(f"select {column} from app.{table}")}


def columns_of(owner, table: str) -> list[str]:
    rows = owner.execute(
        "select column_name from information_schema.columns where table_schema = 'app' and table_name = %s", [table]
    )
    return [row[0] for row in rows]


def test_the_table_list_is_complete(owner):
    tables = owner.execute("select tablename from pg_tables where schemaname = 'app'").fetchall()
    assert {row[0] for row in tables} == set(ALL_TABLES)
    assert len(ALL_TABLES) == 22


@pytest.mark.parametrize("table", ALL_TABLES)
def test_no_context_returns_no_rows(backend, org_a, table):
    assert count(backend, table) == 0


@pytest.mark.parametrize("table", ALL_TABLES)
def test_member_sees_only_their_own_organization(as_a, org_a, org_b, table):
    assert organizations_seen(as_a, table) == {org_a.org}


@pytest.mark.parametrize("table", TENANT_TABLES)
def test_forged_organization_returns_no_rows(backend, owner, org_a, org_b, table):
    """D13. The user of A with the organization id of B, as if the backend forgot to check membership."""
    assert owner.execute(f"select count(*) from app.{table} where organization_id = %s", [org_b.org]).fetchone()[0], (
        "B must have rows, or this test proves nothing"
    )
    set_context(backend, org_a.user, org_b.org)
    assert count(backend, table) == 0


@pytest.mark.parametrize("table", ["organizations", "organization_members"])
def test_forged_organization_does_not_reveal_the_tenant(backend, org_a, org_b, table):
    set_context(backend, org_a.user, org_b.org)
    assert organizations_seen(backend, table) == {org_a.org}


@pytest.mark.parametrize("table", TENANT_TABLES)
def test_organization_without_a_user_returns_no_rows(backend, org_a, table):
    set_context(backend, None, org_a.org)
    assert count(backend, table) == 0


@pytest.mark.parametrize("table", TENANT_TABLES)
def test_removed_member_loses_access(owner, backend, org_a, table):
    user = add_member(owner, org_a.org)
    set_context(backend, user, org_a.org)
    assert count(backend, table) > 0
    owner.execute("update app.organization_members set removed_at = now() where user_id = %s", [user])
    assert count(backend, table) == 0


@pytest.mark.parametrize("forged", [False, True], ids=["own context", "forged context"])
@pytest.mark.parametrize("table", TENANT_TABLES)
def test_cannot_insert_into_another_organization(owner, backend, org_a, org_b, table, forged):
    """Copies a valid row of A into B, so only the policy can refuse it."""
    columns = columns_of(owner, table)
    row = owner.execute(
        f"select {', '.join(f'{column}::text' for column in columns)} from app.{table} where id = %s",
        [org_a.rows[table]],
    ).fetchone()
    values = dict(zip(columns, row, strict=True)) | {"id": str(uuid.uuid4()), "organization_id": str(org_b.org)}
    set_context(backend, org_a.user, org_b.org if forged else org_a.org)
    with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
        insert(backend, table, **values)


@pytest.mark.parametrize("forged", [False, True], ids=["own context", "forged context"])
@pytest.mark.parametrize("table", TENANT_TABLES)
def test_cannot_update_another_organization(owner, backend, org_a, org_b, table, forged):
    updatable = owner.execute(
        """select attname from pg_attribute
           where attrelid = %s::regclass and attnum > 0
             and has_column_privilege('app_backend', attrelid, attnum, 'UPDATE')""",
        [f"app.{table}"],
    ).fetchall()
    set_context(backend, org_a.user, org_b.org if forged else org_a.org)
    if not updatable:
        with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
            backend.execute(f"update app.{table} set id = id")
        return
    column = updatable[0][0]
    changed = backend.execute(f"update app.{table} set {column} = {column} where organization_id = %s", [org_b.org])
    assert changed.rowcount == 0


@pytest.mark.parametrize("table", TENANT_TABLES)
def test_cannot_move_a_row_to_another_organization(as_a, org_b, table):
    with pytest.raises(errors.InsufficientPrivilege):
        as_a.execute(f"update app.{table} set organization_id = %s", [org_b.org])


def test_member_of_two_organizations_sees_the_chosen_one(owner, backend, org_a, org_b):
    user = add_member(owner, org_a.org)
    add_member(owner, org_b.org, user)
    for org in (org_a.org, org_b.org):
        set_context(backend, user, org)
        assert organizations_seen(backend, "expenses") == {org}


def test_membership_is_readable_before_an_organization_is_chosen(backend, org_a):
    set_context(backend, org_a.user)
    assert organizations_seen(backend, "organization_members") == {org_a.org}
    assert organizations_seen(backend, "organizations") == {org_a.org}
    assert count(backend, "expenses") == 0


def test_context_does_not_leak_to_the_next_transaction(as_a):
    assert count(as_a, "expenses") > 0
    as_a.commit()
    assert count(as_a, "expenses") == 0


def test_expense_view_follows_the_same_rules(backend, org_a, org_b):
    assert count(backend, "live_expenses") == 0
    set_context(backend, org_a.user, org_b.org)
    assert count(backend, "live_expenses") == 0
    set_context(backend, org_a.user, org_a.org)
    assert organizations_seen(backend, "live_expenses") == {org_a.org}
