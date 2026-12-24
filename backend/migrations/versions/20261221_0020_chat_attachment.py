"""conversation.attachment: chat-attached documents (ADR 0023, step 2)

A file a user drops into one of their own chats (PDF, DOCX, TXT, JSON). The API writes the
row ``pending`` after Vault's ObjectStore has stored the bytes; Lens advances the status as
ingestion runs. One row per ``(chat_id, sha256)`` live in a chat so a retried upload does
not double-ingest.

RLS: each user sees only their own rows (same policy as ``conversation.chat``); every read
filters soft-deleted rows, so a deleted attachment behaves as missing. Workers
(``utinix_worker``) cannot read the table; they advance status through three SECURITY
DEFINER functions that check the claim, so a stolen worker credential can neither read
user text nor resurrect a tombstone.
The functions are owned by ``utinix_attachment_owner`` (NOLOGIN), whose only rights are
SELECT and UPDATE of the status columns and one policy, the same pattern as
``utinix_retrieval_owner`` (#457).

See ``docs/playbook/madhan-weave-playbook.md`` for the full ADR 0023 build order.
"""

from __future__ import annotations

from alembic import op

revision: str = "0020_chat_attachment"
down_revision: str | None = "0019_weave_events"
branch_labels: str | None = None
depends_on: str | None = None

FN_OWNER = "utinix_attachment_owner"  # owns the worker functions; nothing else
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024  # mirrors utinix.vault.ports.MAX_ATTACHMENT_BYTES

STORAGE = """
-- stored_object.owner_kind gains 'chat_attachment' so the ObjectStore row can point back
-- at this table. Keeps the existing kinds; drop/recreate the CHECK constraint.
ALTER TABLE storage.stored_object DROP CONSTRAINT stored_object_owner_kind_check;
ALTER TABLE storage.stored_object
    ADD CONSTRAINT stored_object_owner_kind_check
    CHECK (owner_kind IN ('document_version', 'message', 'project', 'artifact',
                          'test_set', 'export', 'chat_attachment'));
"""

TABLE = f"""
CREATE TABLE conversation.attachment (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    user_id uuid NOT NULL,
    chat_id uuid NOT NULL REFERENCES conversation.chat (id) ON DELETE CASCADE,
    filename text NOT NULL CHECK (length(filename) BETWEEN 1 AND 200),
    kind text NOT NULL CHECK (kind IN ('pdf', 'docx', 'txt', 'json')),
    mime text NOT NULL CHECK (mime ~ '^[a-z]+/[a-z0-9.+-]+$' AND length(mime) <= 128),
    size_bytes bigint NOT NULL
        CHECK (size_bytes > 0 AND size_bytes <= {MAX_ATTACHMENT_BYTES}),
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{{64}}$'),
    object_id uuid NOT NULL REFERENCES storage.stored_object (id),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'ingesting', 'ready', 'failed', 'quarantined')),
    chunk_count integer CHECK (chunk_count IS NULL OR chunk_count >= 0),
    error_code text CHECK (error_code ~ '^[a-z][a-z0-9_]{{1,63}}$'),
    locked_by text CHECK (locked_by ~ '^[A-Za-z0-9._:/-]{{1,64}}$'),
    locked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    CHECK ((status = 'ready') = (chunk_count IS NOT NULL)),
    CHECK ((status IN ('failed', 'quarantined')) = (error_code IS NOT NULL)),
    CHECK ((locked_by IS NULL) = (locked_at IS NULL)),
    CHECK (status <> 'ingesting' OR locked_by IS NOT NULL)
);
CREATE UNIQUE INDEX attachment_one_per_sha ON conversation.attachment (chat_id, sha256)
    WHERE deleted_at IS NULL;
CREATE INDEX attachment_in_chat ON conversation.attachment (chat_id, created_at)
    WHERE deleted_at IS NULL;
CREATE INDEX attachment_pending ON conversation.attachment (created_at)
    WHERE status = 'pending';
CREATE TRIGGER attachment_updated_at BEFORE UPDATE ON conversation.attachment
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();
"""

GRANTS = """
GRANT SELECT, INSERT, UPDATE (deleted_at) ON conversation.attachment TO utinix_api;
-- The worker never SELECTs or UPDATEs the table directly: every transition goes through a
-- SECURITY DEFINER function below, so a compromised worker role cannot read user filenames
-- nor advance a row whose claim it does not hold.

ALTER TABLE conversation.attachment ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversation.attachment FORCE ROW LEVEL SECURITY;
"""

OWN = "org_id = (SELECT ops.current_org()) AND user_id = (SELECT ops.current_user_id())"
OWN_CHAT = "chat_id IN (SELECT c.id FROM conversation.chat c)"

POLICIES = f"""
CREATE POLICY attachment_own ON conversation.attachment TO utinix_api
    USING ({OWN})
    WITH CHECK ({OWN} AND {OWN_CHAT});
"""
# No `deleted_at IS NULL` in USING: PostgreSQL checks the row after an UPDATE against the
# SELECT policy too, so such a filter would refuse the soft delete itself. Every read in
# vault/internal/attachments.py filters tombstones instead, as conversation.chat does.

# The definer functions run as FN_OWNER, so FORCE ROW LEVEL SECURITY applies to it: it needs
# its own policy (#457). It may only read and move status columns; the functions decide which
# row and which transition.
FN_OWNER_RIGHTS = f"""
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{FN_OWNER}')
THEN CREATE ROLE {FN_OWNER} NOLOGIN; END IF; END $$;
GRANT USAGE ON SCHEMA conversation TO {FN_OWNER};
GRANT SELECT (id, status, deleted_at, locked_by),
      UPDATE (status, chunk_count, error_code, locked_by, locked_at)
    ON conversation.attachment TO {FN_OWNER};
CREATE POLICY attachment_worker_functions ON conversation.attachment TO {FN_OWNER}
    USING (true) WITH CHECK (true);
"""  # noqa: S608 - constant role name

FN_SIGNATURES = (
    "conversation.claim_attachment(uuid, text)",
    "conversation.finish_attachment(uuid, text, text, integer, text)",
    "conversation.quarantine_attachment(uuid, text, text)",
)

FUNCTIONS = """
-- Workers use these three functions and nothing else. Each checks the state machine; two of
-- them also check the claim. SECURITY DEFINER lets the function read and write the row
-- without the worker role needing direct SELECT/UPDATE on the table.

CREATE FUNCTION conversation.claim_attachment(p_id uuid, p_worker text)
RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF p_worker IS NULL OR p_worker !~ '^[A-Za-z0-9._:/-]{1,64}$' THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'claim_attachment: bad worker id';
    END IF;
    UPDATE conversation.attachment
       SET status = 'ingesting', locked_by = p_worker, locked_at = clock_timestamp()
     WHERE id = p_id AND status = 'pending' AND deleted_at IS NULL;
    RETURN FOUND;
END $$;

CREATE FUNCTION conversation.finish_attachment(
    p_id uuid, p_worker text, p_status text,
    p_chunk_count integer, p_error_code text
) RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF p_status NOT IN ('ready', 'failed') THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'finish_attachment: bad status';
    END IF;
    IF (p_status = 'ready') <> (p_chunk_count IS NOT NULL) THEN
        RAISE EXCEPTION USING ERRCODE = '22023',
            MESSAGE = 'finish_attachment: chunk_count required when ready';
    END IF;
    IF (p_status = 'failed') <> (p_error_code IS NOT NULL) THEN
        RAISE EXCEPTION USING ERRCODE = '22023',
            MESSAGE = 'finish_attachment: error_code required when failed';
    END IF;
    UPDATE conversation.attachment
       SET status = p_status, chunk_count = p_chunk_count, error_code = p_error_code,
           locked_by = NULL, locked_at = NULL
     WHERE id = p_id AND status = 'ingesting' AND locked_by = p_worker;
    RETURN FOUND;
END $$;

CREATE FUNCTION conversation.quarantine_attachment(
    p_id uuid, p_worker text, p_error_code text
) RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF p_worker IS NULL OR p_worker !~ '^[A-Za-z0-9._:/-]{1,64}$' THEN
        RAISE EXCEPTION USING ERRCODE = '22023',
            MESSAGE = 'quarantine_attachment: bad worker id';
    END IF;
    IF p_error_code IS NULL OR p_error_code !~ '^[a-z][a-z0-9_]{1,63}$' THEN
        RAISE EXCEPTION USING ERRCODE = '22023',
            MESSAGE = 'quarantine_attachment: bad error_code';
    END IF;
    UPDATE conversation.attachment
       SET status = 'quarantined', error_code = p_error_code,
           locked_by = NULL, locked_at = NULL
     WHERE id = p_id AND status IN ('pending', 'ingesting') AND deleted_at IS NULL;
    RETURN FOUND;
END $$;

REVOKE EXECUTE ON FUNCTION conversation.claim_attachment(uuid, text) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION conversation.finish_attachment(uuid, text, text, integer, text)
    FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION conversation.quarantine_attachment(uuid, text, text) FROM PUBLIC;
-- USAGE lets the worker name these functions; it has no right on any conversation table.
GRANT USAGE ON SCHEMA conversation TO utinix_worker;
GRANT EXECUTE ON FUNCTION conversation.claim_attachment(uuid, text) TO utinix_worker;
GRANT EXECUTE ON FUNCTION conversation.finish_attachment(uuid, text, text, integer, text)
    TO utinix_worker;
GRANT EXECUTE ON FUNCTION conversation.quarantine_attachment(uuid, text, text) TO utinix_worker;
"""

COMMENTS: dict[str, str] = {
    "id": "ORG: UUIDv7 identifier",
    "org_id": "ORG: owning organisation; RLS key",
    "user_id": "PER: user who uploaded the file; RLS key",
    "chat_id": "PER: chat this attachment lives in",
    "filename": "PER: display name, masked at ingress (I-6); never raw user text",
    "kind": "ORG: pdf | docx | txt | json (ADR 0023 whitelist)",
    "mime": "ORG: sniffed MIME; must match kind in ATTACHMENT_MIME",
    "size_bytes": "ORG: file size; capped at MAX_ATTACHMENT_BYTES by the API",
    "sha256": "ORG: content digest; idempotency key within one chat",
    "object_id": "ORG: storage.stored_object holding the bytes",
    "status": "ORG: pending | ingesting | ready | failed | quarantined",
    "chunk_count": "ORG: number of chunks Lens produced (NULL until ready)",
    "error_code": "ORG: failure or quarantine code; no prose (I-1)",
    "locked_by": "ORG: worker holding the claim while ingesting",
    "locked_at": "ORG: claim start; worker reaper uses this",
    "created_at": "PER: upload accepted time",
    "updated_at": "ORG: last status change",
    "deleted_at": "PER: soft-delete time; tombstone prevents resurrection",
}


def upgrade() -> None:
    op.execute(STORAGE)
    op.execute(TABLE)
    op.execute(GRANTS)
    op.execute(POLICIES)
    op.execute(FN_OWNER_RIGHTS)
    op.execute(FUNCTIONS)
    for signature in FN_SIGNATURES:
        op.execute(f"ALTER FUNCTION {signature} OWNER TO {FN_OWNER}")
    for column, comment in COMMENTS.items():
        quoted = comment.replace("'", "''")
        op.execute(f"COMMENT ON COLUMN conversation.attachment.{column} IS '{quoted}'")


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION conversation.quarantine_attachment(uuid, text, text); "
        "DROP FUNCTION conversation.finish_attachment(uuid, text, text, integer, text); "
        "DROP FUNCTION conversation.claim_attachment(uuid, text); "
        "DROP TABLE conversation.attachment;"
    )
    op.execute(f"REVOKE USAGE ON SCHEMA conversation FROM {FN_OWNER}, utinix_worker")
    op.execute(
        "ALTER TABLE storage.stored_object DROP CONSTRAINT stored_object_owner_kind_check;"
        "ALTER TABLE storage.stored_object"
        " ADD CONSTRAINT stored_object_owner_kind_check"
        " CHECK (owner_kind IN ('document_version', 'message', 'project', 'artifact',"
        " 'test_set', 'export'));"
    )
