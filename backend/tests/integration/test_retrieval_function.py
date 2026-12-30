"""KN-17 on a real Postgres: the one door to chunks, grants, RLS backstop, fail-closed rules."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.integration

ORG, OTHER_ORG = uuid.uuid4(), uuid.uuid4()
NOW = datetime(2026, 12, 1, tzinfo=UTC)
SEARCH = (
    "SELECT content FROM retrieval.search_chunks(:org, :groups, :q, CAST(:dense AS vector), :as_of)"
)


def vec(hot: int) -> str:
    return "[" + ",".join("1" if i == hot else "0" for i in range(1024)) + "]"


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        yield connection
        transaction.rollback()


def add_chunk(  # noqa: PLR0913 - test data builder
    conn: Connection,
    content: str,
    audience: list[str],
    *,
    org: uuid.UUID = ORG,
    status: str = "effective",
    valid: str = "[2026-01-01,)",
    hot: int = 0,
    title: str = "t",
) -> uuid.UUID:
    """Adds one chunk in its own collection, document and version; returns the document id."""
    ids = {k: uuid.uuid4() for k in ("col", "doc", "ver", "chunk")}
    conn.execute(
        text("INSERT INTO knowledge.collection VALUES (:col, :o, :n, 'ORG')"),
        {**ids, "o": org, "n": f"c-{ids['col']}"},
    )
    conn.execute(
        text(
            "INSERT INTO knowledge.document (id, org_id, collection_id, title) "
            "VALUES (:doc, :o, :col, :t)"
        ),
        {**ids, "o": org, "t": title},
    )
    conn.execute(
        text(
            "INSERT INTO knowledge.document_version (id, org_id, document_id, version_no,"
            " status, valid) VALUES (:ver, :o, :doc, 1, :s, :v)"
        ),
        {**ids, "o": org, "s": status, "v": valid},
    )
    conn.execute(
        text(
            "INSERT INTO knowledge.chunk (id, org_id, document_version_id, ordinal, "
            "audience, status, valid, content, embedding) VALUES (:chunk, :o, :ver, 0, "
            ":a, :s, :v, :c, CAST(:e AS vector))"
        ),
        {**ids, "o": org, "a": audience, "s": status, "v": valid, "c": content, "e": vec(hot)},
    )
    return ids["doc"]


def search(
    conn: Connection,
    groups: list[str],
    *,
    as_of: datetime = NOW,
) -> list[str]:
    conn.execute(text("SET LOCAL ROLE utinix_api"))
    params = {"org": ORG, "groups": groups, "q": "leave rules", "dense": vec(0), "as_of": as_of}
    rows = conn.execute(text(SEARCH), params).scalars().all()
    conn.execute(text("RESET ROLE"))
    return list(rows)


@pytest.fixture
def corpus(conn: Connection) -> Connection:
    add_chunk(conn, "hr leave rules", ["HR-CO"])
    add_chunk(conn, "vigilance leave rules", ["VIG"])
    add_chunk(conn, "other org leave rules", ["HR-CO"], org=OTHER_ORG)
    add_chunk(conn, "old leave rules", ["HR-CO"], valid="[2026-01-01,2026-07-01)")
    add_chunk(conn, "draft leave rules", ["HR-CO"], status="draft")
    return conn


def test_api_sees_only_its_groups_current_effective_chunks(corpus: Connection) -> None:
    assert search(corpus, ["HR-CO"]) == ["hr leave rules"]


def test_as_of_selects_the_version_in_force(corpus: Connection) -> None:
    march = datetime(2026, 3, 1, tzinfo=UTC)
    assert sorted(search(corpus, ["HR-CO"], as_of=march)) == ["hr leave rules", "old leave rules"]


@pytest.mark.parametrize("groups", [[], ["NO-SUCH-GROUP"], [""], ["HR-CO,VIG"]])
def test_bad_or_unknown_groups_return_nothing(corpus: Connection, groups: list[str]) -> None:
    assert search(corpus, groups) == []


def test_dense_only_hits_are_returned_and_both_leg_hits_rank_first(conn: Connection) -> None:
    add_chunk(conn, "pension scheme", ["HR-CO"], hot=0)  # dense match only
    add_chunk(conn, "leave rules", ["HR-CO"], hot=0)  # lexical and dense
    assert search(conn, ["HR-CO"]) == ["leave rules", "pension scheme"]


def test_api_role_cannot_read_chunk_tables(conn: Connection) -> None:
    conn.execute(text("SET LOCAL ROLE utinix_api"))
    with pytest.raises(DBAPIError, match="permission denied"):
        conn.execute(text("SELECT count(*) FROM knowledge.chunk"))


def test_worker_role_cannot_use_the_user_door(conn: Connection) -> None:
    conn.execute(text("SET LOCAL ROLE utinix_worker"))
    with pytest.raises(DBAPIError, match="permission denied"):
        conn.execute(
            text(SEARCH), {"org": ORG, "groups": ["HR-CO"], "q": "x", "dense": vec(0), "as_of": NOW}
        )


def test_rls_backstop_hides_rows_if_select_is_granted_by_mistake(corpus: Connection) -> None:
    corpus.execute(text("GRANT USAGE ON SCHEMA knowledge TO utinix_api"))
    corpus.execute(text("GRANT SELECT ON knowledge.chunk TO utinix_api"))
    corpus.execute(text("SET LOCAL ROLE utinix_api"))
    assert corpus.execute(text("SELECT count(*) FROM knowledge.chunk")).scalar_one() == 0


def test_worker_sees_only_its_org(corpus: Connection) -> None:
    corpus.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(OTHER_ORG)})
    corpus.execute(text("SET LOCAL ROLE utinix_worker"))
    contents = corpus.execute(text("SELECT content FROM knowledge.chunk")).scalars().all()
    assert contents == ["other org leave rules"]


def test_search_chunks_returns_page_and_breadcrumb(conn: Connection) -> None:
    add_chunk(conn, "leave rules", ["HR-CO"])
    conn.execute(
        text(
            "UPDATE knowledge.chunk SET page_start = 7, page_end = 8, breadcrumb = :b "
            "WHERE content = 'leave rules'"
        ),
        {"b": ["Policy", "3 Leave"]},
    )
    add_chunk(conn, "leave rules plain", ["HR-CO"])
    conn.execute(text("SET LOCAL ROLE utinix_api"))
    params = {"org": ORG, "groups": ["HR-CO"], "q": "leave rules", "dense": vec(0), "as_of": NOW}
    rows = conn.execute(
        text(
            "SELECT content, page_start, page_end, breadcrumb FROM retrieval.search_chunks("
            ":org, :groups, :q, CAST(:dense AS vector), :as_of)"
        ),
        params,
    ).all()
    conn.execute(text("RESET ROLE"))
    assert {r.content: (r.page_start, r.page_end, list(r.breadcrumb)) for r in rows} == {
        "leave rules": (7, 8, ["Policy", "3 Leave"]),
        "leave rules plain": (None, None, []),
    }


@pytest.mark.parametrize(
    "assignment",
    [
        "page_start = 0",
        "page_start = 3, page_end = 2",
        "breadcrumb = ARRAY['a', NULL]",
        "breadcrumb = array_fill('a'::text, ARRAY[17])",
        "breadcrumb = ARRAY[repeat('x', 501)]",
    ],
)
def test_the_table_rejects_bad_pages_and_breadcrumbs(conn: Connection, assignment: str) -> None:
    add_chunk(conn, "leave rules", ["HR-CO"])
    with pytest.raises(DBAPIError, match="check"):
        conn.execute(text(f"UPDATE knowledge.chunk SET {assignment}"))  # noqa: S608 - constants


def test_section_path_is_gone(conn: Connection) -> None:
    columns = conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'knowledge' AND table_name = 'chunk'"
        )
    ).scalars()
    assert "section_path" not in set(columns)


def test_search_chunks_names_each_chunks_document(conn: Connection) -> None:
    """0029: each result carries its document's id and title, so an answer can cite it; a
    chunk outside the caller's groups or organisation brings no title with it."""
    leave = add_chunk(conn, "leave rules", ["HR-CO"], title="Leave Rules 2026")
    add_chunk(conn, "leave rules for field staff", ["FIELD"], title="Field Leave Annex")
    add_chunk(conn, "leave rules other org", ["HR-CO"], org=OTHER_ORG, title="Other Org Rules")
    conn.execute(text("SET LOCAL ROLE utinix_api"))
    params = {"org": ORG, "groups": ["HR-CO"], "q": "leave rules", "dense": vec(0), "as_of": NOW}
    rows = conn.execute(
        text(
            "SELECT content, document_id, title FROM retrieval.search_chunks("
            ":org, :groups, :q, CAST(:dense AS vector), :as_of)"
        ),
        params,
    ).all()
    conn.execute(text("RESET ROLE"))
    assert [(r.content, r.document_id, r.title) for r in rows] == [
        ("leave rules", leave, "Leave Rules 2026")
    ]
