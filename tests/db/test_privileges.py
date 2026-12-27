"""What each database role may do, whatever the policies say."""

import pytest
from psycopg import errors
from support import ALL_TABLES

APPEND_ONLY = ["expense_revisions", "audit_events"]


def test_backend_role_has_no_special_power(owner):
    role = owner.execute(
        """select rolcanlogin, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolreplication
           from pg_roles where rolname = 'app_backend'"""
    ).fetchone()
    assert role == (True, False, False, False, False, False)


def test_backend_role_owns_nothing(owner):
    owned = owner.execute("select count(*) from pg_class where relowner = 'app_backend'::regrole").fetchone()[0]
    assert owned == 0


def test_backend_can_read_no_other_schema(owner):
    readable = owner.execute(
        """select n.nspname || '.' || c.relname
           from pg_class c join pg_namespace n on n.oid = c.relnamespace
           where c.relkind in ('r', 'p', 'v', 'm')
             and n.nspname not in ('app', 'pg_catalog', 'information_schema') and n.nspname !~ '^pg_'
             and has_schema_privilege('app_backend', n.oid, 'USAGE')
             and has_table_privilege('app_backend', c.oid, 'SELECT')"""
    ).fetchall()
    assert readable == []


@pytest.mark.parametrize("command", ["delete from", "truncate"])
@pytest.mark.parametrize("table", ALL_TABLES)
def test_backend_cannot_hard_delete(as_a, table, command):
    with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
        as_a.execute(f"{command} app.{table}")


@pytest.mark.parametrize(
    "statement",
    [
        "set role postgres",
        "create table app.intruder (id int)",
        "create table public.intruder (id int)",
        "alter table app.expenses disable row level security",
        "drop policy tenant_isolation on app.expenses",
        "alter table app.expenses disable trigger user",
        "insert into app.organizations (name) values ('Mine')",
        "update app.organizations set id = gen_random_uuid()",
        "update app.organization_members set user_id = gen_random_uuid()",
        "update app.sessions set user_id = gen_random_uuid()",
        "update app.sessions set expires_at = now() + interval '7 days'",
        "update app.sessions set token_hash = repeat('b', 64)",
        "update app.expense_revisions set action = 'created'",
        "update app.audit_events set event_type = 'changed'",
        "update app.expenses set created_by = gen_random_uuid()",
        "select * from app_migrations.applied",
        "select * from outreach.leads",
        "insert into outreach.leads (name, email, region, source) values ('a', 'a@example.com', 'Dubai', 'x')",
        "update outreach.leads set notes = 'changed'",
        "delete from outreach.leads",
    ],
)
def test_backend_is_refused(as_a, statement):
    with pytest.raises(errors.InsufficientPrivilege):
        as_a.execute(statement)


def test_backend_cannot_add_itself_to_an_organization(as_a, org_a, org_b):
    with pytest.raises(errors.InsufficientPrivilege):
        as_a.execute(
            "insert into app.organization_members (organization_id, user_id, role) values (%s, %s, 'owner')",
            [org_b.org, org_a.user],
        )


@pytest.mark.parametrize("table", ALL_TABLES)
@pytest.mark.parametrize("role", ["anon", "authenticated", "service_role"])
def test_supabase_api_roles_are_locked_out(owner_transaction, role, table):
    """On plain PostgreSQL, run supabase_roles.sql before the migrations. A missing role fails here on purpose."""
    owner_transaction.execute(f"set local role {role}")
    with pytest.raises(errors.InsufficientPrivilege, match="permission denied for schema app"):
        owner_transaction.execute(f"select from app.{table}")


@pytest.mark.parametrize("command", ["update app.{} set created_at = now()", "delete from app.{}", "truncate app.{}"])
@pytest.mark.parametrize("table", APPEND_ONLY)
def test_history_is_immutable_even_for_the_owner(owner_transaction, org_a, table, command):
    with pytest.raises(errors.RestrictViolation, match="append-only"):
        owner_transaction.execute(command.format(table))
