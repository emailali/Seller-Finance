"""The connection pool and the only ways to open a transaction on tenant data."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

import psycopg
from psycopg import Connection
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import SecretStr

logger = logging.getLogger(__name__)


def set_context(
    connection: Connection, user_id: UUID | None, organization_id: UUID | None, token_hash: str = ""
) -> None:
    """Says who the current transaction works for. Row-level security reads these settings.

    The last argument, true, keeps them inside this transaction. All of them are written every time, so nothing is left
    over from an earlier call.
    """
    connection.execute(
        """select set_config('app.user_id', %s, true),
                  set_config('app.organization_id', %s, true),
                  set_config('app.session_token_hash', %s, true)""",
        [str(user_id or ""), str(organization_id or ""), token_hash],
    )


READY_TIMEOUT_SECONDS = 2.0


class Database:
    def __init__(self, url: SecretStr, *, max_size: int = 10, timeout: float = 5.0) -> None:
        self._pool = ConnectionPool(
            url.get_secret_value(),
            min_size=1,
            max_size=max_size,
            timeout=timeout,
            open=False,
            check=ConnectionPool.check_connection,
            kwargs={
                # A statement outside a transaction helper never leaves a transaction open.
                "autocommit": True,
                "application_name": "seller-finance-api",
                "connect_timeout": 5,
                # The Supabase pooler does not support prepared statements in transaction mode.
                "prepare_threshold": None,
            },
        )

    def open(self) -> None:
        """Does not wait for the database, so the process starts and /ready can report the problem."""
        self._pool.open(wait=False)

    def close(self) -> None:
        self._pool.close()

    @contextmanager
    def tenant_transaction(self, user_id: UUID, organization_id: UUID) -> Iterator[Connection]:
        """A transaction that sees one organization, and only if the user is an active member of it.

        `user_id` must come from a validated session, never from the request. The transaction commits at the end of the
        block and rolls back on an exception.
        """
        with self._transaction(user_id, organization_id) as connection:
            yield connection

    @contextmanager
    def user_transaction(self, user_id: UUID) -> Iterator[Connection]:
        """A transaction before an organization is chosen. It sees the user's own memberships and organizations."""
        with self._transaction(user_id, None) as connection:
            yield connection

    @contextmanager
    def session_transaction(self, token_hash: str) -> Iterator[Connection]:
        """A transaction before the user is known. It sees only the session with this hash. For sessions.py only."""
        with self._pool.connection() as connection, connection.transaction():
            set_context(connection, None, None, token_hash)
            yield connection

    @contextmanager
    def cleanup_transaction(self) -> Iterator[Connection]:
        """For work that belongs to nobody. It works for nobody, so row-level security shows it no rows at all."""
        with self._pool.connection() as connection, connection.transaction():
            set_context(connection, None, None)
            yield connection

    @contextmanager
    def lead_transaction(self) -> Iterator[Connection]:
        """For leads.py only. It works for nobody, like the cleanup."""
        with self.cleanup_transaction() as connection:
            yield connection

    @contextmanager
    def _transaction(self, user_id: UUID, organization_id: UUID | None) -> Iterator[Connection]:
        if not isinstance(user_id, UUID) or not isinstance(organization_id, UUID | None):
            raise TypeError("user_id and organization_id must be UUIDs")
        with self._pool.connection() as connection, connection.transaction():
            set_context(connection, user_id, organization_id)
            yield connection

    def is_ready(self) -> bool:
        """True if the database answers, the app schema is reachable and the role cannot bypass row-level security."""
        try:
            with self._pool.connection(timeout=READY_TIMEOUT_SECONDS) as connection:
                connection.execute("select from app.expenses limit 0")
                row = connection.execute(
                    "select rolsuper or rolbypassrls from pg_catalog.pg_roles where rolname = current_user"
                ).fetchone()
        except (psycopg.Error, PoolTimeout) as error:
            logger.error("Not ready: %s", type(error).__name__)
            return False
        if row is None or row[0]:
            logger.error("Not ready: the database role can bypass row-level security")
            return False
        return True
