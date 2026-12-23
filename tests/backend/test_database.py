"""The transaction helpers against a real database. The pool has one connection, so any leak would show."""

import uuid

import psycopg
import pytest
from app.money import format_money
from psycopg_pool import PoolTimeout

SETTINGS = "select current_setting('app.user_id', true), current_setting('app.organization_id', true)"


def organizations(connection) -> set:
    return {row[0] for row in connection.execute("select organization_id from app.expenses")}


def test_tenant_transaction_sees_one_organization(database, org_a, org_b):
    for tenant in (org_a, org_b):
        with database.tenant_transaction(tenant.user, tenant.org) as connection:
            assert organizations(connection) == {tenant.org}


def test_forged_organization_sees_nothing(database, org_a, org_b):
    with database.tenant_transaction(org_a.user, org_b.org) as connection:
        assert organizations(connection) == set()


def test_user_transaction_sees_memberships_only(database, org_a):
    with database.tenant_transaction(org_a.user, org_a.org):
        pass
    with database.user_transaction(org_a.user) as connection:
        assert connection.execute("select organization_id from app.organization_members").fetchall() == [(org_a.org,)]
        assert organizations(connection) == set()


def test_context_ends_with_the_transaction(database, org_a):
    with database.tenant_transaction(org_a.user, org_a.org) as connection:
        assert connection.execute(SETTINGS).fetchone() == (str(org_a.user), str(org_a.org))
    with database._pool.connection() as connection:
        assert not any(connection.execute(SETTINGS).fetchone())
        assert organizations(connection) == set()


def rename(connection, tenant, name: str) -> None:
    connection.execute("update app.products set name = %s where id = %s", [name, tenant.rows["products"]])


def name_of(owner, tenant) -> str:
    return owner.execute("select name from app.products where id = %s", [tenant.rows["products"]]).fetchone()[0]


def test_commit_at_the_end_of_the_block(database, owner, org_a):
    name = uuid.uuid4().hex
    with database.tenant_transaction(org_a.user, org_a.org) as connection:
        rename(connection, org_a, name)
        assert name_of(owner, org_a) != name
    assert name_of(owner, org_a) == name


def test_rollback_and_clean_connection_after_an_error(database, owner, org_a, org_b):
    before = name_of(owner, org_a)
    with (
        pytest.raises(psycopg.errors.DivisionByZero),
        database.tenant_transaction(org_a.user, org_a.org) as connection,
    ):
        rename(connection, org_a, "never saved")
        connection.execute("select 1 / 0")
    assert name_of(owner, org_a) == before
    with database.tenant_transaction(org_b.user, org_b.org) as connection:
        assert organizations(connection) == {org_b.org}


def test_the_context_cannot_be_committed_away(database, org_a):
    """An early commit would leave the rest of the block without a tenant."""
    with (
        pytest.raises(psycopg.ProgrammingError),
        database.tenant_transaction(org_a.user, org_a.org) as connection,
    ):
        connection.commit()


@pytest.mark.parametrize("user_id", [None, "", "not-an-id"])
def test_only_real_ids_are_accepted(database, org_a, user_id):
    with pytest.raises(TypeError), database.tenant_transaction(user_id, org_a.org):
        pass


def test_a_full_pool_gives_up_in_time(database, org_a):
    with (
        database.tenant_transaction(org_a.user, org_a.org),
        pytest.raises(PoolTimeout),
        database.user_transaction(org_a.user),
    ):
        pass


def test_database_amount_reaches_the_api_unchanged(database, org_a):
    with database.tenant_transaction(org_a.user, org_a.org) as connection:
        amount = connection.execute("select amount_inc_vat from app.order_lines").fetchone()[0]
    assert format_money(amount) == "105.00"
