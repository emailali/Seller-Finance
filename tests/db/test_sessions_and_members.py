"""Sessions, member management and the three roles, as the database enforces them."""

import secrets
import uuid

import pytest
from psycopg import errors
from support import (
    TENANT_TABLES,
    add_member,
    count,
    insert,
    new_session,
    race,
    seed_tenant,
    set_context,
)

WRITTEN_BY_VIEWERS = {"audit_events"}


@pytest.fixture
def tenant(owner):
    """An organization of its own, for tests that commit changes to its members."""
    return seed_tenant(owner, "Members")


def present(connection, token_hash: str) -> None:
    connection.execute("select set_config('app.session_token_hash', %s, true)", [token_hash])


def is_live(owner, session) -> bool:
    return owner.execute("select revoked_at is null from app.sessions where id = %s", [session]).fetchone()[0]


def remove(connection, tenant, user) -> int:
    return connection.execute(
        "update app.organization_members set removed_at = now() where organization_id = %s and user_id = %s",
        [tenant.org, user],
    ).rowcount


# Sessions


def test_session_is_found_only_by_its_hash(owner, backend, org_a):
    token_hash = secrets.token_hex(32)
    session = new_session(owner, org_a.user, org_a.org, token_hash=token_hash)
    present(backend, secrets.token_hex(32))
    assert count(backend, "sessions") == 0
    present(backend, token_hash)
    assert backend.execute("select id from app.sessions").fetchall() == [(session,)]


def test_presenting_a_hash_opens_nothing_else(owner, backend, org_a):
    token_hash = secrets.token_hex(32)
    new_session(owner, org_a.user, org_a.org, token_hash=token_hash)
    present(backend, token_hash)
    assert backend.execute("update app.sessions set revoked_at = now()").rowcount == 0
    for table in ["organizations", "organization_members", *TENANT_TABLES]:
        assert count(backend, table) == 0


def test_user_cannot_see_or_end_the_session_of_another_user(owner, as_a, org_a):
    colleague = add_member(owner, org_a.org)
    session = new_session(owner, colleague, org_a.org)
    assert as_a.execute("select count(*) from app.sessions where id = %s", [session]).fetchone()[0] == 0
    assert as_a.execute("update app.sessions set revoked_at = now() where id = %s", [session]).rowcount == 0


def test_user_cannot_create_a_session_for_another_user(as_a, org_b):
    with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
        new_session(as_a, org_b.user)


def test_ended_session_cannot_come_back(as_a, org_a):
    session = new_session(as_a, org_a.user)
    as_a.execute("update app.sessions set revoked_at = now() where id = %s", [session])
    with pytest.raises(errors.CheckViolation, match="ended session"):
        as_a.execute("update app.sessions set revoked_at = null where id = %s", [session])


def test_session_cannot_enter_another_organization(as_a, org_a, org_b):
    session = new_session(as_a, org_a.user)
    with pytest.raises(errors.InsufficientPrivilege, match="not an active member"):
        as_a.execute("update app.sessions set organization_id = %s where id = %s", [org_b.org, session])


def test_removed_member_cannot_start_a_session_there(owner, backend, tenant):
    user = add_member(owner, tenant.org)
    remove(owner, tenant, user)
    set_context(backend, user)
    with pytest.raises(errors.InsufficientPrivilege, match="not an active member"):
        new_session(backend, user, tenant.org)


@pytest.mark.parametrize(
    "changes",
    [
        {"token_hash": "raw-token"},
        {"csrf_token_hash": "raw-token"},
        {"expires_at": "2020-01-01"},
        {"expires_at": "2099-01-01"},
    ],
    ids=str,
)
def test_invalid_session_is_refused(as_a, org_a, changes):
    with pytest.raises(errors.CheckViolation):
        new_session(as_a, org_a.user, **changes)


# Creating an organization


def test_new_organization_has_the_caller_as_owner(backend):
    user = uuid.uuid4()
    set_context(backend, user)
    org = backend.execute("select app.create_organization('  New  ')").fetchone()[0]
    set_context(backend, user, org)
    assert backend.execute("select id, name from app.organizations").fetchall() == [(org, "New")]
    members = backend.execute("select user_id, role, removed_at from app.organization_members").fetchall()
    assert members == [(user, "owner", None)]


def test_organization_needs_a_user_and_a_name(backend, org_a):
    with pytest.raises(errors.InsufficientPrivilege), backend.transaction():
        backend.execute("select app.create_organization('X')")
    set_context(backend, org_a.user)
    with pytest.raises(errors.CheckViolation):
        backend.execute("select app.create_organization('  ')")


def test_only_an_owner_renames_and_only_their_own(owner, backend, tenant, org_b):
    def rename(name="Renamed") -> int:
        return backend.execute("update app.organizations set name = %s", [name]).rowcount

    for role in ("accountant", "viewer"):
        set_context(backend, add_member(owner, tenant.org, role=role), tenant.org)
        assert rename() == 0
    for user, org in ((tenant.user, org_b.org), (tenant.user, None), (None, tenant.org)):
        set_context(backend, user, org)
        assert rename() == 0
    set_context(backend, tenant.user, tenant.org)
    with pytest.raises(errors.CheckViolation), backend.transaction():
        rename("  ")
    assert rename() == 1
    set_context(backend, tenant.user, tenant.org)
    assert backend.execute("select name from app.organizations").fetchall() == [("Renamed",)]


# Managing members


@pytest.mark.parametrize("role", ["accountant", "viewer"])
def test_only_an_owner_manages_members(owner, backend, org_a, role):
    user = add_member(owner, org_a.org, role=role)
    set_context(backend, user, org_a.org)
    assert remove(backend, org_a, org_a.user) == 0
    assert backend.execute("update app.organization_members set role = 'owner'").rowcount == 0
    with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
        add_member(backend, org_a.org)


def test_every_member_sees_their_colleagues(owner, backend, tenant):
    viewer = add_member(owner, tenant.org, role="viewer")
    set_context(backend, viewer, tenant.org)
    seen = backend.execute("select user_id from app.organization_members").fetchall()
    assert set(seen) == {(tenant.user,), (viewer,)}


def test_owner_manages_only_their_own_organization(backend, org_a, org_b):
    for org in (org_a.org, org_b.org):
        set_context(backend, org_a.user, org)
        assert remove(backend, org_b, org_b.user) == 0
        with pytest.raises(errors.InsufficientPrivilege, match="row-level security"), backend.transaction():
            add_member(backend, org_b.org)


def test_removal_ends_sessions_in_that_organization_only(owner, connect, tenant, org_b):
    user = add_member(owner, tenant.org, role="accountant")
    add_member(owner, org_b.org, user, role="accountant")
    here, elsewhere = new_session(owner, user, tenant.org), new_session(owner, user, org_b.org)
    with connect() as connection:
        set_context(connection, tenant.user, tenant.org)
        assert remove(connection, tenant, user) == 1
    assert not is_live(owner, here)
    assert is_live(owner, elsewhere)
    assert is_live(owner, tenant.rows["sessions"])


@pytest.mark.parametrize("change", ["removed_at = now()", "role = 'accountant'"])
def test_last_owner_stays(backend, owner, tenant, change):
    add_member(owner, tenant.org, role="accountant")
    set_context(backend, tenant.user, tenant.org)
    with pytest.raises(errors.CheckViolation, match="needs an owner"):
        backend.execute(f"update app.organization_members set {change} where user_id = %s", [tenant.user])


def test_two_owners_cannot_remove_each_other(owner, connect, tenant):
    other = add_member(owner, tenant.org)

    def second(connection):
        set_context(connection, other, tenant.org)
        return remove(connection, tenant, tenant.user)

    blocked, result = race(connect, owner, tenant, lambda connection: remove(connection, tenant, other), second)
    assert blocked
    assert isinstance(result, errors.CheckViolation)


# Roles


def copy_of(owner, table: str, row_id) -> dict:
    columns = [
        row[0]
        for row in owner.execute(
            "select column_name from information_schema.columns where table_schema = 'app' and table_name = %s", [table]
        )
    ]
    row = owner.execute(
        f"select {', '.join(f'{column}::text' for column in columns)} from app.{table} where id = %s", [row_id]
    ).fetchone()
    return dict(zip(columns, row, strict=True)) | {"id": str(uuid.uuid4())}


@pytest.mark.parametrize("table", [table for table in TENANT_TABLES if table not in WRITTEN_BY_VIEWERS])
def test_viewer_reads_but_cannot_write(owner, backend, org_a, table):
    values = copy_of(owner, table, org_a.rows[table])
    set_context(backend, add_member(owner, org_a.org, role="viewer"), org_a.org)
    assert count(backend, table) > 0
    with pytest.raises(errors.InsufficientPrivilege, match="row-level security"), backend.transaction():
        insert(backend, table, **values)
    updatable = owner.execute(
        """select attname from pg_attribute where attrelid = %s::regclass and attnum > 0
             and has_column_privilege('app_backend', attrelid, attnum, 'UPDATE') limit 1""",
        [f"app.{table}"],
    ).fetchone()
    if updatable:
        change = "version = version + 1" if table == "expenses" else f"{updatable[0]} = {updatable[0]}"
        with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
            backend.execute(f"update app.{table} set {change} where id = %s", [org_a.rows[table]])


def test_accountant_can_write(owner, backend, org_a):
    set_context(backend, add_member(owner, org_a.org, role="accountant"), org_a.org)
    assert insert(backend, "products", organization_id=org_a.org, sku="ACCOUNTANT")
    assert backend.execute("update app.products set name = 'x' where sku = 'ACCOUNTANT'").rowcount == 1


def test_viewer_activity_is_recorded(owner, backend, org_a):
    set_context(backend, add_member(owner, org_a.org, role="viewer"), org_a.org)
    assert insert(backend, "audit_events", organization_id=org_a.org, event_type="auth.signed_in")
