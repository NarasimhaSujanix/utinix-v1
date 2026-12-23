"""KN-06 on a real Postgres: the lexical leg of `retrieval.search_chunks()` (migration 0021).

The question's lexemes are ORed (tokenized by Postgres with the chunks' own 'simple' config), each
lexeme is capped on its own, and the two legs fuse by reciprocal rank. Lexical-only tests pass a
NULL dense vector, so the dense leg is skipped and only the words decide the order.
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime

import pytest
from sqlalchemy import Connection, Engine, text

pytestmark = pytest.mark.integration

DIM = 1024
NOW = datetime(2026, 12, 1, tzinfo=UTC)
SEARCH = (
    "SELECT content, score FROM retrieval.search_chunks("
    ":org, :groups, :q, CAST(:dense AS vector), :as_of, :k)"
)
# Cap per lexeme, as in migration 0021: more matches than this and the overflow is not ranked.
TERM_CAP = 2000


def axis(hot: int) -> str:
    return "[" + ",".join("1" if i == hot else "0" for i in range(DIM)) + "]"


def unit(hot: int, cosine: float) -> str:
    """A unit vector whose cosine to `axis(1)` is `cosine`; `hot` only keeps the others apart."""
    rest = math.sqrt(max(0.0, 1.0 - cosine * cosine))
    values = [0.0] * DIM
    values[1] += cosine
    values[hot] += rest
    return "[" + ",".join(f"{v:.6f}" for v in values) + "]"


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        yield connection
        transaction.rollback()


def put(
    conn: Connection,
    org: uuid.UUID,
    contents: Sequence[str | tuple[str, str]],
    *,
    audience: Sequence[str] = ("HR-CO",),
) -> None:
    """One document with one effective chunk per entry: a text, or a (text, embedding) pair."""
    ids = {k: uuid.uuid4() for k in ("col", "doc", "ver")}
    conn.execute(
        text("INSERT INTO knowledge.collection VALUES (:col, :o, :n, 'ORG')"),
        {**ids, "o": org, "n": f"c-{ids['col']}"},
    )
    conn.execute(
        text(
            "INSERT INTO knowledge.document (id, org_id, collection_id, title) "
            "VALUES (:doc, :o, :col, 't')"
        ),
        {**ids, "o": org},
    )
    conn.execute(
        text(
            "INSERT INTO knowledge.document_version (id, org_id, document_id, version_no,"
            " status, valid) VALUES (:ver, :o, :doc, 1, 'effective', '[2026-01-01,)')"
        ),
        {**ids, "o": org},
    )
    for ordinal, entry in enumerate(contents):
        content, embedding = (entry, None) if isinstance(entry, str) else entry
        conn.execute(
            text(
                "INSERT INTO knowledge.chunk (id, org_id, document_version_id, ordinal, "
                "audience, status, valid, content, embedding) VALUES (:id, :o, :ver, :ord, "
                ":a, 'effective', '[2026-01-01,)', :c, CAST(:e AS vector))"
            ),
            {
                "id": uuid.uuid4(),
                "o": org,
                "ver": ids["ver"],
                "ord": ordinal,
                "a": list(audience),
                "c": content,
                "e": embedding,
            },
        )


def search(  # noqa: PLR0913 - mirrors the function's arguments
    conn: Connection,
    org: uuid.UUID,
    question: str,
    *,
    groups: Sequence[str] = ("HR-CO",),
    dense: str | None = None,
    k: int = 20,
) -> list[tuple[str, float]]:
    conn.execute(text("SET LOCAL ROLE utinix_api"))
    params = {
        "org": org,
        "groups": list(groups),
        "q": question,
        "dense": dense,
        "as_of": NOW,
        "k": k,
    }
    rows = conn.execute(text(SEARCH), params).all()
    conn.execute(text("RESET ROLE"))
    return [(row.content, row.score) for row in rows]


def contents(hits: list[tuple[str, float]]) -> list[str]:
    return [content for content, _ in hits]


INDIC = {
    "hi": "बिजली का बिल हर दो महीने में आता है।",
    "te": "విద్యుత్ బిల్లు ప్రతి నెల వినియోగదారునికి పంపబడుతుంది.",
    "kn": "ಕನ್ನಡ ವಿದ್ಯುತ್ ಸರಬರಾಜು ನಿಗಮದ ಸೂಚನೆ ಇಲ್ಲಿದೆ.",
    "clause": "Clause 3.2.1 sets the security deposit at two months of average billing.",
    "decimal": "The energy charge is 2.50 per kWh for the first slab.",
    "noise1": "Planned outages are notified two days in advance by text message.",
    "noise2": "Rooftop solar net metering applies to installations up to 500 kW.",
    "noise3": "Clause 3 of the regulation sets out the procedure for 2 slabs and 50 units.",
}


def test_lexical_leg_matches_indic_words_decimals_and_clause_numbers(conn: Connection) -> None:
    org = uuid.uuid4()
    put(conn, org, list(INDIC.values()))
    cases = {
        "बिजली का बिल कब आता है": INDIC["hi"],
        "విద్యుత్ బిల్లు": INDIC["te"],
        "ಕನ್ನಡ ವಿದ್ಯುತ್": INDIC["kn"],
        "What does clause 3.2.1 say?": INDIC["clause"],
        "Which slab costs 2.50?": INDIC["decimal"],
    }
    for question, expected in cases.items():
        hits = contents(search(conn, org, question, k=3))
        assert hits, question
        assert hits[0] == expected, (question, hits)
    # Only stopwords and single letters: no lexeme, so no lexical leg and no rows (never an error).
    assert search(conn, org, "what is the?") == []


@pytest.mark.parametrize(
    "question",
    [
        "rate & slab | !meter :* (bill) <-> o'brien",
        "a\\b 'quoted' \"double\" :*A",
        "'",
        "\\",
        "",
        "  ",
        "what is the?",
        "x" * 5000,
        "ಕ" * 3000,
        "meter " * 800,
    ],
)
def test_hostile_or_empty_questions_never_reach_tsquery_syntax(
    conn: Connection, question: str
) -> None:
    org = uuid.uuid4()
    put(conn, org, [("meter bill slab rate", axis(3))])
    hits = search(conn, org, question, dense=axis(3))
    assert contents(hits) == ["meter bill slab rate"]


def test_text_search_config_is_simple_on_both_sides(conn: Connection) -> None:
    stored = conn.execute(
        text(
            "SELECT pg_get_expr(d.adbin, d.adrelid) FROM pg_attrdef d JOIN pg_attribute a "
            "ON a.attrelid = d.adrelid AND a.attnum = d.adnum "
            "WHERE d.adrelid = 'knowledge.chunk'::regclass AND a.attname = 'content_tsv'"
        )
    ).scalar_one()
    function = conn.execute(
        text(
            "SELECT pg_get_functiondef(p.oid) FROM pg_proc p "
            "WHERE p.oid = 'retrieval.search_chunks(uuid, text[], text, vector, timestamptz,"
            " integer)'::regprocedure"
        )
    ).scalar_one()
    assert "'simple'::regconfig" in stored
    assert "to_tsvector('simple'" in function
    assert "plainto_tsquery" not in function  # the old AND leg is gone


def test_search_never_leaks_another_org_or_group(conn: Connection) -> None:
    mine, other_org = uuid.uuid4(), uuid.uuid4()
    body = "Security deposit refund rules for domestic connections."
    put(conn, mine, [(body + " mine", axis(5))])
    put(conn, other_org, [(body + " other org", axis(6))])
    put(conn, mine, [(body + " other group", axis(7))], audience=("VIG",))
    put(conn, mine, [("unrelated words entirely", axis(8))], audience=("VIG",))
    lexical_only = search(conn, mine, "security deposit refund")
    dense_only = search(conn, mine, "zzqx", dense=axis(6))  # the other org's exact vector
    dense_group = search(conn, mine, "zzqx", dense=axis(7))  # the other group's exact vector
    for hits in (lexical_only, dense_only, dense_group):
        assert set(contents(hits)) <= {body + " mine"}, contents(hits)
    assert contents(lexical_only) == [body + " mine"]


def test_rrf_sums_the_two_legs(conn: Connection) -> None:
    """X is dense top-1, Y lexical top-1, Z second in both: only a SUM puts Z first."""
    org = uuid.uuid4()
    chunks: list[tuple[str, str]] = [
        ("plain words nothing to see", unit(1, 1.0)),  # X: the query vector itself
        ("tariff note", unit(2, 0.99)),  # Z: dense 2nd, lexical 2nd
    ]
    chunks += [(f"filler paragraph number {i}", unit(3 + i, 0.9 - 0.05 * i)) for i in range(8)]
    chunks += [("tariff surcharge tariff surcharge schedule", unit(20, 0.05))]  # Y
    put(conn, org, chunks)
    hits = search(conn, org, "tariff surcharge", dense=unit(1, 1.0), k=3)
    assert hits[0][0] == "tariff note", contents(hits)
    assert hits[0][1] == pytest.approx(2 / 62)


def test_lexical_leg_orders_by_ts_rank_descending(conn: Connection) -> None:
    """With no dense vector the order comes from the lexical leg alone."""
    org = uuid.uuid4()
    put(
        conn,
        org,
        [
            "meter",  # weak: one of the two words
            "meter testing fee meter testing fee",  # strong: both, repeated
            "unrelated paragraph",
        ],
    )
    hits = contents(search(conn, org, "meter testing"))
    assert hits == ["meter testing fee meter testing fee", "meter"]


def test_a_common_term_never_crowds_out_a_rare_one(conn: Connection) -> None:
    """ts_rank sees at most TERM_CAP matches PER TERM: a rare clause number stays a candidate
    however many chunks the common word matches."""
    org = uuid.uuid4()
    put(conn, org, ["consumer clause 9.9.9 applies"])
    version = conn.execute(
        text("SELECT document_version_id FROM knowledge.chunk WHERE org_id = :o"), {"o": org}
    ).scalar_one()
    conn.execute(
        text(
            "INSERT INTO knowledge.chunk (id, org_id, document_version_id, ordinal, audience, "
            "status, valid, content) SELECT gen_random_uuid(), :o, :v, n, ARRAY['HR-CO'], "
            "'effective', '[2026-01-01,)', 'consumer notice ' || n FROM generate_series(1, :n) n"
        ),
        {"o": org, "v": version, "n": TERM_CAP + 5},
    )
    hits = contents(search(conn, org, "consumer 9.9.9", k=100))
    assert hits[0] == "consumer clause 9.9.9 applies"
    assert len(hits) == 100


NOTICES = [
    "A domestic connection needs a security deposit of two months of average billing.",
    "A consumer may ask for the meter to be tested on payment.",
    "Net metering applies to rooftop solar up to 500 kW.",
    "Planned outages are notified two days in advance.",
    "Supply is restored within six hours of payment.",
    "Bills are issued every two months for domestic users.",
    "Complaints are resolved within seven working days.",
    "Farm pump sets are supplied free of charge.",
]


def test_search_answers_natural_questions_deterministically(conn: Connection) -> None:
    org = uuid.uuid4()
    put(conn, org, NOTICES)
    cases = {
        "What is the security deposit for a domestic connection?": "security deposit",
        "How soon is supply restored after I pay?": "restored within six hours",
        "Can I get my meter tested?": "meter to be tested",
        "Is there net metering for rooftop solar?": "Net metering",
    }
    for question, expected in cases.items():
        hits = search(conn, org, question, k=3)
        assert hits, question
        assert expected in hits[0][0], (question, contents(hits))
        assert search(conn, org, question, k=3) == hits, "same order every time"
