"""conversation.attachment_chunk: what Lens read from a chat file (the Lens file flow)

With ``UTINIX_FILE_FLOW=lens`` a file a user attaches to one of their chats is read by Lens
(the Chat lane) and its masked chunks land here, so the next answer in that chat can quote it.
With ``UTINIX_FILE_FLOW=normal`` nothing writes this table: files are only stored and scanned.

Who may do what, in SQL (I-5):

- ``utinix_api`` reads only its own rows (same owner rule as ``conversation.attachment``),
  through ``conversation.search_attachment_chunks``, which runs as the caller (SECURITY
  INVOKER), so row-level security filters every row it returns.
- ``utinix_worker`` never touches the table. It claims, stores, releases and reaps through
  SECURITY DEFINER functions owned by ``utinix_attachment_owner`` (0020's NOLOGIN owner). Each
  checks the claim, so a stolen worker credential can neither read chunks nor write into an
  attachment it does not hold. A claim names no file and no user: the worker never sees a
  filename (I-6).
- A file whose scan has no verdict yet is never claimed; a blocked one is claimed only to be
  quarantined (the worker's object store refuses its bytes).

Removing a file or a chat is a soft delete, so ``ON DELETE CASCADE`` alone would keep the text
and the embeddings. Two triggers drop them in the same transaction: a removed file loses its
chunks, and a removed chat removes its files. A worker still reading such a file can no longer
store anything: ``store_attachment_chunks`` checks ``deleted_at`` under a row lock.
"""

from __future__ import annotations

from alembic import op

revision: str = "0027_chat_file_chunks"
down_revision: str | None = "0026_lexical_word_marks"
branch_labels: str | None = None
depends_on: str | None = None

FN_OWNER = "utinix_attachment_owner"
EMBEDDING_DIM = 1024  # bge-m3, as knowledge.chunk (0001)
MAX_CHUNKS = 2000  # one file; Lens's Chat lane caps a file at 50 pages
MAX_CONTENT = 20000  # characters per chunk, well above Lens's chunk size

TABLE = f"""
CREATE TABLE conversation.attachment_chunk (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    user_id uuid NOT NULL,
    chat_id uuid NOT NULL REFERENCES conversation.chat (id) ON DELETE CASCADE,
    attachment_id uuid NOT NULL REFERENCES conversation.attachment (id) ON DELETE CASCADE,
    ordinal integer NOT NULL CHECK (ordinal >= 0),
    content text NOT NULL CHECK (length(content) BETWEEN 1 AND {MAX_CONTENT}),
    breadcrumb text[] NOT NULL DEFAULT '{{}}'
        CHECK (array_position(breadcrumb, NULL) IS NULL AND cardinality(breadcrumb) <= 16
               AND length(array_to_string(breadcrumb, '')) <= 500),
    page integer CHECK (page IS NULL OR page >= 1),
    embedding vector({EMBEDDING_DIM}) NOT NULL,
    content_tsv tsvector GENERATED ALWAYS AS (
        to_tsvector('simple', knowledge.lexical_text(content))
    ) STORED,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (attachment_id, ordinal)
);
CREATE INDEX attachment_chunk_in_chat ON conversation.attachment_chunk (chat_id);
CREATE INDEX attachment_chunk_lexical ON conversation.attachment_chunk USING gin (content_tsv);
ALTER TABLE conversation.attachment_chunk ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversation.attachment_chunk FORCE ROW LEVEL SECURITY;
"""

OWN = "org_id = (SELECT ops.current_org()) AND user_id = (SELECT ops.current_user_id())"

RIGHTS = f"""
GRANT SELECT ON conversation.attachment_chunk TO utinix_api;
CREATE POLICY attachment_chunk_own ON conversation.attachment_chunk FOR SELECT TO utinix_api
    USING ({OWN});
GRANT SELECT, INSERT, DELETE ON conversation.attachment_chunk TO {FN_OWNER};
CREATE POLICY attachment_chunk_worker_functions ON conversation.attachment_chunk TO {FN_OWNER}
    USING (true) WITH CHECK (true);
-- The claim reads a few more columns of the attachment and the scan verdict of its object.
GRANT SELECT (org_id, user_id, chat_id, object_id, kind, mime, created_at, locked_at)
    ON conversation.attachment TO {FN_OWNER};
GRANT USAGE ON SCHEMA storage TO {FN_OWNER};
GRANT SELECT (id, scan_status) ON storage.stored_object TO {FN_OWNER};
-- New chunk ids come from ops.uuid7(), the table's default.
GRANT USAGE ON SCHEMA ops TO {FN_OWNER};
GRANT EXECUTE ON FUNCTION ops.uuid7() TO {FN_OWNER};
CREATE POLICY object_attachment_claim ON storage.stored_object FOR SELECT TO {FN_OWNER}
    USING (true);
"""  # noqa: S608 - constant role name

WORKER_ID = "p_worker IS NULL OR p_worker !~ '^[A-Za-z0-9._:/-]{1,64}$'"

FUNCTIONS = f"""
-- The oldest pending file of one organisation whose scan has a verdict, claimed for p_worker.
-- No filename and no user: the worker needs neither (I-6).
CREATE FUNCTION conversation.claim_next_attachment(p_org uuid, p_worker text)
RETURNS TABLE (attachment_id uuid, object_id uuid, kind text, mime text,
               created_at timestamptz)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $fn$
#variable_conflict use_column
BEGIN
    IF {WORKER_ID} THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'claim_next_attachment: bad worker';
    END IF;
    IF p_org IS NULL THEN
        RETURN;
    END IF;
    RETURN QUERY
    UPDATE conversation.attachment a
       SET status = 'ingesting', locked_by = p_worker, locked_at = clock_timestamp()
     WHERE a.id = (
        SELECT n.id FROM conversation.attachment n
          JOIN storage.stored_object o ON o.id = n.object_id
         WHERE n.org_id = p_org AND n.status = 'pending' AND n.deleted_at IS NULL
           AND o.scan_status <> 'pending'
         ORDER BY n.created_at, n.id
         LIMIT 1
         FOR UPDATE OF n SKIP LOCKED)
    RETURNING a.id, a.object_id, a.kind, a.mime, a.created_at;
END
$fn$;

-- Replace the chunks of an attachment p_worker holds. False: the claim is not p_worker's.
-- p_chunks: [{{"ordinal": 0, "content": "...", "breadcrumb": ["..."], "page": 1,
--              "embedding": "[0.1, ...]"}}, ...], already masked (I-6).
CREATE FUNCTION conversation.store_attachment_chunks(p_id uuid, p_worker text, p_chunks jsonb)
RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp AS $fn$
BEGIN
    IF {WORKER_ID} THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'store_attachment_chunks: bad worker';
    END IF;
    IF jsonb_typeof(p_chunks) IS DISTINCT FROM 'array'
       OR jsonb_array_length(p_chunks) > {MAX_CHUNKS} THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'store_attachment_chunks: bad chunks';
    END IF;
    PERFORM 1 FROM conversation.attachment
     WHERE id = p_id AND status = 'ingesting' AND locked_by = p_worker AND deleted_at IS NULL
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    DELETE FROM conversation.attachment_chunk WHERE attachment_id = p_id;
    INSERT INTO conversation.attachment_chunk
        (org_id, user_id, chat_id, attachment_id, ordinal, content, breadcrumb, page, embedding)
    SELECT a.org_id, a.user_id, a.chat_id, a.id, (c->>'ordinal')::integer, c->>'content',
           coalesce(ARRAY(SELECT jsonb_array_elements_text(c->'breadcrumb')), '{{}}'),
           (c->>'page')::integer, (c->>'embedding')::vector({EMBEDDING_DIM})
      FROM conversation.attachment a, jsonb_array_elements(p_chunks) c
     WHERE a.id = p_id;
    RETURN true;
END
$fn$;

-- Give a claim back (a service the read needs is down): pending again, its chunks dropped.
CREATE FUNCTION conversation.release_attachment(p_id uuid, p_worker text)
RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $fn$
BEGIN
    IF {WORKER_ID} THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'release_attachment: bad worker';
    END IF;
    UPDATE conversation.attachment
       SET status = 'pending', locked_by = NULL, locked_at = NULL
     WHERE id = p_id AND status = 'ingesting' AND locked_by = p_worker;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    DELETE FROM conversation.attachment_chunk WHERE attachment_id = p_id;
    RETURN true;
END
$fn$;

-- Claims older than p_after (a worker that died mid-read) go back to pending.
CREATE FUNCTION conversation.reap_attachments(p_org uuid, p_after interval)
RETURNS integer LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $fn$
DECLARE
    reaped integer;
BEGIN
    IF p_org IS NULL OR p_after IS NULL OR p_after < interval '1 minute' THEN
        RETURN 0;
    END IF;
    DELETE FROM conversation.attachment_chunk k
     USING conversation.attachment a
     WHERE k.attachment_id = a.id AND a.org_id = p_org AND a.status = 'ingesting'
       AND a.locked_at < clock_timestamp() - p_after;
    UPDATE conversation.attachment
       SET status = 'pending', locked_by = NULL, locked_at = NULL
     WHERE org_id = p_org AND status = 'ingesting' AND locked_at < clock_timestamp() - p_after;
    GET DIAGNOSTICS reaped = ROW_COUNT;
    RETURN reaped;
END
$fn$;

-- The caller's own chat files, as the caller (SECURITY INVOKER): row-level security on all
-- three tables decides what is visible (I-5). Keyword and vector search fused by reciprocal
-- rank, as retrieval.search_chunks does. Fail closed: bad input gives no rows.
CREATE FUNCTION conversation.search_attachment_chunks(
    p_chat uuid, p_query text, p_dense vector({EMBEDDING_DIM}), p_k integer DEFAULT 10
) RETURNS TABLE (
    chunk_id uuid, attachment_id uuid, filename text, content text, page integer,
    breadcrumb text[], score double precision
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path = pg_catalog, public, pg_temp AS $fn$
#variable_conflict use_column
DECLARE
    depth integer := p_k * 5;
BEGIN
    IF p_chat IS NULL OR p_k IS NULL OR p_k NOT BETWEEN 1 AND 50 THEN
        RETURN;
    END IF;
    RETURN QUERY
    WITH live AS (
        SELECT k.id, k.content_tsv, k.embedding
          FROM conversation.attachment_chunk k
          JOIN conversation.attachment a ON a.id = k.attachment_id
          JOIN conversation.chat c ON c.id = k.chat_id
         WHERE k.chat_id = p_chat AND a.status = 'ready'
           AND a.deleted_at IS NULL AND c.deleted_at IS NULL
    ), lexical AS (
        SELECT l.id, row_number() OVER (ORDER BY ts_rank_cd(l.content_tsv, q) DESC, l.id) AS rnk
          FROM live l, plainto_tsquery('simple', knowledge.lexical_text(coalesce(p_query, ''))) q
         WHERE l.content_tsv @@ q
         ORDER BY ts_rank_cd(l.content_tsv, q) DESC, l.id
         LIMIT depth
    ), dense AS (
        SELECT l.id, row_number() OVER (ORDER BY l.embedding <=> p_dense, l.id) AS rnk
          FROM live l
         WHERE p_dense IS NOT NULL
         ORDER BY l.embedding <=> p_dense, l.id
         LIMIT depth
    ), fused AS (
        SELECT u.id, sum(1.0 / (60 + u.rnk)) AS rrf
          FROM (SELECT * FROM lexical UNION ALL SELECT * FROM dense) u
         GROUP BY u.id
    )
    SELECT k.id, k.attachment_id, a.filename, k.content, k.page, k.breadcrumb,
           f.rrf::double precision
      FROM fused f
      JOIN conversation.attachment_chunk k ON k.id = f.id
      JOIN conversation.attachment a ON a.id = k.attachment_id
     ORDER BY f.rrf DESC, k.id
     LIMIT p_k;
END
$fn$;
"""  # noqa: S608 - constant limits and role names, no input

# Trigger functions: they run as FN_OWNER, so utinix_api needs no right to delete chunks.
PURGE = f"""
GRANT UPDATE (deleted_at) ON conversation.attachment TO {FN_OWNER};

CREATE FUNCTION conversation.purge_attachment_chunks() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $fn$
BEGIN
    DELETE FROM conversation.attachment_chunk WHERE attachment_id = NEW.id;
    RETURN NULL;
END
$fn$;
CREATE TRIGGER attachment_removed AFTER UPDATE OF deleted_at ON conversation.attachment
    FOR EACH ROW WHEN (NEW.deleted_at IS NOT NULL)
    EXECUTE FUNCTION conversation.purge_attachment_chunks();

CREATE FUNCTION conversation.remove_chat_attachments() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $fn$
BEGIN
    UPDATE conversation.attachment SET deleted_at = NEW.deleted_at
     WHERE chat_id = NEW.id AND deleted_at IS NULL;
    RETURN NULL;
END
$fn$;
CREATE TRIGGER chat_removed AFTER UPDATE OF deleted_at ON conversation.chat
    FOR EACH ROW WHEN (NEW.deleted_at IS NOT NULL)
    EXECUTE FUNCTION conversation.remove_chat_attachments();
"""  # noqa: S608 - constant role name
TRIGGERS = (
    ("chat_removed", "conversation.chat", "conversation.remove_chat_attachments()"),
    ("attachment_removed", "conversation.attachment", "conversation.purge_attachment_chunks()"),
)

DEFINERS = (
    "conversation.claim_next_attachment(uuid, text)",
    "conversation.store_attachment_chunks(uuid, text, jsonb)",
    "conversation.release_attachment(uuid, text)",
    "conversation.reap_attachments(uuid, interval)",
)
SEARCH = "conversation.search_attachment_chunks(uuid, text, vector, integer)"

COMMENTS = {
    "id": "ORG: chunk id",
    "org_id": "ORG: organisation, copied from the attachment",
    "user_id": "PER: owner of the chat, copied from the attachment",
    "chat_id": "PER: the one chat whose answers may quote this chunk",
    "attachment_id": "PER: the file the chunk was read from",
    "ordinal": "ORG: position of the chunk in the file",
    "content": "PER: chunk text, masked at ingress (I-6)",
    "breadcrumb": "PER: heading path in the file, masked at ingress (I-6)",
    "page": "ORG: page the chunk starts on; NULL for unpaged files",
    "embedding": "ORG: bge-m3 vector of the masked text",
    "content_tsv": "ORG: keyword index of the masked text",
    "created_at": "ORG: when Lens stored the chunk",
}


def upgrade() -> None:
    op.execute(TABLE)
    op.execute(RIGHTS)
    op.execute(FUNCTIONS)
    for signature in DEFINERS:
        op.execute(f"ALTER FUNCTION {signature} OWNER TO {FN_OWNER}")
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO utinix_worker")
    op.execute(PURGE)
    for _, _, signature in TRIGGERS:
        op.execute(f"ALTER FUNCTION {signature} OWNER TO {FN_OWNER}")
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    op.execute(f"REVOKE ALL ON FUNCTION {SEARCH} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SEARCH} TO utinix_api")
    for column, comment in COMMENTS.items():
        op.execute(f"COMMENT ON COLUMN conversation.attachment_chunk.{column} IS '{comment}'")


def downgrade() -> None:
    for trigger, table, signature in TRIGGERS:
        op.execute(f"DROP TRIGGER {trigger} ON {table}")
        op.execute(f"DROP FUNCTION {signature}")
    op.execute(f"REVOKE UPDATE (deleted_at) ON conversation.attachment FROM {FN_OWNER}")
    op.execute(f"DROP FUNCTION {SEARCH}")
    for signature in DEFINERS:
        op.execute(f"DROP FUNCTION {signature}")
    op.execute(f"REVOKE EXECUTE ON FUNCTION ops.uuid7() FROM {FN_OWNER}")
    op.execute("DROP POLICY object_attachment_claim ON storage.stored_object")
    op.execute(f"REVOKE SELECT (id, scan_status) ON storage.stored_object FROM {FN_OWNER}")  # noqa: S608 - constant role name
    op.execute(f"REVOKE USAGE ON SCHEMA storage FROM {FN_OWNER}")
    op.execute(
        "REVOKE SELECT (org_id, user_id, chat_id, object_id, kind, mime, created_at, locked_at) "  # noqa: S608 - constant role name
        f"ON conversation.attachment FROM {FN_OWNER}"
    )
    op.execute("DROP TABLE conversation.attachment_chunk")
