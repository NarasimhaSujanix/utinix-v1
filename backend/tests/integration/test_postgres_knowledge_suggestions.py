"""An employee sends a file in, an owner decides: on real Postgres (migration 0037, I-5, I-8).

The functions and policies decide who may send, see and approve; nothing is queued for Lens,
and so nothing can be found, before a knowledge owner who is not the sender approves.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.contracts.text import MaskedText
from utinix.vault.api import create_knowledge_suggestions
from utinix.vault.ports import (
    SUGGESTIONS_WAITING_MAX,
    BlockedFileError,
    Caller,
    NewSuggestion,
    TooManySuggestionsError,
)

pytestmark = pytest.mark.integration

OWNER = "knowledge_owner"


@dataclass(frozen=True)
class World:
    api: AsyncEngine
    root: Engine
    org_id: uuid.UUID
    tariffs: uuid.UUID
    legal: uuid.UUID

    def person(self, *groups: str, roles: tuple[str, ...] = ()) -> Caller:
        user = uuid.uuid4()
        with self.root.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO identity.app_user (id, org_id, idp_subject, display_name) "
                    "VALUES (:u, :o, :s, 'Asha Rao')"
                ),
                {"u": user, "o": self.org_id, "s": user.hex},
            )
        return Caller(self.org_id, user, frozenset(roles), frozenset(groups))

    def file(self) -> uuid.UUID:
        sha = uuid.uuid4().hex * 2
        with self.root.begin() as conn:
            return conn.execute(
                text(
                    "INSERT INTO storage.stored_object (org_id, bucket, object_key, sha256, "
                    "size_bytes, sniffed_mime, privacy_class) VALUES (:o, 'ut-quarantine', :k, "
                    ":s, 4, 'text/plain', 'ORG') RETURNING id"
                ),
                {"o": self.org_id, "k": f"sha256/{sha[:2]}/{sha[2:4]}/{sha}", "s": sha},
            ).scalar_one()

    def new(self, collection: uuid.UUID | None = None, **over: Any) -> NewSuggestion:
        made = NewSuggestion(
            collection_id=collection or self.tariffs,
            object_id=self.file(),
            doc_family_id="order.pdf",
            source_ext="pdf",
            file_name=MaskedText("order.pdf"),
            reason=MaskedText("The new order"),
            max_attempts=6,
        )
        return replace(made, **over)

    def rows(self, statement: str) -> list[dict[str, Any]]:
        with self.root.connect() as conn:
            return [dict(r) for r in conn.execute(text(statement), {"o": self.org_id}).mappings()]

    def jobs(self) -> list[dict[str, Any]]:
        return self.rows("SELECT * FROM knowledge.ingestion_job WHERE org_id = :o")


@pytest.fixture
def world(api_engine: AsyncEngine, migrated_engine: Engine) -> World:
    with migrated_engine.begin() as conn:
        org_id = conn.execute(
            text("INSERT INTO identity.org (name, slug) VALUES ('D', :s) RETURNING id"),
            {"s": f"ks-{uuid.uuid4().hex[:12]}"},
        ).scalar_one()
        made = [
            conn.execute(
                text(
                    "INSERT INTO knowledge.collection (id, org_id, name, privacy_class, "
                    "default_audience) VALUES (ops.uuid7(), :o, :n, 'ORG', ARRAY[:g]) RETURNING id"
                ),
                {"o": org_id, "n": name, "g": group},
            ).scalar_one()
            for name, group in (("Tariffs", "billing"), ("Legal", "legal"))
        ]
    return World(api_engine, migrated_engine, org_id, made[0], made[1])


async def test_a_sent_file_waits_and_nothing_is_queued(world: World) -> None:
    store = create_knowledge_suggestions(world.api)
    sender, owner = world.person("billing"), world.person("billing", roles=(OWNER,))
    new = world.new()

    sent = await store.suggest(sender, new)

    assert sent is not None
    assert world.jobs() == []
    (mine,) = await store.visible(sender)
    assert (mine.id, mine.mine, mine.status, mine.file_name) == (sent, True, "waiting", "order.pdf")
    (seen,) = await store.visible(owner, world.tariffs)
    assert (seen.mine, seen.sent_by_name, seen.reason) == (False, "Asha Rao", "The new order")
    assert (seen.object_id, seen.replaces) == (new.object_id, False)


async def test_an_approval_queues_the_file_once_as_the_senders(world: World) -> None:
    store = create_knowledge_suggestions(world.api)
    sender, owner = world.person("billing"), world.person("billing", roles=(OWNER,))
    new = world.new()
    sent = await store.suggest(sender, new)
    assert sent is not None

    assert await store.decide(owner, world.tariffs, sent, approve=True) == "approved"
    assert await store.decide(owner, world.tariffs, sent, approve=True) == "already_decided"
    assert await store.decide(owner, world.tariffs, sent, approve=False) == "already_decided"

    (job,) = world.jobs()
    assert (job["collection_id"], job["object_id"]) == (world.tariffs, new.object_id)
    assert (job["status"], job["created_by"], job["max_attempts"]) == ("queued", sender.user_id, 6)
    assert (job["doc_family_id"], job["source_ext"]) == ("order.pdf", "pdf")
    assert await store.visible(sender) == []
    assert await store.visible(owner) == []
    (row,) = world.rows("SELECT * FROM knowledge.suggestion WHERE org_id = :o")
    assert (row["status"], row["decided_by"], row["job_id"]) == (
        "approved", owner.user_id, job["id"],
    )  # fmt: skip
    audit = world.rows("SELECT topic, payload FROM ops.outbox WHERE org_id = :o ORDER BY id")
    assert [a["topic"] for a in audit] == [
        "audit.knowledge_suggested", "audit.knowledge_suggestion_decided",
    ]  # fmt: skip
    assert "order.pdf" not in str(audit)  # ids and codes only (I-1)
    assert "The new order" not in str(audit)


async def test_a_refusal_queues_nothing_and_tells_the_sender(world: World) -> None:
    store = create_knowledge_suggestions(world.api)
    sender, owner = world.person("billing"), world.person("billing", roles=(OWNER,))
    sent = await store.suggest(sender, world.new())
    assert sent is not None
    assert await store.decide(owner, world.tariffs, sent, approve=False) == "rejected"
    assert world.jobs() == []
    (told,) = await store.visible(sender)
    assert told.status == "rejected"
    assert await store.visible(owner) == []


async def test_nobody_approves_their_own_file(world: World) -> None:
    store = create_knowledge_suggestions(world.api)
    owner = world.person("billing", roles=(OWNER,))
    sent = await store.suggest(owner, world.new())
    assert sent is not None
    assert await store.decide(owner, world.tariffs, sent, approve=True) == "self_approval"
    assert world.jobs() == []
    with world.root.begin() as conn, pytest.raises(DBAPIError):  # the table says so as well
        conn.execute(
            text(
                "UPDATE knowledge.suggestion SET status = 'rejected', decided_by = suggested_by, "
                "decided_at = now() WHERE id = :s"
            ),
            {"s": sent},
        )


@pytest.mark.parametrize("roles", [(), ("platform_admin",), ("auditor",), ("employee",)])
async def test_only_a_knowledge_owner_decides_and_sees_what_waits(
    world: World, roles: tuple[str, ...]
) -> None:
    store = create_knowledge_suggestions(world.api)
    sent = await store.suggest(world.person("billing"), world.new())
    assert sent is not None
    other = world.person("billing", roles=roles)
    assert await store.visible(other) == []
    with pytest.raises(PermissionError):
        await store.decide(other, world.tariffs, sent, approve=True)
    assert world.jobs() == []


async def test_a_collection_one_cannot_open_takes_and_shows_nothing(world: World) -> None:
    store = create_knowledge_suggestions(world.api)
    sent = await store.suggest(world.person("legal"), world.new(world.legal))
    assert sent is not None
    outsider = world.person("billing", roles=(OWNER,))
    assert await store.suggest(outsider, world.new(world.legal)) is None
    assert await store.visible(outsider) == []
    assert await store.visible(outsider, world.legal) == []
    for collection in (world.legal, world.tariffs):
        assert await store.decide(outsider, collection, sent, approve=True) == "not_found"
    assert await store.suggest(world.person(), world.new()) is None  # no groups: nothing
    stranger = replace(world.person("legal", roles=(OWNER,)), org_id=uuid.uuid4())
    assert await store.decide(stranger, world.legal, sent, approve=True) == "not_found"
    assert await store.visible(stranger) == []


async def test_an_unknown_file_is_refused(world: World) -> None:
    store = create_knowledge_suggestions(world.api)
    sender = world.person("billing")
    assert await store.suggest(sender, world.new(object_id=uuid.uuid4())) is None


async def test_sending_the_same_file_again_changes_nothing(world: World) -> None:
    store = create_knowledge_suggestions(world.api)
    sender, new = world.person("billing"), world.new()
    first = await store.suggest(sender, new)
    assert await store.suggest(sender, new) == first
    assert len(await store.visible(sender)) == 1


async def test_one_person_cannot_fill_the_queue(world: World) -> None:
    store = create_knowledge_suggestions(world.api)
    sender = world.person("billing")
    for _ in range(SUGGESTIONS_WAITING_MAX):
        assert await store.suggest(sender, world.new()) is not None
    with pytest.raises(TooManySuggestionsError):
        await store.suggest(sender, world.new())
    assert await store.suggest(world.person("billing"), world.new()) is not None


async def test_the_owner_is_told_the_file_replaces_one_in_force(world: World) -> None:
    with world.root.begin() as conn:
        document = conn.execute(
            text(
                "INSERT INTO knowledge.document (id, org_id, collection_id, title, external_ref) "
                "VALUES (ops.uuid7(), :o, :c, 'Order', 'order.pdf') RETURNING id"
            ),
            {"o": world.org_id, "c": world.tariffs},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO knowledge.document_version (id, org_id, document_id, version_no, "
                "status, valid) VALUES (ops.uuid7(), :o, :d, 1, 'effective', "
                "tstzrange(now(), NULL))"
            ),
            {"o": world.org_id, "d": document},
        )
    store = create_knowledge_suggestions(world.api)
    await store.suggest(world.person("billing"), world.new())
    (seen,) = await store.visible(world.person("billing", roles=(OWNER,)))
    assert seen.replaces


async def test_two_waiting_files_of_one_name_are_both_flagged(world: World) -> None:
    store = create_knowledge_suggestions(world.api)
    owner = world.person("billing", roles=(OWNER,))
    for _ in range(2):
        await store.suggest(world.person("billing"), world.new())
    first, second = await store.visible(owner)
    assert (first.replaces, second.replaces) == (True, True)
    assert await store.decide(owner, world.tariffs, first.id, approve=True) == "approved"
    (left,) = await store.visible(owner)  # the first is only queued, and still counts
    assert (left.id, left.replaces) == (second.id, True)


async def test_a_blocked_file_is_not_taken_and_can_only_be_refused(world: World) -> None:
    store = create_knowledge_suggestions(world.api)
    sender, owner = world.person("billing"), world.person("billing", roles=(OWNER,))
    new = world.new()
    sent = await store.suggest(sender, new)
    assert sent is not None
    with world.root.begin() as conn:
        conn.execute(
            text("SELECT ops.set_request_context(:o, NULL, '{}', '{scanner}')"),
            {"o": world.org_id},
        )
        conn.execute(
            text(
                "UPDATE storage.stored_object SET scan_status = 'blocked', scanned_at = now(), "
                "scan_engine = 'clamav:1', scan_reason = 'malware' WHERE id = :i"
            ),
            {"i": new.object_id},
        )
    assert await store.decide(owner, world.tariffs, sent, approve=True) == "blocked"
    assert world.jobs() == []
    assert await store.decide(owner, world.tariffs, sent, approve=False) == "rejected"
    with pytest.raises(BlockedFileError):
        await store.suggest(sender, new)


async def test_a_file_that_was_deleted_is_not_approved(world: World) -> None:
    store = create_knowledge_suggestions(world.api)
    sender, owner = world.person("billing"), world.person("billing", roles=(OWNER,))
    new = world.new()
    sent = await store.suggest(sender, new)
    assert sent is not None
    with world.root.begin() as conn:
        conn.execute(
            text("UPDATE storage.stored_object SET deleted_at = now() WHERE id = :i"),
            {"i": new.object_id},
        )
    assert await store.decide(owner, world.tariffs, sent, approve=True) == "not_found"
    assert world.jobs() == []


async def test_an_approval_carries_the_collections_date_and_the_count_is_ones_own(
    world: World,
) -> None:
    store = create_knowledge_suggestions(world.api)
    sender, owner = world.person("billing"), world.person("billing", roles=(OWNER,))
    sent = await store.suggest(sender, world.new())
    assert sent is not None
    assert (await store.waiting(sender), await store.waiting(owner)) == (1, 0)
    start = date(2026, 12, 30)
    await store.decide(owner, world.tariffs, sent, approve=True, effective_from=start)
    (job,) = world.jobs()
    assert (job["effective_from"], await store.waiting(sender)) == (start, 0)


async def test_the_early_count_is_the_one_the_limit_uses(world: World) -> None:
    store = create_knowledge_suggestions(world.api)
    sender = world.person("billing", "legal")
    for _ in range(SUGGESTIONS_WAITING_MAX):
        await store.suggest(sender, world.new())
    left = replace(sender, groups=frozenset({"legal"}))  # out of the group: still theirs
    assert await store.waiting(left) == SUGGESTIONS_WAITING_MAX
    with pytest.raises(TooManySuggestionsError):
        await store.suggest(left, world.new(world.legal))
    with world.root.begin() as conn:
        conn.execute(
            text("UPDATE knowledge.collection SET status = 'archived' WHERE id = :c"),
            {"c": world.tariffs},
        )
    assert await store.waiting(left) == 0  # nobody can decide those any more
    assert await store.suggest(left, world.new(world.legal)) is not None


async def test_one_file_is_found_past_the_end_of_the_list(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("utinix.vault.internal.suggestions.SUGGESTIONS_SHOWN_MAX", 1)
    store = create_knowledge_suggestions(world.api)
    sender, owner = world.person("billing"), world.person("billing", roles=(OWNER,))
    await store.suggest(sender, world.new())
    last = await store.suggest(sender, world.new())
    assert last is not None
    assert last not in {row.id for row in await store.visible(owner)}
    found = await store.one(owner, world.tariffs, last)
    assert found is not None
    assert found.id == last
    assert await store.one(owner, world.legal, last) is None
    assert await store.one(world.person("billing"), world.tariffs, last) is None


async def test_the_api_login_cannot_write_the_table_itself(world: World) -> None:
    store = create_knowledge_suggestions(world.api)
    sent = await store.suggest(world.person("billing"), world.new())
    owner = world.person("billing", roles=(OWNER,))
    async with world.api.connect() as conn:
        for statement in (
            "UPDATE knowledge.suggestion SET status = 'approved' WHERE id = :s",
            "DELETE FROM knowledge.suggestion WHERE id = :s",
        ):
            await conn.execute(
                text("SELECT ops.set_request_context(:o, :u, :g, :r)"),
                {"o": world.org_id, "u": owner.user_id, "g": ["billing"], "r": [OWNER]},
            )
            with pytest.raises(DBAPIError, match="permission denied"):
                await conn.execute(text(statement), {"s": sent})
            await conn.rollback()
