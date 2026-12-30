"""The lexical leg splits words in every scheduled language and English (ADR 0034, #612).

One sentence per language is indexed as a chunk and must be found through
`retrieval.search_chunks()` by one of its words, with the dense leg off so only the lexical leg
can answer. Sentence marks (danda, Urdu full stop, Ol Chiki and Meetei Mayek stops) must separate
words too, also in a `C`-locale database, where Postgres's parser would otherwise glue them.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import Connection, Engine, create_engine, text

pytestmark = pytest.mark.integration

ORG = uuid.uuid4()
NOW = datetime(2026, 12, 1, tzinfo=UTC)
GROUP = "ALL-STAFF"
SEARCH = (
    "SELECT content FROM retrieval.search_chunks(:org, :groups, :q, CAST(NULL AS vector), :as_of)"
)

# (language, sentence, a word to search by): the 22 languages of the Eighth Schedule and English.
SENTENCES = [
    ("english", "Pay the electricity bill", "Pay"),
    ("assamese", "বিদ্যুতৰ বিল পৰিশোধ কৰক", "বিদ্যুতৰ"),
    ("bengali", "বিদ্যুতের বিল পরিশোধ করুন", "বিদ্যুতের"),
    ("bodo", "बिजुलिनि बिल होनाय", "बिजुलिनि"),
    ("dogri", "बिजली दा बिल भरो", "बिजली"),
    ("gujarati", "વીજળીનું બિલ ભરો", "વીજળીનું"),
    ("hindi", "बिजली का बिल भरें", "बिजली"),
    ("kannada", "ವಿದ್ಯುತ್ ಬಿಲ್ ಪಾವತಿಸಿ", "ವಿದ್ಯುತ್"),
    ("kashmiri", "بجلی ہُند بِل", "بجلی"),
    ("konkani", "वीज बील भरात", "वीज"),
    ("maithili", "बिजलीक बिल भरू", "बिजलीक"),
    ("malayalam", "വൈദ്യുതി ബിൽ അടയ്ക്കുക", "വൈദ്യുതി"),
    ("manipuri", "ꯃꯩꯇꯩ ꯂꯣꯟ", "ꯃꯩꯇꯩ"),
    ("marathi", "वीज बिल भरा", "वीज"),
    ("nepali", "बिजुली बिल तिर्नुहोस्", "बिजुली"),
    ("odia", "ବିଦ୍ୟୁତ ବିଲ ଦିଅନ୍ତୁ", "ବିଦ୍ୟୁତ"),
    ("punjabi", "ਬਿਜਲੀ ਦਾ ਬਿੱਲ ਭਰੋ", "ਬਿਜਲੀ"),
    ("sanskrit", "विद्युत् देयकं ददातु", "विद्युत्"),
    ("santali", "ᱥᱟᱱᱛᱟᱲᱤ ᱯᱟᱹᱨᱥᱤ", "ᱥᱟᱱᱛᱟᱲᱤ"),
    ("sindhi", "بجلي جو بل ڀريو", "بجلي"),
    ("tamil", "மின்சார கட்டணம் செலுத்துங்கள்", "மின்சார"),
    ("telugu", "విద్యుత్ బిల్లు చెల్లించండి", "విద్యుత్"),
    ("urdu", "بجلی کا بل ادا کریں", "بجلی"),
]

# Words joined by a mark with no space: (text, words each must be found by).
MARKS = [
    ("बिल\u0964धन्यवाद", ["बिल", "धन्यवाद"]),  # danda U+0964
    ("बिल\u0965धन्यवाद", ["बिल", "धन्यवाद"]),  # double danda U+0965
    ("بل\u06d4شکریہ", ["بل", "شکریہ"]),  # Urdu full stop U+06D4
    ("بل\u060cشکریہ", ["بل", "شکریہ"]),  # Arabic comma U+060C
    ("ᱥᱟᱱᱛᱟᱲᱤ\u1c7eᱯᱟᱹᱨᱥᱤ", ["ᱥᱟᱱᱛᱟᱲᱤ", "ᱯᱟᱹᱨᱥᱤ"]),  # Ol Chiki mucaad U+1C7E
    ("ꯃꯩꯇꯩ\uabebꯂꯣꯟ", ["ꯃꯩꯇꯩ", "ꯂꯣꯟ"]),  # Meetei Mayek cheikhei U+ABEB
    ("bill\u00a0paid", ["bill", "paid"]),  # no-break space
    ("bill\u2014paid", ["bill", "paid"]),  # em dash
]


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        yield connection
        transaction.rollback()


def add_chunk(conn: Connection, content: str) -> None:
    ids = {k: uuid.uuid4() for k in ("col", "doc", "ver", "chunk")}
    conn.execute(
        text("INSERT INTO knowledge.collection VALUES (:col, :o, :n, 'ORG')"),
        {**ids, "o": ORG, "n": f"c-{ids['col']}"},
    )
    conn.execute(
        text(
            "INSERT INTO knowledge.document (id, org_id, collection_id, title) "
            "VALUES (:doc, :o, :col, 't')"
        ),
        {**ids, "o": ORG},
    )
    conn.execute(
        text(
            "INSERT INTO knowledge.document_version (id, org_id, document_id, version_no,"
            " status, valid) VALUES (:ver, :o, :doc, 1, 'effective', '[2026-01-01,)')"
        ),
        {**ids, "o": ORG},
    )
    conn.execute(
        text(
            "INSERT INTO knowledge.chunk (id, org_id, document_version_id, ordinal, audience,"
            " status, valid, content) VALUES (:chunk, :o, :ver, 0, :a, 'effective',"
            " '[2026-01-01,)', :c)"
        ),
        {**ids, "o": ORG, "a": [GROUP], "c": content},
    )


def lexical_search(conn: Connection, query: str) -> list[str]:
    conn.execute(text("SET LOCAL ROLE utinix_api"))
    params = {"org": ORG, "groups": [GROUP], "q": query, "as_of": NOW}
    rows = conn.execute(text(SEARCH), params).scalars().all()
    conn.execute(text("RESET ROLE"))
    return list(rows)


@pytest.mark.parametrize(("language", "sentence", "word"), SENTENCES, ids=[s[0] for s in SENTENCES])
def test_each_scheduled_language_is_found_by_one_of_its_words(
    conn: Connection, language: str, sentence: str, word: str
) -> None:
    add_chunk(conn, sentence)
    add_chunk(conn, "an unrelated passage about pensions")
    assert lexical_search(conn, word) == [sentence], language


def test_all_23_languages_are_covered() -> None:
    assert len({s[0] for s in SENTENCES}) == 23


@pytest.mark.parametrize(("joined", "words"), MARKS, ids=[m[0] for m in MARKS])
def test_sentence_marks_separate_words(conn: Connection, joined: str, words: list[str]) -> None:
    add_chunk(conn, joined)
    for word in words:
        assert lexical_search(conn, word) == [joined], word


def test_a_query_ending_in_a_danda_still_matches(conn: Connection) -> None:
    add_chunk(conn, "बिजली का बिल भरें")
    assert lexical_search(conn, "बिल\u0964") == ["बिजली का बिल भरें"]


def test_zero_width_joiners_stay_inside_a_word(conn: Connection) -> None:
    word = "ന\u200dമ"  # ZWJ inside a Malayalam word must not split it
    assert conn.execute(text("SELECT knowledge.lexical_text(:w)"), {"w": word}).scalar_one() == word


def test_marks_split_words_in_a_c_locale_database_too(migrated_engine: Engine) -> None:
    """The bug this guards: with LC_CTYPE C, Postgres treats every non-ASCII mark as a letter."""
    with migrated_engine.connect() as conn:
        definition = conn.execute(
            text("SELECT pg_get_functiondef('knowledge.lexical_text(text)'::regprocedure)")
        ).scalar_one()
    admin = create_engine(migrated_engine.url, isolation_level="AUTOCOMMIT")
    name = f"c_locale_{uuid.uuid4().hex[:8]}"
    with admin.connect() as conn:
        conn.execute(
            text(
                f"CREATE DATABASE {name} TEMPLATE template0 ENCODING 'UTF8' "
                "LC_CTYPE 'C' LC_COLLATE 'C'"
            )
        )
    c_db = create_engine(migrated_engine.url.set(database=name))
    try:
        with c_db.begin() as conn:
            conn.execute(text("CREATE SCHEMA knowledge"))
            conn.execute(text(definition))
            raw, fixed = conn.execute(
                text(
                    "SELECT to_tsvector('simple', :t)::text, "
                    "to_tsvector('simple', knowledge.lexical_text(:t))::text"
                ),
                {"t": "बिल\u0964धन्यवाद"},
            ).one()
        assert raw == "'बिल\u0964धन्यवाद':1"  # glued without the fix
        assert fixed == "'धन्यवाद':2 'बिल':1"
    finally:
        c_db.dispose()
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE {name}"))
        admin.dispose()
