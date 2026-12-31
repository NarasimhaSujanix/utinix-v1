"""Admin decisions travel from `ops.outbox` to the hash-chained `utinix_audit` (ADR 0013)."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_audit_database import audit_engine  # noqa: F401  # pyright: ignore[reportUnusedImport] - pytest fixture used by name
from tests.integration.test_postgres_audit import writer_engine, writer_url  # noqa: F401  # pyright: ignore[reportUnusedImport] - pytest fixtures used by name
from utinix.vault import api as vault
from utinix.vault.fakes import FakeAuditRepository
from utinix.vault.ports import AuditOutbox
from utinix_server.audit_relay import actor_hasher

pytestmark = pytest.mark.integration

ORG, USER = uuid.uuid4(), str(uuid.uuid4())
hasher = actor_hasher(b"k" * 32)


@pytest.fixture(autouse=True)
def _empty(migrated_engine: Engine) -> Iterator[None]:
    """Other tests leave rows in the queue, and this one's must not be left to them."""

    def clear() -> None:
        with migrated_engine.begin() as c:
            c.execute(text("SET LOCAL ROLE utinix_worker"))
            c.execute(text("UPDATE ops.outbox SET sent_at = now() WHERE sent_at IS NULL"))

    clear()
    yield
    clear()


def decide(engine: Engine, *payloads: dict[str, str]) -> None:
    with engine.begin() as c:
        c.execute(text("SET LOCAL ROLE utinix_api"))
        c.execute(text("SELECT ops.set_request_context(:o, :u, '{}', '{}')"),
                  {"o": ORG, "u": USER})  # fmt: skip
        for p in payloads:
            c.execute(text("INSERT INTO ops.outbox (org_id, topic, payload) VALUES "
                           "(:o, 'audit.ingestion_accepted', CAST(:p AS jsonb))"),
                      {"o": ORG, "p": json.dumps({"actor_id": USER, **p})})  # fmt: skip


def trail(engine: Engine) -> list[tuple[str, str, str]]:
    with engine.connect() as c:
        c.execute(text("SELECT set_config('app.org_id', :o, false)"), {"o": str(ORG)})
        assert c.execute(text("SELECT audit.verify_chain(:o)"), {"o": ORG}).scalar_one() is None
        rows = c.execute(text("SELECT action, object_id, actor_hmac FROM audit.audit_event "
                              "WHERE org_id = :o ORDER BY seq"), {"o": ORG})  # fmt: skip
        return [(r.action, r.object_id, r.actor_hmac) for r in rows]


async def test_decisions_reach_the_trail_once_and_a_bad_one_does_not_block_the_next(
    migrated_engine: Engine,
    worker_engine: AsyncEngine,
    writer_engine: AsyncEngine,  # noqa: F811 - pytest fixture injection
    audit_engine: Engine,  # noqa: F811 - pytest fixture injection
) -> None:
    outbox = vault.create_audit_outbox(worker_engine, hasher)
    audit = vault.create_audit_repository(writer_engine)
    decide(migrated_engine, {"job_id": "1", "note": "words a person typed"})
    decide(migrated_engine, {"job_id": "2"})
    assert (await outbox.state()).waiting == 2
    assert [await outbox.deliver_one(audit) for _ in range(3)] == [False, True, None]
    assert trail(audit_engine) == [("ingestion.accepted", "2", hasher(USER))]
    state = await outbox.state()
    assert (state.waiting, state.failing) == (1, 1), "a refused row is kept, not dropped"

    # Two relays at once share the queue: no row twice.
    decide(migrated_engine, *({"job_id": str(n)} for n in range(3, 11)))

    async def relay(box: AuditOutbox) -> None:
        while await box.deliver_one(audit):
            pass

    await asyncio.gather(relay(outbox), relay(vault.create_audit_outbox(worker_engine, hasher)))
    assert sorted(int(r[1]) for r in trail(audit_engine)) == list(range(2, 11))


async def test_an_audit_outage_leaves_the_row_untouched(
    migrated_engine: Engine, worker_engine: AsyncEngine
) -> None:
    down = vault.create_engine("postgresql+psycopg://nobody:x@127.0.0.1:1/none")
    outbox = vault.create_audit_outbox(worker_engine, hasher)
    decide(migrated_engine, {"job_id": "1"})
    with pytest.raises(ConnectionError):
        await outbox.deliver_one(vault.create_audit_repository(down))
    await down.dispose()
    assert (await outbox.state()).failing == 0

    back = FakeAuditRepository()
    assert await outbox.deliver_one(back) is True
    assert back.events[0].object_id == "1"
