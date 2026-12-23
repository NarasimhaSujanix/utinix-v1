"""#88 on a real server: sessions carry lock and statement timeouts, a misconfigured connection
is `DatabaseConfigError` (no retry fixes it), and an outage is still a `ConnectionError`.

Ported from the hybrid pipeline's store tests.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.api import create_engine, create_ingestion_queue
from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import DatabaseConfigError

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def admin_url(migrated_engine: Engine) -> str:
    return migrated_engine.url.render_as_string(hide_password=False)


async def _settings(engine: AsyncEngine) -> tuple[str, str]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT current_setting('lock_timeout'), current_setting('statement_timeout')")
            )
        ).one()
    return str(row[0]), str(row[1])


async def test_sessions_carry_lock_and_statement_timeouts(api_url: str) -> None:
    url = make_url(api_url).update_query_dict({"options": "-c application_name=probe"})
    engine = create_engine(url.render_as_string(hide_password=False), lock_timeout_ms=1234,
                           statement_timeout_ms=56789)  # fmt: skip
    default = create_engine(api_url)
    try:
        assert await _settings(engine) == ("1234ms", "56789ms")
        assert await _settings(default) == ("5s", "2min")
        async with engine.connect() as conn:  # options already in the URL are kept
            assert (await conn.execute(text("SHOW application_name"))).scalar_one() == "probe"
    finally:
        await engine.dispose()
        await default.dispose()


@pytest.fixture
async def short_engine(api_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(api_url, lock_timeout_ms=100, statement_timeout_ms=200)
    yield engine
    await engine.dispose()


async def test_a_lock_wait_or_statement_past_its_timeout_is_an_outage(
    admin_url: str, short_engine: AsyncEngine
) -> None:
    with pytest.raises(ConnectionError, match="database"), outages_as_connection_error():
        async with short_engine.connect() as conn:
            await conn.execute(text("SELECT pg_sleep(2)"))  # 57014
    holder = create_engine(admin_url)
    try:
        async with holder.connect() as hold:
            await hold.execute(text("SELECT pg_advisory_lock(8801)"))
            with pytest.raises(ConnectionError, match="database"), outages_as_connection_error():
                async with short_engine.connect() as conn:
                    await conn.execute(text("SELECT pg_advisory_lock(8801)"))  # 55P03
    finally:
        await holder.dispose()


@pytest.mark.parametrize(
    ("sqlstate", "retried"), [("40P01", True), ("42501", False), ("54000", False)]
)
async def test_server_states_are_typed_and_the_session_recovers(
    short_engine: AsyncEngine, sqlstate: str, retried: bool
) -> None:
    """A refusal (42501, as a row policy raises it) is not an outage; the transaction rolls
    back and the next statement on the same engine succeeds."""
    raise_it = f"DO $$BEGIN RAISE EXCEPTION 'refused' USING ERRCODE = '{sqlstate}'; END$$"
    with pytest.raises((ConnectionError, DBAPIError)) as raised, outages_as_connection_error():
        async with short_engine.begin() as conn:
            await conn.execute(text(raise_it))
    assert isinstance(raised.value, ConnectionError) is retried
    async with short_engine.connect() as conn:
        assert (await conn.execute(text("SELECT 1"))).scalar_one() == 1


def _variant(url: str, case: str) -> str:
    parsed = make_url(url)
    wrong = "WRONGPW"
    return {
        "wrong_password": parsed.set(password=wrong),
        "unknown_database": parsed.set(database="nosuchdb"),
        "unknown_role": parsed.set(username="ghostrole", password=wrong),
        "sslmode_bogus": parsed.update_query_dict({"sslmode": "bogus"}),
        "ssl_required": parsed.update_query_dict({"sslmode": "require"}),  # the server has no TLS
        "bad_option": parsed.update_query_dict({"target_session_attrs": "bogus"}),
    }[case].render_as_string(hide_password=False)


async def _touch(url: str) -> None:
    """One real repository call, through Vault's own error typing."""
    engine = create_engine(url)
    try:
        await create_ingestion_queue(engine, uuid.uuid4(), ("knowledge_owner",)).find_by_key("k")
    finally:
        await engine.dispose()


CASES = ["wrong_password", "unknown_database", "unknown_role", "sslmode_bogus", "ssl_required",
         "bad_option"]  # fmt: skip


@pytest.mark.parametrize("host", [None, "localhost"])
@pytest.mark.parametrize("case", CASES)
async def test_misconfigured_connection_is_a_configuration_error(
    api_url: str, case: str, host: str | None
) -> None:
    """`localhost` may also try ::1 and be refused there: the FATAL answer must still decide."""
    url = make_url(_variant(api_url, case))
    url = url.set(host=host) if host else url
    with pytest.raises(DatabaseConfigError) as raised:
        await _touch(url.render_as_string(hide_password=False))
    assert not isinstance(raised.value, OSError), "a misconfiguration is never retried"
    message = str(raised.value)
    assert message.startswith("database connection refused (")
    for leak in ("WRONGPW", "test_api_login", "nosuchdb", "ghostrole", "bogus"):
        assert leak not in message


async def test_too_many_connections_for_the_role_is_retryable(
    api_url: str, migrated_engine: Engine
) -> None:
    role = f"lim{uuid.uuid4().hex[:6]}"
    with migrated_engine.begin() as conn:
        conn.execute(text(f"CREATE ROLE {role} LOGIN PASSWORD 'p' CONNECTION LIMIT 0"))
    url = make_url(api_url).set(username=role, password="p")  # noqa: S106 - test role
    try:
        with pytest.raises(ConnectionError, match="database"):
            await _touch(url.render_as_string(hide_password=False))
    finally:
        with migrated_engine.begin() as conn:
            conn.execute(text(f"DROP ROLE {role}"))
