"""conversation: chat, message (monthly partitions), citation, feedback, user_preference

CH-17/18/19/25/26/32/35 and SH-37. Weave writes through Vault's repositories, which accept only
`MaskedText` (I-6). Each user sees only their own rows; no admin policy reads chat text.
`ops.ensure_month_partitions()` keeps months ahead and is reused by gateway and audit tables.
"""

from __future__ import annotations

from alembic import op

revision: str = "0008_conversation"
down_revision: str | None = "0007_ingestion_queue"

PARTITIONS = r"""
-- Creates monthly partitions [from, from + months) for an allow-listed table. Retention is
-- DROP of a whole partition, never a slow DELETE. Run daily by the partition job.
CREATE FUNCTION ops.ensure_month_partitions(p_table text, p_from date, p_months int)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    v_start date := date_trunc('month', p_from)::date;
    v_created integer := 0;
    v_name text;
BEGIN
    IF p_table NOT IN ('conversation.message') THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'ensure_month_partitions: not allowed';
    END IF;
    FOR i IN 0 .. greatest(p_months, 1) - 1 LOOP
        v_name := p_table || '_' || to_char(v_start + make_interval(months => i), 'YYYYMM');
        IF to_regclass(v_name) IS NULL THEN
            EXECUTE format('CREATE TABLE %s PARTITION OF %s FOR VALUES FROM (%L) TO (%L)',
                           v_name, p_table, v_start + make_interval(months => i),
                           v_start + make_interval(months => i + 1));
            v_created := v_created + 1;
        END IF;
    END LOOP;
    RETURN v_created;
END $$;
"""

TABLES = """
CREATE TABLE conversation.chat (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    user_id uuid NOT NULL,
    assistant_id uuid,
    title text CHECK (length(title) <= 200),
    pinned boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz
);
CREATE INDEX chat_recents ON conversation.chat (user_id, pinned DESC, updated_at DESC)
    WHERE deleted_at IS NULL;
CREATE TABLE conversation.message (
    id uuid NOT NULL DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    chat_id uuid NOT NULL REFERENCES conversation.chat (id),
    user_id uuid NOT NULL,
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    text text CHECK (length(text) <= 20000),
    status text CHECK (status IN ('answered', 'refused', 'error')),
    refusal_reason text CHECK (refusal_reason IN ('not_found', 'out_of_scope',
        'other_person_data', 'blocked_input', 'unsafe_output', 'no_permission')),
    model text CHECK (length(model) <= 120),
    latency_ms integer CHECK (latency_ms >= 0),
    first_token_ms integer CHECK (first_token_ms >= 0),
    request_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (id, created_at),
    CHECK ((role = 'assistant') = (status IS NOT NULL)),
    CHECK (role = 'assistant' OR (text IS NOT NULL AND length(text) > 0)),
    CHECK ((status = 'refused') = (refusal_reason IS NOT NULL))
) PARTITION BY RANGE (created_at);
CREATE TABLE conversation.message_default PARTITION OF conversation.message DEFAULT;
CREATE INDEX message_chat ON conversation.message (chat_id, created_at);
CREATE TABLE conversation.citation (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    message_id uuid NOT NULL,
    message_created_at timestamptz NOT NULL,
    user_id uuid NOT NULL,
    ordinal integer NOT NULL CHECK (ordinal >= 0),
    chunk_id uuid NOT NULL,
    document_version_id uuid NOT NULL,
    clause_id uuid,
    quote text NOT NULL CHECK (length(quote) BETWEEN 1 AND 4000),
    FOREIGN KEY (message_id, message_created_at)
        REFERENCES conversation.message (id, created_at) ON DELETE CASCADE,
    UNIQUE (message_id, ordinal)
);
CREATE TABLE conversation.feedback (
    org_id uuid NOT NULL,
    message_id uuid NOT NULL,
    message_created_at timestamptz NOT NULL,
    user_id uuid NOT NULL,
    rating text NOT NULL CHECK (rating IN ('up', 'down')),
    reason text CHECK (reason ~ '^[a-z][a-z_]{0,39}$'),
    comment text CHECK (length(comment) <= 2000),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (message_id, user_id),
    FOREIGN KEY (message_id, message_created_at)
        REFERENCES conversation.message (id, created_at) ON DELETE CASCADE
);
CREATE TABLE conversation.user_preference (
    org_id uuid NOT NULL,
    user_id uuid NOT NULL,
    key text NOT NULL CHECK (key ~ '^[a-z][a-z0-9_.]{1,63}$'),
    value jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, key)
);
CREATE TRIGGER chat_updated_at BEFORE UPDATE ON conversation.chat
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();
CREATE TRIGGER feedback_updated_at BEFORE UPDATE ON conversation.feedback
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();
CREATE TRIGGER preference_updated_at BEFORE UPDATE ON conversation.user_preference
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();
"""

ID = "ORG: UUIDv7 identifier"
ORG_ID = "ORG: owning organisation; RLS key"
OWNER = "PER: user who owns the row; RLS key"
MSG = "ORG: cited message"
COMMENTS: dict[str, dict[str, str]] = {
    "chat": {
        "id": ID, "org_id": ORG_ID, "user_id": OWNER,
        "assistant_id": "ORG: assistant the chat uses",
        "title": "PER: chat title, masked at ingress (I-6)",
        "pinned": "PER: pinned in the user's sidebar",
        "created_at": "PER: creation time", "updated_at": "PER: last activity",
        "deleted_at": "PER: soft-delete time; purged by retention",
    },
    "message": {
        "id": ID, "org_id": ORG_ID, "chat_id": "PER: chat", "user_id": OWNER,
        "role": "ORG: user or assistant",
        "text": "PER: message text, masked at ingress (I-6); may hold masked CPI tokens",
        "status": "ORG: answered, refused or error (assistant rows only)",
        "refusal_reason": "ORG: typed refusal reason (I-4)",
        "model": "ORG: served model id",
        "latency_ms": "ORG: total answer time", "first_token_ms": "ORG: time to first token",
        "request_id": "ORG: request id joining logs, traces and the gateway log",
        "created_at": "PER: message time; partition key",
    },
    "citation": {
        "id": ID, "org_id": ORG_ID, "message_id": MSG,
        "message_created_at": "ORG: cited message time (partition key)",
        "user_id": OWNER, "ordinal": "ORG: position of the citation in the answer",
        "chunk_id": "ORG: chunk quoted", "document_version_id": "ORG: version quoted",
        "clause_id": "ORG: clause quoted, if any",
        "quote": "ORG: verified verbatim quote from the document (CH-32)",
    },
    "feedback": {
        "org_id": ORG_ID, "message_id": "ORG: rated message",
        "message_created_at": "ORG: rated message time (partition key)", "user_id": OWNER,
        "rating": "PER: thumbs up or down", "reason": "PER: reason code from a fixed list",
        "comment": "PER: free-text comment, masked at ingress (I-6)",
        "created_at": "PER: rating time", "updated_at": "PER: last change",
    },
    "user_preference": {
        "org_id": ORG_ID, "user_id": OWNER, "key": "PER: preference name (SH-37)",
        "value": "PER: preference value", "updated_at": "PER: last change",
    },
}  # fmt: skip

OWN = "org_id = (SELECT ops.current_org()) AND user_id = (SELECT ops.current_user_id())"
OWN_CHAT = "chat_id IN (SELECT c.id FROM conversation.chat c)"  # the chat policy applies inside
OWN_MESSAGE = (
    "(message_id, message_created_at) IN (SELECT m.id, m.created_at FROM conversation.message m)"
)
CHILD_CHECK = {"message": OWN_CHAT, "citation": OWN_MESSAGE, "feedback": OWN_MESSAGE}
GRANTS = {
    "chat": "SELECT, INSERT, UPDATE (title, pinned, deleted_at)",
    "message": "SELECT, INSERT",
    "citation": "SELECT, INSERT",
    "feedback": "SELECT, INSERT, UPDATE (rating, reason, comment), DELETE",
    "user_preference": "SELECT, INSERT, UPDATE (value), DELETE",
}


def upgrade() -> None:
    op.execute("CREATE SCHEMA conversation")
    op.execute("COMMENT ON SCHEMA conversation IS 'Vault for Weave: chats and messages'")
    op.execute("REVOKE ALL ON SCHEMA conversation FROM PUBLIC")
    op.execute(TABLES)
    op.execute(PARTITIONS)
    op.execute(
        "REVOKE EXECUTE ON FUNCTION ops.ensure_month_partitions(text, date, int) FROM PUBLIC"
    )
    op.execute(
        "SELECT ops.ensure_month_partitions('conversation.message', "
        "(now() - interval '1 month')::date, 5)"
    )
    for table, columns in COMMENTS.items():
        for column, comment in columns.items():
            quoted = comment.replace("'", "''")
            op.execute(f"COMMENT ON COLUMN conversation.{table}.{column} IS '{quoted}'")

    op.execute("GRANT USAGE ON SCHEMA conversation TO utinix_api")
    for table, grant in GRANTS.items():
        privileges = grant.replace(" (", "(")
        op.execute(f"GRANT {privileges} ON conversation.{table} TO utinix_api")
        op.execute(f"ALTER TABLE conversation.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE conversation.{table} FORCE ROW LEVEL SECURITY")
        check = f"{OWN} AND {CHILD_CHECK[table]}" if table in CHILD_CHECK else OWN
        op.execute(
            f"CREATE POLICY {table}_own ON conversation.{table} TO utinix_api "
            f"USING ({OWN}) WITH CHECK ({check})"
        )


def downgrade() -> None:
    op.execute("DROP SCHEMA conversation CASCADE")
    op.execute("DROP FUNCTION ops.ensure_month_partitions(text, date, int)")
