"""Alembic environment for the `utinix_audit` database: plain SQL migrations, no ORM metadata.

Kept apart from the `utinix` database so the application roles there can never reach audit rows,
and so audit retention and backups run on their own schedule.
"""

from __future__ import annotations

import os

from alembic import context
from sqlalchemy import Connection, create_engine, pool


def _run(connection: Connection) -> None:
    context.configure(connection=connection, transaction_per_migration=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    given = context.config.attributes.get("connection")  # tests pass their container's connection
    if isinstance(given, Connection):
        _run(given)
        return
    url = os.environ.get("UTINIX_AUDIT_MIGRATOR_URL")
    if not url:
        raise SystemExit("UTINIX_AUDIT_MIGRATOR_URL is not set; the migration job must provide it.")
    with create_engine(url, poolclass=pool.NullPool).connect() as connection:
        _run(connection)


if context.is_offline_mode():
    raise SystemExit("Offline (--sql) mode is not used; review the migration file itself.")
run_migrations_online()
