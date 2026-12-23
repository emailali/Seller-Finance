"""Connections and tenants for the database tests."""

import psycopg
import pytest
from support import backend_url, local_owner_url, seed_tenant, set_context


@pytest.fixture(scope="session")
def owner_url() -> str:
    return local_owner_url()


@pytest.fixture(scope="session")
def owner(owner_url):
    """The migration role. Used to set up data and to look past row-level security."""
    with psycopg.connect(owner_url, autocommit=True) as connection:
        yield connection


@pytest.fixture(scope="session")
def connect(owner_url, owner):
    """Opens a new connection as app_backend, the only role the API will use."""
    url = backend_url(owner, owner_url)
    return lambda: psycopg.connect(url)


@pytest.fixture(scope="session")
def org_a(owner):
    return seed_tenant(owner, "Organization A")


@pytest.fixture(scope="session")
def org_b(owner):
    return seed_tenant(owner, "Organization B")


@pytest.fixture
def backend(connect):
    """app_backend with no tenant chosen. Always rolled back."""
    with connect() as connection:
        yield connection
        connection.rollback()


@pytest.fixture
def as_a(backend, org_a):
    """app_backend acting as the member of organization A. Always rolled back."""
    set_context(backend, org_a.user, org_a.org)
    return backend


@pytest.fixture
def owner_transaction(owner_url):
    """The migration role inside a transaction that is always rolled back."""
    with psycopg.connect(owner_url) as connection:
        yield connection
        connection.rollback()
