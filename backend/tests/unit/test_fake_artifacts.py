"""``FakeArtifactRepository`` keeps the rules the Postgres adapter will enforce (ADR 0029
step 2): owner-only reads (I-5), ``MaskedText`` on title and body (I-6), ≤ 64 KiB per
version, and ``check_new_artifact`` refusing the same bad input the Postgres CHECKs will.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from uuid import UUID

import pytest

from utinix.contracts.text import MaskedText
from utinix.vault.fakes import FakeArtifactRepository
from utinix.vault.ports import (
    MAX_ARTIFACT_TITLE_CHARS,
    MAX_ARTIFACT_VERSION_BYTES,
    ArtifactCitation,
    NewArtifact,
    Requester,
    check_new_artifact,
)

ALICE = Requester(org_id=uuid.uuid4(), user_id=uuid.uuid4())
BOB = Requester(org_id=ALICE.org_id, user_id=uuid.uuid4())


def _doc(
    chat_id: UUID,
    *,
    body: str = "# Earned leave\n\nTwelve days a year [1].",
    title: str = "Earned leave summary",
) -> NewArtifact:
    return NewArtifact(
        chat_id=chat_id,
        message_id=uuid.uuid4(),
        type="Document",
        title=MaskedText(title),
        body=MaskedText(body),
        citations=(
            ArtifactCitation(
                chunk_id=uuid.uuid4(),
                document_version_id=uuid.uuid4(),
                title="HR Policy 2024",
                quote=MaskedText("Earned leave is twelve days a year."),
            ),
        ),
    )


def _code(chat_id: UUID, body: str = "print('hello')\n") -> NewArtifact:
    return NewArtifact(
        chat_id=chat_id,
        message_id=uuid.uuid4(),
        type="Code",
        title=MaskedText("hello.py"),
        body=MaskedText(body),
        citations=(),
    )


async def test_create_returns_a_version_1_row_the_owner_can_read_back() -> None:
    repo = FakeArtifactRepository()
    chat = uuid.uuid4()

    row = await repo.create(ALICE, _doc(chat))

    assert row.current_version == 1
    assert row.type == "Document"
    fetched = await repo.get(ALICE, row.id)
    assert fetched is not None
    assert fetched.title.value == "Earned leave summary"


async def test_get_version_returns_body_only_when_asked() -> None:
    repo = FakeArtifactRepository()
    row = await repo.create(ALICE, _doc(uuid.uuid4()))

    meta_only = await repo.get_version(ALICE, row.id, 1)
    assert meta_only is not None
    assert meta_only.body is None
    assert meta_only.size_bytes > 0

    with_body = await repo.get_version(ALICE, row.id, 1, with_body=True)
    assert with_body is not None
    assert with_body.body is not None
    assert "Twelve days a year" in with_body.body.value


async def test_another_user_sees_none_for_everything() -> None:
    """I-5 fail-closed. Cross-user is indistinguishable from "not found"; the API maps
    this to 404 without leaking existence."""
    repo = FakeArtifactRepository()
    row = await repo.create(ALICE, _doc(uuid.uuid4()))

    assert await repo.get(BOB, row.id) is None
    assert await repo.get_version(BOB, row.id, 1) is None
    assert await repo.list_versions(BOB, row.id) == []
    assert (await repo.list_mine(BOB)).items == ()


async def test_list_versions_is_newest_first_without_bodies() -> None:
    """Even before step 2b adds ``create_version``, a one-version artifact exercises the
    list shape: metadata only, no body on a list response (saves object-store round-trips
    for the API list route)."""
    repo = FakeArtifactRepository()
    row = await repo.create(ALICE, _doc(uuid.uuid4()))

    versions = await repo.list_versions(ALICE, row.id)
    assert [v.version for v in versions] == [1]
    assert versions[0].body is None


async def test_list_mine_pages_newest_first_with_opaque_cursor() -> None:
    repo = FakeArtifactRepository()
    chat = uuid.uuid4()
    rows = [await repo.create(ALICE, _doc(chat, title=f"Doc {i}")) for i in range(5)]

    first = await repo.list_mine(ALICE, limit=2)
    assert len(first.items) == 2
    assert first.cursor is not None
    assert first.items[0].id == rows[-1].id  # newest first

    second = await repo.list_mine(ALICE, limit=2, cursor=first.cursor)
    assert len(second.items) == 2
    assert first.items[0].id not in {r.id for r in second.items}

    third = await repo.list_mine(ALICE, limit=2, cursor=second.cursor)
    assert len(third.items) == 1
    assert third.cursor is None


async def test_list_mine_clamps_limit_and_refuses_bad_cursor() -> None:
    repo = FakeArtifactRepository()
    page = await repo.list_mine(ALICE, limit=0)  # clamps to 1
    assert page.items == ()

    with pytest.raises(ValueError, match="cursor is not a well-formed uuid"):
        await repo.list_mine(ALICE, cursor="not-a-uuid")


async def test_check_new_artifact_refuses_unmasked_title_and_body() -> None:
    chat = uuid.uuid4()
    bad_title = NewArtifact(
        chat_id=chat,
        message_id=uuid.uuid4(),
        type="Document",
        title="plain string, not MaskedText",  # pyright: ignore[reportArgumentType]
        body=MaskedText("ok"),
        citations=(),
    )
    with pytest.raises(TypeError, match="artifact title"):
        check_new_artifact(bad_title)

    bad_body = NewArtifact(
        chat_id=chat,
        message_id=uuid.uuid4(),
        type="Document",
        title=MaskedText("ok"),
        body="plain string, not MaskedText",  # pyright: ignore[reportArgumentType]
        citations=(),
    )
    with pytest.raises(TypeError, match="artifact body"):
        check_new_artifact(bad_body)


async def test_check_new_artifact_refuses_empty_and_oversized_bodies() -> None:
    chat = uuid.uuid4()
    empty = NewArtifact(
        chat_id=chat,
        message_id=uuid.uuid4(),
        type="Code",
        title=MaskedText(""),
        body=MaskedText(""),
        citations=(),
    )
    with pytest.raises(ValueError, match="must not be empty"):
        check_new_artifact(empty)

    oversized = NewArtifact(
        chat_id=chat,
        message_id=uuid.uuid4(),
        type="Document",
        title=MaskedText("big"),
        body=MaskedText("a" * (MAX_ARTIFACT_VERSION_BYTES + 1)),
        citations=(),
    )
    with pytest.raises(ValueError, match="over the"):
        check_new_artifact(oversized)


async def test_create_rejects_a_chat_that_is_not_the_users() -> None:
    """When ``_own_chat`` is wired, a cross-user chat is rejected with ``LookupError``
    (what the Postgres FK + RLS raises; the API maps it to 404)."""
    owned: dict[tuple[Requester, UUID], bool] = {}
    chat = uuid.uuid4()
    owned[(ALICE, chat)] = True

    def _owns(who: Requester, c: UUID) -> bool:
        return owned.get((who, c), False)

    repo = FakeArtifactRepository(_own_chat=_owns)

    await repo.create(ALICE, _doc(chat))  # OK, alice owns it

    with pytest.raises(LookupError, match="chat not found"):
        await repo.create(BOB, _doc(chat))


async def test_code_artifact_round_trips_without_citations() -> None:
    """A Code artifact comes from the general lane (ADR 0021). It carries no citations
    because general-lane answers do not cite the utility's documents."""
    repo = FakeArtifactRepository()
    row = await repo.create(ALICE, _code(uuid.uuid4()))

    assert row.type == "Code"
    v = await repo.get_version(ALICE, row.id, 1, with_body=True)
    assert v is not None
    assert v.citations == ()
    assert v.body is not None
    assert v.body.value == "print('hello')\n"


def test_check_new_artifact_refuses_nul_which_postgres_text_cannot_hold() -> None:
    chat = uuid.uuid4()
    with pytest.raises(ValueError, match="NUL"):
        check_new_artifact(_code(chat, body="a\x00b"))
    with pytest.raises(ValueError, match="NUL"):
        check_new_artifact(replace(_code(chat), title=MaskedText("x\x00.py")))


def test_check_new_artifact_refuses_a_title_over_the_column_cap() -> None:
    chat = uuid.uuid4()
    check_new_artifact(replace(_code(chat), title=MaskedText("t" * MAX_ARTIFACT_TITLE_CHARS)))
    with pytest.raises(ValueError, match="title"):
        check_new_artifact(
            replace(_code(chat), title=MaskedText("t" * (MAX_ARTIFACT_TITLE_CHARS + 1)))
        )
