"""Helpers for the database tests."""

import os
import secrets
import threading
import time
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

TENANT_TABLES = [
    "marketplace_accounts",
    "upload_batches",
    "upload_files",
    "column_mappings",
    "statements",
    "statement_lines",
    "order_lines",
    "payouts",
    "payout_confirmations",
    "quarantined_lines",
    "held_row_decisions",
    "side_records",
    "products",
    "product_listings",
    "product_costs",
    "expenses",
    "expense_revisions",
    "calculation_runs",
    "audit_events",
]
ALL_TABLES = ["organizations", "organization_members", "sessions", *TENANT_TABLES]

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

HASH = "a" * 64
OTHER_HASH = "b" * 64


@dataclass
class Tenant:
    """One organization with a member and one row in every table."""

    org: uuid.UUID = field(default_factory=uuid.uuid4)
    user: uuid.UUID = field(default_factory=uuid.uuid4)
    rows: dict[str, uuid.UUID] = field(default_factory=dict)


def local_owner_url() -> str:
    """The owner connection from TEST_DATABASE_URL. The tests commit rows that cannot be deleted and change the
    password of app_backend, so any host other than this computer stops the run."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.exit("Set TEST_DATABASE_URL to the owner connection of a local, migrated database.", 2)
    target = conninfo_to_dict(url)
    if target.get("host") not in LOCAL_HOSTS or target.get("hostaddr", "127.0.0.1") not in LOCAL_HOSTS:
        pytest.exit("TEST_DATABASE_URL must point to a local database. These tests leave data behind.", 2)
    return url


def backend_url(owner, owner_url: str) -> str:
    """Gives app_backend a new random password and returns its connection."""
    password = secrets.token_urlsafe(24)
    owner.execute(sql.SQL("alter role app_backend password {}").format(sql.Literal(password)))
    return make_conninfo(owner_url, user="app_backend", password=password)


def uae_today() -> date:
    return (datetime.now(UTC) + timedelta(hours=4)).date()


def set_context(connection, user=None, org=None) -> None:
    """Sets the tenant for the current transaction only, as the backend will."""
    connection.execute(
        "select set_config('app.user_id', %s, true), set_config('app.organization_id', %s, true)",
        [str(user or ""), str(org or "")],
    )


def count(connection, table: str) -> int:
    return connection.execute(f"select count(*) from app.{table}").fetchone()[0]


def insert(connection, table: str, **values) -> uuid.UUID:
    columns = ", ".join(values)
    marks = ", ".join(["%s"] * len(values))
    statement = f"insert into app.{table} ({columns}) values ({marks}) returning id"
    return connection.execute(statement, list(values.values())).fetchone()[0]


def new_session(connection, user, org=None, **changes) -> uuid.UUID:
    values = {
        "user_id": user,
        "organization_id": org,
        "token_hash": secrets.token_hex(32),
        "csrf_token_hash": HASH,
        "expires_at": datetime.now(UTC) + timedelta(hours=12),
    }
    return insert(connection, "sessions", **{**values, **changes})


def add_member(owner, org, user=None, role="owner") -> uuid.UUID:
    user = user or uuid.uuid4()
    insert(owner, "organization_members", organization_id=org, user_id=user, role=role)
    return user


def seed_tenant(owner, name: str) -> Tenant:
    tenant = Tenant()
    rows = tenant.rows
    org, user = tenant.org, tenant.user

    with owner.transaction():
        set_context(owner, user, org)
        rows["organizations"] = insert(owner, "organizations", id=org, name=name)
        rows["organization_members"] = insert(
            owner, "organization_members", organization_id=org, user_id=user, role="owner"
        )

        rows["sessions"] = new_session(owner, user, org)

        def add(table: str, **values) -> uuid.UUID:
            rows[table] = insert(owner, table, organization_id=org, **values)
            return rows[table]

        account = add("marketplace_accounts", marketplace="noon", display_name="Main")
        batch = add("upload_batches", marketplace_account_id=account, created_by=user)
        file = add(
            "upload_files",
            upload_batch_id=batch,
            sha256=HASH,
            size_bytes=10,
            file_type="csv",
            storage_key=uuid.uuid4().hex,
        )
        add(
            "column_mappings",
            marketplace_account_id=account,
            report_type="orders",
            version=1,
            header_fingerprint=HASH,
            mapping='{"Order": "order_ref"}',
            confirmed_by=user,
        )
        product = add("products", sku="SKU-1")
        listing = add("product_listings", marketplace_account_id=account, marketplace_sku="M-1", product_id=product)
        add(
            "product_costs",
            product_id=product,
            unit_cost="5",
            currency="AED",
            effective_from="2026-01-01",
            created_by=user,
        )
        statement = add(
            "statements",
            marketplace_account_id=account,
            upload_batch_id=batch,
            statement_ref="ST-1",
            period_start="2026-11-01",
            period_end="2026-11-30",
            currency="AED",
        )
        order_line = add(
            "order_lines",
            marketplace_account_id=account,
            upload_file_id=file,
            row_number=1,
            order_ref="123-1234567-1234567",
            marketplace_sku="M-1",
            product_listing_id=listing,
            quantity=1,
            sold_on="2026-11-02",
            amount_ex_vat="100",
            vat_amount="5",
            amount_inc_vat="105",
            currency="AED",
        )
        add(
            "statement_lines",
            statement_id=statement,
            upload_file_id=file,
            row_number=1,
            order_line_id=order_line,
            line_type="sale",
            posted_on="2026-11-02",
            amount_inc_vat="105",
            vat_treatment="unknown",
            currency="AED",
        )
        payout = add("payouts", statement_id=statement, payout_ref="P-1", amount="90", currency="AED")
        add(
            "payout_confirmations",
            payout_id=payout,
            marketplace_account_id=account,
            payout_ref="P-1",
            currency="AED",
            statement_id=statement,
            bank_amount="90",
            received_on="2026-12-01",
            confirmed_by=user,
        )
        held = add(
            "quarantined_lines",
            upload_file_id=file,
            statement_id=statement,
            row_number=2,
            reason="unknown_line_type",
            amount="7",
        )
        add(
            "side_records",
            marketplace_account_id=account,
            upload_file_id=file,
            row_number=1,
            kind="refund",
            state="pending",
            order_ref="123-1234567-1234567",
            happened_on="2026-11-05",
            amount="-105",
            currency="AED",
        )
        add(
            "held_row_decisions",
            quarantined_line_id=held,
            kind="classification",
            classification="other_fees",
            amount="7",
            decided_by=user,
        )
        expense = add(
            "expenses",
            amount="500.00",
            description="Rent",
            expense_date="2026-12-01",
            category="Rent",
            treatment="operating",
            currency="AED",
            idempotency_key="shared-key-1",
            request_hash=HASH,
            created_by=user,
            updated_by=user,
        )
        rows["expense_revisions"] = owner.execute(
            "select id from app.expense_revisions where expense_id = %s", [expense]
        ).fetchone()[0]
        add("calculation_runs", engine_version="1", rules_version="1")
        add("audit_events", event_type="test.seeded")
    return tenant


def new_expense(connection, tenant: Tenant, **changes) -> uuid.UUID:
    values = {
        "organization_id": tenant.org,
        "amount": "100.00",
        "vat_amount": None,
        "description": "Test",
        "expense_date": uae_today(),
        "category": "Rent",
        "treatment": "operating",
        "currency": "AED",
        "reversal_of": None,
        "idempotency_key": uuid.uuid4().hex,
        "request_hash": HASH,
        "created_by": tenant.user,
        "updated_by": tenant.user,
    }
    return insert(connection, "expenses", **{**values, **changes})


def change_expense(connection, expense: uuid.UUID, assignments: str) -> int:
    return connection.execute(
        f"update app.expenses set version = version + 1, {assignments} where id = %s", [expense]
    ).rowcount


@contextmanager
def _waiting_for_lock(watcher, pid: int, finished: threading.Event):
    deadline = time.monotonic() + 10
    blocked = False
    while time.monotonic() < deadline and not finished.is_set() and not blocked:
        blocked = watcher.execute("select cardinality(pg_blocking_pids(%s)) > 0", [pid]).fetchone()[0]
        time.sleep(0.01)
    yield blocked


def race(connect, watcher, tenant: Tenant, first: Callable, second: Callable):
    """Runs `second` while `first` holds its locks, then commits `first`.

    Returns whether `second` had to wait, and its result or its exception.
    """
    outcome = []
    finished = threading.Event()

    with connect() as one, connect() as two:
        set_context(one, tenant.user, tenant.org)
        set_context(two, tenant.user, tenant.org)
        first(one)

        def run_second():
            try:
                outcome.append(second(two))
                two.commit()
            except psycopg.Error as error:
                two.rollback()
                outcome.append(error)
            finally:
                finished.set()

        thread = threading.Thread(target=run_second, daemon=True)
        thread.start()
        with _waiting_for_lock(watcher, two.info.backend_pid, finished) as blocked:
            one.commit()
        thread.join(timeout=10)
        assert not thread.is_alive(), "the second transaction never finished"
    return blocked, outcome[0]
