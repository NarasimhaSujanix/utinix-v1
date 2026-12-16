"""The one Postgres fixture set for integration and leak tests (loaded from tests/conftest.py).

Starts a throwaway pgvector container, migrates it to head with the real Alembic scripts, and
hands tests a superuser engine plus an API-only login. Never an existing server.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine
from testcontainers.community.postgres import PostgresContainer

from utinix.vault import api as vault

# pgvector 0.8.7 on Postgres 17, as pinned in plan 03 section 3; bump together with deploy/.
PG_IMAGE = os.environ.get("UTINIX_TEST_PG_IMAGE", "pgvector/pgvector:0.8.7-pg17")
BACKEND_DIR = Path(__file__).resolve().parents[1]
API_LOGIN, API_PASSWORD = "test_api_login", "test-only-password"
WORKER_LOGIN = "test_worker_login"


def pytest_asyncio_loop_factories(
    config: pytest.Config, item: pytest.Item
) -> dict[str, Callable[[], asyncio.AbstractEventLoop]]:
    """psycopg's async mode needs a selector loop (Windows defaults to proactor)."""
    return {"selector": asyncio.SelectorEventLoop}


def alembic_config() -> Config:
    return Config(str(BACKEND_DIR / "alembic.ini"))


@pytest.fixture(scope="session")
def pg_container() -> Iterator[PostgresContainer]:
    with PostgresContainer(PG_IMAGE, driver="psycopg") as container:
        yield container


@pytest.fixture(scope="session")
def migrated_engine(pg_container: PostgresContainer) -> Iterator[Engine]:
    engine = create_engine(pg_container.get_connection_url())
    config = alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def api_url(migrated_engine: Engine) -> Iterator[str]:
    """A login role whose only privileges come from membership in utinix_api."""
    with migrated_engine.begin() as conn:
        conn.execute(
            text(f"CREATE ROLE {API_LOGIN} LOGIN PASSWORD '{API_PASSWORD}' IN ROLE utinix_api")
        )
    url = make_url(str(migrated_engine.url)).set(username=API_LOGIN, password=API_PASSWORD)
    yield url.render_as_string(hide_password=False)
    with migrated_engine.begin() as conn:
        conn.execute(text(f"DROP ROLE {API_LOGIN}"))


@pytest.fixture
async def api_engine(api_url: str) -> AsyncIterator[AsyncEngine]:
    engine = vault.create_engine(api_url)
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
def worker_url(migrated_engine: Engine) -> Iterator[str]:
    """A login role whose only privileges come from membership in utinix_worker."""
    with migrated_engine.begin() as conn:
        conn.execute(
            text(
                f"CREATE ROLE {WORKER_LOGIN} LOGIN PASSWORD '{API_PASSWORD}' IN ROLE utinix_worker"
            )
        )
    url = make_url(str(migrated_engine.url)).set(username=WORKER_LOGIN, password=API_PASSWORD)
    yield url.render_as_string(hide_password=False)
    with migrated_engine.begin() as conn:
        conn.execute(text(f"DROP ROLE {WORKER_LOGIN}"))


@pytest.fixture
async def worker_engine(worker_url: str) -> AsyncIterator[AsyncEngine]:
    engine = vault.create_engine(worker_url)
    yield engine
    await engine.dispose()
