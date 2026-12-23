"""Lexical leg ORs the question's lexemes, with a per-term cap and a wider HNSW search (KN-06)

`retrieval.search_chunks()` matched the lexical leg with `plainto_tsquery('simple', ...)`, which
ANDs every word of the question. A natural question ("What does clause 3.2.1 say about the
deposit?") has words no chunk contains together, so the leg returned nothing and only the dense
leg answered. Now:

- Postgres itself tokenizes the question with the same parser and config as `content_tsv`
  (`'simple'`, so Indic words keep their vowel signs, and 2.50 or 3.2.1 stay one lexeme). Stopwords
  and single letters drop out (single digits stay), at most 32 lexemes are kept, and the question is
  cut at 2000 characters.
- Each lexeme becomes its own quoted tsquery (quotes and backslashes doubled), so nothing in the
  question can reach tsquery syntax. Their OR ranks the matches with `ts_rank`; no lexeme means no
  lexical leg, never an error.
- Each lexeme contributes at most 2000 matching chunks through the GIN index, so `ts_rank` sees a
  bounded set and a common word ("consumer") cannot crowd out the matches of a rare one (a clause
  number). Every filter (org, audience, status, validity) sits inside that per-term scan: the cap
  counts only chunks the caller may see (I-5).
- `hnsw.ef_search = 200` for the dense leg, so a small audience inside a large table is not starved
  by the filter. 0020 already sets `hnsw.iterative_scan = strict_order`.

The fusion, the result columns, the signature and the fail-closed checks are unchanged. Only the
function changes, no table. It is dropped and re-created with its owner and grants re-applied,
exactly as 0020 does.
"""

from __future__ import annotations

from alembic import op

revision: str = "0021_lexical_or_terms"
down_revision: str | None = "0020_chunk_page_breadcrumb"

SIGNATURE = "retrieval.search_chunks(uuid, text[], text, vector, timestamptz, integer)"

# Question words carry no evidence; 'simple' has no stopword list, so they are dropped here.
_STOPWORDS = (  # noqa: SIM905 - one readable block, split once
    "a an and are as at be been by can could did do does for from had has have how i if in into "
    "is it its me my no not of on or our shall should so than that the their them then there "
    "these they this those to was we were what when where which who whom why will with would "
    "you your "
    "का की के है हैं में को से क्या और या"
).split()
_STOP_SQL = "ARRAY[" + ", ".join(f"'{word}'" for word in _STOPWORDS) + "]::text[]"

_HEAD = """
CREATE FUNCTION retrieval.search_chunks(
    p_org uuid, p_groups text[], p_query text, p_dense vector(1024), p_as_of timestamptz,
    p_k integer DEFAULT 20
) RETURNS TABLE (
    chunk_id uuid, document_version_id uuid, clause_id uuid, content text,
    score double precision, page_start integer, page_end integer, breadcrumb text[]
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
SET hnsw.iterative_scan = strict_order
{extra_set}AS $fn$
#variable_conflict use_column
DECLARE
    depth integer := p_k * 5;  -- candidates per leg before fusion
BEGIN
    -- Fail closed on anything malformed: no rows, never an unfiltered read.
    IF p_org IS NULL OR p_as_of IS NULL OR p_k IS NULL OR p_k NOT BETWEEN 1 AND 100
       OR coalesce(cardinality(p_groups), 0) = 0
       OR EXISTS (SELECT 1 FROM unnest(p_groups) g WHERE g IS NULL OR g = '' OR strpos(g, ',') > 0)
    THEN
        RETURN;
    END IF;
    -- RLS backstop sees the same scope (transaction-local, never session-wide).
    PERFORM set_config('app.org_id', p_org::text, true);
    PERFORM set_config('app.user_groups', array_to_string(p_groups, ','), true);

    RETURN QUERY
    WITH {lexical}, dense AS (
        SELECT c.id, row_number() OVER (ORDER BY c.embedding <=> p_dense, c.id) AS rnk
        FROM knowledge.chunk c
        WHERE c.org_id = p_org AND c.audience && p_groups
          AND c.status = 'effective' AND c.valid @> p_as_of
          AND c.embedding IS NOT NULL AND p_dense IS NOT NULL
        ORDER BY c.embedding <=> p_dense, c.id
        LIMIT depth
    ), fused AS (
        SELECT u.id, sum(1.0 / (60 + u.rnk)) AS rrf
        FROM (SELECT * FROM lexical UNION ALL SELECT * FROM dense) u
        GROUP BY u.id
    )
    SELECT c.id, c.document_version_id, c.clause_id, c.content, f.rrf::double precision,
           c.page_start, c.page_end, c.breadcrumb
    FROM fused f JOIN knowledge.chunk c ON c.id = f.id
    ORDER BY f.rrf DESC, c.id
    LIMIT p_k;
END
$fn$;
"""

# 0020's lexical leg: every word ANDed.
_AND_LEXICAL = """lexical AS (
        SELECT c.id, row_number() OVER (ORDER BY ts_rank_cd(c.content_tsv, q) DESC, c.id) AS rnk
        FROM knowledge.chunk c, plainto_tsquery('simple', coalesce(p_query, '')) q
        WHERE c.org_id = p_org AND c.audience && p_groups
          AND c.status = 'effective' AND c.valid @> p_as_of
          AND c.content_tsv @@ q
        ORDER BY ts_rank_cd(c.content_tsv, q) DESC, c.id
        LIMIT depth
    )"""

# This migration's lexical leg: the question's lexemes ORed, at most 2000 matches per lexeme.
_OR_LEXICAL = f"""terms AS (
        SELECT t.lexeme FROM unnest(to_tsvector('simple', left(coalesce(p_query, ''), 2000))) t
        WHERE t.lexeme <> ALL({_STOP_SQL})
          AND (char_length(t.lexeme) > 1 OR t.lexeme ~ '^[0-9]+$')
        ORDER BY t.positions[1], t.lexeme
        LIMIT 32
    ), quoted AS (
        SELECT ('''' || replace(replace(lexeme, chr(92), chr(92) || chr(92)), '''', '''''')
                || '''')::tsquery AS tsq
        FROM terms
    ), query AS (
        SELECT string_agg(tsq::text, ' | ')::tsquery AS tsq FROM quoted
    ), matched AS (
        SELECT DISTINCT m.id
        FROM quoted t CROSS JOIN LATERAL (
            SELECT c.id
            FROM knowledge.chunk c
            WHERE c.org_id = p_org AND c.audience && p_groups
              AND c.status = 'effective' AND c.valid @> p_as_of
              AND c.content_tsv @@ t.tsq
            LIMIT 2000
        ) m
    ), lexical AS (
        SELECT c.id, row_number() OVER (
                   ORDER BY ts_rank(c.content_tsv, (SELECT q.tsq FROM query q)) DESC, c.id
               ) AS rnk
        FROM matched m JOIN knowledge.chunk c ON c.id = m.id
        ORDER BY rnk
        LIMIT depth
    )"""  # noqa: S608 - the only interpolation is the constant stopword array

NEW_SEARCH = _HEAD.format(extra_set="SET hnsw.ef_search = 200\n", lexical=_OR_LEXICAL)
OLD_SEARCH = _HEAD.format(extra_set="", lexical=_AND_LEXICAL)


def _recreate(sql: str) -> None:
    op.execute(f"DROP FUNCTION {SIGNATURE}")
    op.execute(sql)
    op.execute(f"ALTER FUNCTION {SIGNATURE} OWNER TO utinix_retrieval_owner")
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO utinix_api")


def upgrade() -> None:
    _recreate(NEW_SEARCH)


def downgrade() -> None:
    _recreate(OLD_SEARCH)
