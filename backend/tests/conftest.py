"""Session-wide guards. These exist because the previous attempt's tests hit the live database."""

from __future__ import annotations

import os

import pytest

# Database fixtures (Testcontainers only) shared by tests/integration and tests/leak.
pytest_plugins = ["tests.db_fixtures"]


def pytest_sessionstart(session: pytest.Session) -> None:
    """Refuse to run if a database URL leaks in from the environment.

    Integration tests get their database from a Testcontainers fixture that they start
    themselves. They never fall back to an existing server, so DATABASE_URL must be unset.
    """
    for var in ("DATABASE_URL", "PGHOST", "PGDATABASE"):
        if os.environ.get(var):
            pytest.exit(
                f"{var} is set. Tests never use an external database; unset it and let the "
                "integration fixtures start a container.",
                returncode=3,
            )
