"""AuditRepository against the utinix_audit database, as an INSERT-only writer login."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_audit_database import audit_engine  # noqa: F401  # pyright: ignore[reportUnusedImport] - pytest fixture used by name
from utinix.vault import api as vault
from utinix.vault.ports import AuditEvent, ToolCall

pytestmark = pytest.mark.integration

WRITER_LOGIN, WRITER_PASSWORD = "audit_writer_test", "audit-writer-test-only"


@pytest.fixture(scope="module")
def writer_url(audit_engine: Engine) -> Iterator[str]:  # noqa: F811 - pytest fixture injection
    with audit_engine.begin() as c:
        c.execute(text(f"DROP ROLE IF EXISTS {WRITER_LOGIN}"))
        c.execute(
            text(f"CREATE ROLE {WRITER_LOGIN} LOGIN PASSWORD '{WRITER_PASSWORD}' "
                 "IN ROLE utinix_audit_writer")
        )  # fmt: skip
    url = make_url(str(audit_engine.url)).set(username=WRITER_LOGIN, password=WRITER_PASSWORD)
    yield url.render_as_string(hide_password=False)
    with audit_engine.begin() as c:
        c.execute(text(f"DROP ROLE {WRITER_LOGIN}"))


@pytest.fixture
async def writer_engine(writer_url: str) -> AsyncIterator[AsyncEngine]:
    engine = vault.create_engine(writer_url)
    yield engine
    await engine.dispose()


async def test_events_and_tool_calls_are_written_and_chained(
    writer_engine: AsyncEngine,
    audit_engine: Engine,  # noqa: F811 - pytest fixture injection
) -> None:
    org = uuid.uuid4()
    repo = vault.create_audit_repository(writer_engine)
    for version in (1, 2):
        await repo.record(
            AuditEvent(org_id=org, action="change_request.applied", object_type="change_request",
                       outcome="success", actor_kind="user", actor_hmac="k3J9xQ2mT8vW1zYb",
                       object_id=str(uuid.uuid4()), details={"version": version})
        )  # fmt: skip
    await repo.record_tool_call(
        ToolCall(org, uuid.uuid4(), "billing.lookup", "b" * 64, "denied", 4)
    )
    with audit_engine.connect() as c:
        seqs = (
            c.execute(
                text("SELECT seq FROM audit.audit_event WHERE org_id = :o ORDER BY seq"), {"o": org}
            )
            .scalars()
            .all()
        )
        c.execute(text("SELECT set_config('app.org_id', :o, false)"), {"o": str(org)})
        broken = c.execute(text("SELECT audit.verify_chain(:o)"), {"o": org}).scalar_one()
        calls = c.execute(
            text("SELECT count(*) FROM audit.tool_call_audit WHERE org_id = :o"), {"o": org}
        ).scalar_one()
    assert seqs == [1, 2]
    assert broken is None
    assert calls == 1
