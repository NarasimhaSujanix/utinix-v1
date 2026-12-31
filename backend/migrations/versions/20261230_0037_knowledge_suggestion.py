"""Suggestions: an employee sends a file in, a knowledge owner decides (#167, ADR 0042)

`knowledge.suggestion` holds a file someone sent for a collection they can open. It is not an
ingestion job, so Lens never reads it and nobody can find it. A knowledge owner approves or
rejects it; the approval queues the file for Lens in the same transaction.

- `suggest_document`: any person of the collection's audience (I-5), as themselves (I-2), with
  at most 20 files waiting at once.
- `decide_suggestion`: a knowledge owner of the collection's audience, never the sender (four
  eyes, I-8 and I-9; a CHECK on the table says it too).
- Both leave an `ops.outbox` row in the same transaction, ids and codes only (I-1). They are
  SECURITY DEFINER, owned by the new `utinix_suggestion_desk` (NOLOGIN): the API gains no write
  on the table or on `ingestion_job`.

`utinix_api` reads a suggestion of an active collection whose audience shares a group with the
session: the sender their own, a knowledge owner every one.

Adds only. Revision: chains from `0036_read_quality`.
"""

from __future__ import annotations

from alembic import op

revision: str = "0037_knowledge_suggestion"
down_revision: str | None = "0036_read_quality"
branch_labels: str | None = None
depends_on: str | None = None

DESK = "utinix_suggestion_desk"  # owns the functions; no login, no other rights

UPGRADE = r"""
CREATE TABLE knowledge.suggestion (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    collection_id uuid NOT NULL REFERENCES knowledge.collection (id),
    object_id uuid NOT NULL REFERENCES storage.stored_object (id),
    doc_family_id text NOT NULL CHECK (length(doc_family_id) BETWEEN 1 AND 200),
    source_ext text CHECK (source_ext ~ '^[a-z0-9]{1,10}$'),
    file_name text NOT NULL CHECK (length(file_name) BETWEEN 1 AND 255),
    reason text CHECK (length(reason) BETWEEN 1 AND 500),
    max_attempts integer NOT NULL CHECK (max_attempts > 0),
    suggested_by uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    status text NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'approved', 'rejected')),
    decided_by uuid,
    decided_at timestamptz,
    job_id uuid REFERENCES knowledge.ingestion_job (id),
    CONSTRAINT suggestion_decided_whole CHECK (
        (status = 'waiting') = (decided_by IS NULL)
        AND (decided_by IS NULL) = (decided_at IS NULL)),
    CONSTRAINT suggestion_four_eyes CHECK (decided_by <> suggested_by),
    CONSTRAINT suggestion_queued_when_approved CHECK ((status = 'approved') = (job_id IS NOT NULL))
);
-- One person sending one file twice is one suggestion.
CREATE UNIQUE INDEX suggestion_waiting_once
    ON knowledge.suggestion (collection_id, suggested_by, object_id) WHERE status = 'waiting';
CREATE INDEX suggestion_waiting ON knowledge.suggestion (org_id, collection_id)
    WHERE status = 'waiting';
CREATE INDEX suggestion_sender ON knowledge.suggestion (suggested_by, created_at DESC);
ALTER TABLE knowledge.suggestion ENABLE ROW LEVEL SECURITY;
ALTER TABLE knowledge.suggestion FORCE ROW LEVEL SECURITY;

-- How many files the session's user has waiting. An archived collection's can no longer be
-- decided, so they take up no place. Counted here for the API as well, which under row-level
-- security would miss those in a collection the person has since lost.
CREATE FUNCTION knowledge.waiting_suggestions() RETURNS integer
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT count(*)::integer FROM knowledge.suggestion s
      JOIN knowledge.collection c ON c.id = s.collection_id AND c.org_id = s.org_id
     WHERE s.org_id = ops.current_org() AND s.suggested_by = ops.current_user_id()
       AND s.status = 'waiting' AND c.status = 'active'
$$;

-- `outcome` is 'waiting' with the suggestion's id, or why not: 'not_found' (no such collection
-- for this person, or no such file), 'blocked' (by the virus scanner) or 'too_many'.
CREATE FUNCTION knowledge.suggest_document(p_collection uuid, p_object uuid, p_family text,
    p_ext text, p_name text, p_reason text, p_max_attempts integer,
    OUT outcome text, OUT suggestion uuid)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    v_org uuid := ops.current_org();
    v_user uuid := ops.current_user_id();
    v_scan text;
BEGIN
    IF v_org IS NULL OR v_user IS NULL THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'suggest_document: no signed-in user';
    END IF;
    PERFORM 1 FROM knowledge.collection c
      WHERE c.id = p_collection AND c.org_id = v_org AND c.status = 'active'
        AND c.default_audience && ops.current_groups();
    IF NOT FOUND THEN
        outcome := 'not_found';
        RETURN;
    END IF;
    SELECT o.scan_status INTO v_scan FROM storage.stored_object o
      WHERE o.id = p_object AND o.org_id = v_org AND o.deleted_at IS NULL;
    IF NOT FOUND OR v_scan = 'blocked' THEN
        outcome := CASE WHEN FOUND THEN 'blocked' ELSE 'not_found' END;
        RETURN;
    END IF;
    -- One person's sends take turns, so the count below cannot be passed by two at once.
    PERFORM pg_advisory_xact_lock(hashtextextended('suggest:' || v_user::text, 0));
    SELECT s.id INTO suggestion FROM knowledge.suggestion s
     WHERE s.collection_id = p_collection AND s.suggested_by = v_user AND s.object_id = p_object
       AND s.status = 'waiting';
    IF FOUND THEN
        outcome := 'waiting';
        RETURN;
    END IF;
    -- The bound is utinix.vault.ports.SUGGESTIONS_WAITING_MAX.
    IF knowledge.waiting_suggestions() >= 20 THEN
        outcome := 'too_many';
        RETURN;
    END IF;
    INSERT INTO knowledge.suggestion (org_id, collection_id, object_id, doc_family_id, source_ext,
        file_name, reason, max_attempts, suggested_by)
    VALUES (v_org, p_collection, p_object, p_family, p_ext, p_name, p_reason, p_max_attempts,
        v_user)
    RETURNING id INTO suggestion;
    INSERT INTO ops.outbox (org_id, topic, payload)
    VALUES (v_org, 'audit.knowledge_suggested', jsonb_build_object(
        'suggestion_id', suggestion, 'collection_id', p_collection, 'actor_id', v_user));
    outcome := 'waiting';
END $$;

-- 'approved' (the file is queued for Lens), 'rejected', or why not: 'not_found',
-- 'already_decided', 'self_approval' or 'blocked' (the virus scanner stopped the file: it can only
-- be refused). Raises for anyone who is not a knowledge owner.
CREATE FUNCTION knowledge.decide_suggestion(p_collection uuid, p_suggestion uuid,
    p_approve boolean, p_effective_from date) RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    v_org uuid := ops.current_org();
    v_user uuid := ops.current_user_id();
    v_decision text := CASE WHEN p_approve THEN 'approved' ELSE 'rejected' END;
    s knowledge.suggestion;
    v_scan text;
    v_job uuid;
BEGIN
    IF v_org IS NULL OR v_user IS NULL OR p_approve IS NULL
       OR NOT ops.has_role('knowledge_owner') THEN
        RAISE EXCEPTION USING ERRCODE = '42501',
            MESSAGE = 'decide_suggestion: only a knowledge owner of the organisation decides';
    END IF;
    SELECT * INTO s FROM knowledge.suggestion x
     WHERE x.id = p_suggestion AND x.collection_id = p_collection AND x.org_id = v_org
       AND EXISTS (SELECT 1 FROM knowledge.collection c
                    WHERE c.id = x.collection_id AND c.org_id = v_org AND c.status = 'active'
                      AND c.default_audience && ops.current_groups())
       FOR UPDATE;
    IF NOT FOUND THEN
        RETURN 'not_found';
    END IF;
    IF s.status <> 'waiting' THEN
        RETURN 'already_decided';
    END IF;
    IF s.suggested_by = v_user THEN
        RETURN 'self_approval';
    END IF;
    IF p_approve THEN
        SELECT o.scan_status INTO v_scan FROM storage.stored_object o
          WHERE o.id = s.object_id AND o.org_id = v_org AND o.deleted_at IS NULL;
        IF NOT FOUND THEN
            RETURN 'not_found';
        ELSIF v_scan = 'blocked' THEN
            RETURN 'blocked';
        END IF;
        INSERT INTO knowledge.ingestion_job (org_id, collection_id, object_id, idempotency_key,
            doc_family_id, source_ext, effective_from, max_attempts, created_by)
        VALUES (v_org, s.collection_id, s.object_id, 'suggestion:' || s.id, s.doc_family_id,
            s.source_ext, p_effective_from, s.max_attempts, s.suggested_by)
        RETURNING id INTO v_job;
    END IF;
    UPDATE knowledge.suggestion
       SET status = v_decision, decided_by = v_user, decided_at = clock_timestamp(), job_id = v_job
     WHERE id = s.id;
    INSERT INTO ops.outbox (org_id, topic, payload)
    VALUES (v_org, 'audit.knowledge_suggestion_decided', jsonb_build_object(
        'suggestion_id', s.id, 'collection_id', s.collection_id, 'decision', v_decision,
        'job_id', v_job, 'suggested_by', s.suggested_by, 'actor_id', v_user));
    RETURN v_decision;
END $$;
"""

COMMENTS: dict[str, str] = {
    "id": "ORG: id",
    "org_id": "ORG: owning organisation; RLS key",
    "collection_id": "ORG: the collection the file was sent for",
    "object_id": "ORG: the stored file",
    "doc_family_id": "ORG: the document it becomes a version of, as an ingestion job names it",
    "source_ext": "ORG: file type",
    "file_name": "ORG: name of the file, masked at ingress (I-6)",
    "reason": "ORG: why it belongs there, masked at ingress (I-6)",
    "max_attempts": "ORG: how often Lens may try to read it once approved",
    "suggested_by": "PER: who sent it; from the verified session (I-2)",
    "created_at": "ORG: when it was sent",
    "status": "ORG: waiting, approved or rejected",
    "decided_by": "PER: who decided; from the verified session (I-2)",
    "decided_at": "AUD: when it was decided",
    "job_id": "ORG: the ingestion job the approval queued",
}

ORG = "org_id = (SELECT ops.current_org())"
FUNCTIONS = (
    "knowledge.waiting_suggestions()",
    "knowledge.suggest_document(uuid, uuid, text, text, text, text, integer)",
    "knowledge.decide_suggestion(uuid, uuid, boolean, date)",
)
CONTEXT = (
    "ops.current_org(), ops.current_user_id(), ops.current_groups(), ops.current_roles(), "
    "ops.has_role(text), ops.uuid7()"
)
SHAPE = "knowledge.valid_held_findings(jsonb)"  # a CHECK on ingestion_job, run by who writes it
# What the functions' owner may read or write, and nothing else.
DESK_RIGHTS = {
    "knowledge.suggestion": "SELECT, INSERT, UPDATE (status, decided_by, decided_at, job_id)",
    "knowledge.collection": "SELECT (id, org_id, status, default_audience)",
    "knowledge.ingestion_job": "SELECT (id), INSERT",
    "storage.stored_object": "SELECT (id, org_id, deleted_at, scan_status)",
    "ops.outbox": "INSERT",
}


def upgrade() -> None:
    op.execute(UPGRADE)
    for column, comment in COMMENTS.items():
        op.execute(f"COMMENT ON COLUMN knowledge.suggestion.{column} IS '{comment}'")
    op.execute(
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{DESK}') "  # noqa: S608 - constant role name
        f"THEN CREATE ROLE {DESK} NOLOGIN; END IF; END $$"
    )
    op.execute("GRANT SELECT ON knowledge.suggestion TO utinix_api")
    op.execute(
        "CREATE POLICY suggestion_read ON knowledge.suggestion FOR SELECT TO utinix_api "  # noqa: S608 - constants
        f"USING ({ORG} AND (suggested_by = (SELECT ops.current_user_id()) "
        "OR (SELECT ops.has_role('knowledge_owner'))) "
        "AND EXISTS (SELECT 1 FROM knowledge.collection c WHERE c.id = collection_id "
        "AND c.org_id = (SELECT ops.current_org()) AND c.status = 'active' "
        "AND c.default_audience && (SELECT ops.current_groups())))"
    )
    op.execute(f"GRANT USAGE ON SCHEMA ops, knowledge, storage TO {DESK}")
    op.execute(f"GRANT EXECUTE ON FUNCTION {CONTEXT}, {SHAPE} TO {DESK}")
    for table, rights in DESK_RIGHTS.items():
        op.execute(f"GRANT {rights} ON {table} TO {DESK}")
        op.execute(
            f"CREATE POLICY {table.split('.')[1]}_suggestion_desk ON {table} TO {DESK} "
            f"USING ({ORG}) WITH CHECK ({ORG})"
        )
    for fn in FUNCTIONS:
        op.execute(f"ALTER FUNCTION {fn} OWNER TO {DESK}")
        op.execute(f"REVOKE EXECUTE ON FUNCTION {fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO utinix_api")


def downgrade() -> None:
    for fn in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION {fn}")
    # Roles are cluster-wide and may be shared by other databases: the role stays, its rights go.
    for table, rights in DESK_RIGHTS.items():
        op.execute(f"DROP POLICY {table.split('.')[1]}_suggestion_desk ON {table}")
        op.execute(f"REVOKE {rights} ON {table} FROM {DESK}")
    op.execute(f"REVOKE EXECUTE ON FUNCTION {CONTEXT}, {SHAPE} FROM {DESK}")
    op.execute(f"REVOKE USAGE ON SCHEMA ops, knowledge, storage FROM {DESK}")
    op.execute("DROP TABLE knowledge.suggestion")
