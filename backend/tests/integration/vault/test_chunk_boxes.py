"""Chunk boxes (page, x0, y0, x1, y1) round-trip through `knowledge.chunk.bboxes` (MR-14)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.api import create_chunk_repository
from utinix.vault.ports import NewChunk

pytestmark = pytest.mark.integration

JAN = datetime(2026, 1, 1, tzinfo=UTC)
DENSE = [1.0] + [0.0] * 1023


@pytest.fixture
def document(migrated_engine: Engine) -> tuple[uuid.UUID, uuid.UUID]:
    org, col, doc = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with migrated_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO knowledge.collection VALUES (:c, :o, :n, 'ORG')"),
            {"c": col, "o": org, "n": f"c-{col}"},
        )
        conn.execute(
            text(
                "INSERT INTO knowledge.document (id, org_id, collection_id, title) "
                "VALUES (:d, :o, :c, 'Leave rules')"
            ),
            {"d": doc, "o": org, "c": col},
        )
    return org, doc


def stored_boxes(engine: Engine, org: uuid.UUID, content: str) -> object:
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT bboxes FROM knowledge.chunk WHERE org_id = :o AND content = :c"),
            {"o": org, "c": content},
        ).scalar_one()


async def test_boxes_round_trip_and_default_to_empty(
    worker_engine: AsyncEngine, migrated_engine: Engine, document: tuple[uuid.UUID, uuid.UUID]
) -> None:
    org, doc = document
    boxed = NewChunk(
        content="with boxes",
        embedding=DENSE,
        audience=frozenset({"HR-CO"}),
        page_start=1,
        page_end=2,
        bboxes=((1, 0.1, 0.2, 0.9, 0.3), (2, 0.0, 0.0, 0.5, 0.25)),
    )
    plain = NewChunk(content="no boxes", embedding=DENSE, audience=frozenset({"HR-CO"}))
    await create_chunk_repository(worker_engine).publish_version(org, doc, [boxed, plain], JAN)

    assert stored_boxes(migrated_engine, org, "with boxes") == [
        [1, 0.1, 0.2, 0.9, 0.3],
        [2, 0.0, 0.0, 0.5, 0.25],
    ]
    assert stored_boxes(migrated_engine, org, "no boxes") == []


async def test_a_bad_box_publishes_nothing(
    worker_engine: AsyncEngine, migrated_engine: Engine, document: tuple[uuid.UUID, uuid.UUID]
) -> None:
    org, doc = document
    bad = NewChunk(
        content="off the page",
        embedding=DENSE,
        audience=frozenset({"HR-CO"}),
        bboxes=((1, 0.1, 0.2, 1.5, 0.3),),
    )
    with pytest.raises(ValueError, match=r"within 0\.\.1"):
        await create_chunk_repository(worker_engine).publish_version(org, doc, [bad], JAN)
    with migrated_engine.connect() as conn:
        count = conn.execute(
            text("SELECT count(*) FROM knowledge.chunk WHERE org_id = :o"), {"o": org}
        ).scalar_one()
    assert count == 0
