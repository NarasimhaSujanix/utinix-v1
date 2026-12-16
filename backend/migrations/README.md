# migrations

Alembic migrations for the `utinix` application database (ADR 0013). Owned by Vault.
One head, expand/contract only. See backend/AGENTS.md "Migrations".

SQL in `op.execute`, no autogenerate. Every column's comment starts with its privacy class
(`PUB ORG PER CPI RST AUD`). Only the migration job sets `UTINIX_MIGRATOR_URL`; tests migrate a
Testcontainers Postgres instead (`tests/integration/conftest.py`).

## `audit/`: the `utinix_audit` database

A separate Alembic environment (own history and `alembic.ini`), so application roles in `utinix`
never reach audit rows. Run `uv run alembic -c migrations/audit/alembic.ini upgrade head` with
`UTINIX_AUDIT_MIGRATOR_URL`. Rows are hash-chained per org and append-only.
