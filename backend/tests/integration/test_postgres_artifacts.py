"""`PostgresArtifactRepository` on real Postgres (migration 0021, ADR 0029 step 2b):

- RLS keeps every row to its owner (I-5); another user sees ``None``/``[]``.
- Each ``create`` writes the artifact and version 1, body included, in one transaction;
  ``get_version`` with ``with_body=True`` reads the same text back (ADR 0029 as amended, #169).
- ``list_mine`` pages newest-first with an opaque cursor; ``limit`` clamps to ``[1, 200]``.
- ``list_versions`` reads through RLS on the parent ``conversation.artifact`` row.
- The 64 KiB cap is checked by the port and again by the table; a failed version insert leaves
  no artifact row behind.
"""

from __future__ import annotations

from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.connection_world import seed_org
from utinix.contracts.text import MaskedText
from utinix.vault import api as vault
from utinix.vault.ports import ArtifactCitation, NewArtifact, Requester

pytestmark = pytest.mark.integration


def _seed_chat(engine: Engine, org: UUID, user: UUID) -> UUID:
    with engine.begin() as c:
        return c.execute(
            text(
                "INSERT INTO conversation.chat (org_id, user_id, title) "
                "VALUES (:o, :u, 'My chat') RETURNING id"
            ),
            {"o": org, "u": user},
        ).scalar_one()


def _document(
    chat_id: UUID, *, title: str = "Draft reply", body: str = "# Hello\n\nA paragraph."
) -> NewArtifact:
    return NewArtifact(
        chat_id=chat_id,
        message_id=UUID(int=1),
        type="Document",
        title=MaskedText(title),
        body=MaskedText(body),
        citations=(),
    )


async def test_create_writes_version_one_and_the_body_round_trips(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    alice = Requester(org, alice_id)
    chat = _seed_chat(migrated_engine, org, alice_id)

    repo = vault.create_artifact_repository(api_engine)
    stored = await repo.create(alice, _document(chat))

    assert stored.current_version == 1
    assert stored.type == "Document"
    assert stored.chat_id == chat

    version = await repo.get_version(alice, stored.id, 1, with_body=True)
    assert version is not None
    assert version.version == 1
    assert version.body == MaskedText("# Hello\n\nA paragraph.")
    assert version.size_bytes == len(b"# Hello\n\nA paragraph.")
    assert version.created_by == alice_id


async def test_another_user_cannot_see_the_artifact(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    org, (alice_id, bob_id) = seed_org(migrated_engine, 2)
    alice, bob = Requester(org, alice_id), Requester(org, bob_id)
    chat = _seed_chat(migrated_engine, org, alice_id)

    repo = vault.create_artifact_repository(api_engine)
    stored = await repo.create(alice, _document(chat))

    # I-5: another user sees nothing, never raises.
    assert await repo.get(bob, stored.id) is None
    assert await repo.get_version(bob, stored.id, 1) is None
    assert await repo.list_versions(bob, stored.id) == []
    page = await repo.list_mine(bob)
    assert page.items == ()
    # Alice still sees hers.
    assert await repo.get(alice, stored.id) is not None


async def test_create_in_someone_elses_chat_is_a_lookup_error(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    org, (alice_id, bob_id) = seed_org(migrated_engine, 2)
    bob = Requester(org, bob_id)
    chat = _seed_chat(migrated_engine, org, alice_id)

    repo = vault.create_artifact_repository(api_engine)
    with pytest.raises(LookupError):
        await repo.create(bob, _document(chat))


async def test_list_mine_pages_newest_first(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    alice = Requester(org, alice_id)
    chat = _seed_chat(migrated_engine, org, alice_id)

    repo = vault.create_artifact_repository(api_engine)
    ids: list[UUID] = []
    for i in range(5):
        stored = await repo.create(alice, _document(chat, title=f"Draft {i}", body=f"body {i}"))
        ids.append(stored.id)

    page = await repo.list_mine(alice, limit=2)
    assert [a.id for a in page.items] == ids[::-1][:2]
    assert page.cursor is not None

    page2 = await repo.list_mine(alice, limit=2, cursor=page.cursor)
    assert [a.id for a in page2.items] == ids[::-1][2:4]
    assert page2.cursor is not None

    page3 = await repo.list_mine(alice, limit=2, cursor=page2.cursor)
    assert [a.id for a in page3.items] == ids[::-1][4:]
    # Last page has no next cursor.
    assert page3.cursor is None


async def test_bad_cursor_is_refused(migrated_engine: Engine, api_engine: AsyncEngine) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    alice = Requester(org, alice_id)

    repo = vault.create_artifact_repository(api_engine)
    with pytest.raises(ValueError, match="cursor is not a well-formed uuid"):
        await repo.list_mine(alice, cursor="not-a-uuid")


async def test_citations_round_trip_through_jsonb(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    alice = Requester(org, alice_id)
    chat = _seed_chat(migrated_engine, org, alice_id)

    cite = ArtifactCitation(
        chunk_id=UUID(int=11),
        document_version_id=UUID(int=12),
        title="HR Policy v3",
        quote=MaskedText("180 days for eligible staff"),
    )
    new = NewArtifact(
        chat_id=chat,
        message_id=UUID(int=1),
        type="Document",
        title=MaskedText("With citations"),
        body=MaskedText("The leave policy allows [1] the full period."),
        citations=(cite,),
    )

    repo = vault.create_artifact_repository(api_engine)
    stored = await repo.create(alice, new)
    version = await repo.get_version(alice, stored.id, 1)
    assert version is not None
    assert version.citations == (cite,)


async def test_bodies_are_kept_in_the_version_row_and_not_returned_unasked(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    alice = Requester(org, alice_id)
    chat = _seed_chat(migrated_engine, org, alice_id)
    body = "def total(rows):\n    return sum(r.amount for r in rows)  # \u20b9\n"

    repo = vault.create_artifact_repository(api_engine)
    stored = await repo.create(alice, _document(chat, body=body))

    with migrated_engine.connect() as c:
        row = c.execute(
            text("SELECT body, size_bytes FROM conversation.artifact_version "
                 "WHERE artifact_id = :a"),
            {"a": stored.id},
        ).one()  # fmt: skip
    assert (row.body, row.size_bytes) == (body, len(body.encode("utf-8")))
    plain = await repo.get_version(alice, stored.id, 1)
    assert plain is not None
    assert plain.body is None
    assert all(v.body is None for v in await repo.list_versions(alice, stored.id))


def test_the_table_refuses_a_body_over_64_kib_or_a_wrong_size(migrated_engine: Engine) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    chat = _seed_chat(migrated_engine, org, alice_id)
    with migrated_engine.begin() as c:
        artifact = c.execute(
            text("INSERT INTO conversation.artifact (org_id, user_id, chat_id, message_id, type, "
                 "title) VALUES (:o, :u, :c, :m, 'Document', 't') RETURNING id"),
            {"o": org, "u": alice_id, "c": chat, "m": UUID(int=1)},
        ).scalar_one()  # fmt: skip
    insert = text(
        "INSERT INTO conversation.artifact_version (artifact_id, version, body, size_bytes, "
        "created_by) VALUES (:a, :v, :b, :s, :u)"
    )
    big = "x" * (64 * 1024 + 1)
    for version, body, size in ((1, big, len(big)), (2, "short", 99)):
        with pytest.raises(IntegrityError), migrated_engine.begin() as c:
            c.execute(insert, {"a": artifact, "v": version, "b": body, "s": size, "u": alice_id})


async def test_a_failed_version_insert_leaves_no_artifact(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    org, (alice_id,) = seed_org(migrated_engine, 1)
    alice = Requester(org, alice_id)
    chat = _seed_chat(migrated_engine, org, alice_id)
    repo = vault.create_artifact_repository(api_engine)
    with migrated_engine.begin() as c:  # make every version insert fail, for this test only
        c.execute(text(
            "CREATE FUNCTION pg_temp_fail_version() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN RAISE EXCEPTION 'version insert failed'; END $$; "
            "CREATE TRIGGER fail_version BEFORE INSERT ON conversation.artifact_version "
            "FOR EACH ROW EXECUTE FUNCTION pg_temp_fail_version();"
        ))  # fmt: skip
    try:
        with pytest.raises(DBAPIError, match="version insert failed"):
            await repo.create(alice, _document(chat))
    finally:
        with migrated_engine.begin() as c:
            c.execute(text("DROP TRIGGER fail_version ON conversation.artifact_version; "
                           "DROP FUNCTION pg_temp_fail_version();"))  # fmt: skip
    assert (await repo.list_mine(alice)).items == ()
