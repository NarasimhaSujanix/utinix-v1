"""assistant and Proof records: assistants, versions, test sets, eval runs, release checks

AD-AS-01 library, AD-AS-09 scorecard, AD-AS-11 promote with gate, AD-PF-01/03/04/06. A version is
released only with a passing release check for that version and an applied ChangeRequest
(trigger). A test set is approved by someone other than its author, and one set per kind is
approved at a time. Eval runs and release checks are written by the Proof runner (worker) and
never edited by the API.
"""

from __future__ import annotations

from alembic import op

revision: str = "0011_assistant_proof"
down_revision: str | None = "0010_gateway_logs"

TABLES = r"""
CREATE TABLE assistant.assistant (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    slug text NOT NULL CHECK (slug ~ '^[a-z][a-z0-9-]{1,63}$'),
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    description text CHECK (length(description) <= 1000),
    owner_user_id uuid NOT NULL,
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'retired')),
    gate_overrides jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(gate_overrides) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, slug)
);
CREATE TABLE assistant.test_set (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    assistant_id uuid REFERENCES assistant.assistant (id),
    kind text NOT NULL CHECK (kind IN ('golden', 'leak', 'red_team', 'safety', 'benign')),
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    version integer NOT NULL CHECK (version > 0),
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'approved', 'retired')),
    case_count integer NOT NULL CHECK (case_count >= 0),
    object_id uuid NOT NULL REFERENCES storage.stored_object (id),
    created_by uuid NOT NULL,
    approved_by uuid,
    approved_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (approved_by IS NULL OR approved_by <> created_by),
    CHECK ((status = 'draft') = (approved_by IS NULL)),
    UNIQUE (org_id, name, version)
);
CREATE UNIQUE INDEX test_set_one_approved ON assistant.test_set
    (org_id, coalesce(assistant_id, '00000000-0000-0000-0000-000000000000'), kind)
    WHERE status = 'approved';
CREATE TABLE assistant.assistant_version (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    assistant_id uuid NOT NULL REFERENCES assistant.assistant (id),
    version_no integer NOT NULL CHECK (version_no > 0),
    config jsonb NOT NULL CHECK (jsonb_typeof(config) = 'object'),
    status text NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'candidate', 'released', 'retired')),
    created_by uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    released_at timestamptz,
    release_check_id uuid,
    UNIQUE (assistant_id, version_no)
);
CREATE UNIQUE INDEX assistant_version_one_released ON assistant.assistant_version (assistant_id)
    WHERE status = 'released';
CREATE TABLE assistant.eval_run (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    assistant_version_id uuid NOT NULL REFERENCES assistant.assistant_version (id),
    test_set_id uuid NOT NULL REFERENCES assistant.test_set (id),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
    scores jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(scores) = 'object'),
    judge_model text CHECK (length(judge_model) <= 200),
    error_code text CHECK (error_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    created_by uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz
);
CREATE TABLE assistant.release_check (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    assistant_version_id uuid NOT NULL REFERENCES assistant.assistant_version (id),
    eval_run_id uuid NOT NULL REFERENCES assistant.eval_run (id),
    gates jsonb NOT NULL CHECK (jsonb_typeof(gates) = 'object'),
    results jsonb NOT NULL CHECK (jsonb_typeof(results) = 'object'),
    passed boolean NOT NULL,
    change_request_id uuid REFERENCES governance.change_request (id),
    created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE assistant.assistant_version ADD FOREIGN KEY (release_check_id)
    REFERENCES assistant.release_check (id);
CREATE TRIGGER assistant_updated_at BEFORE UPDATE ON assistant.assistant
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();

-- AD-AS-11: released only with a passing check for this very version and an applied
-- ChangeRequest of kind 'assistant_promotion' whose diff.after is this version's id.
CREATE FUNCTION assistant.guard_release() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = 'released' AND OLD.status IS DISTINCT FROM 'released' THEN
        IF NOT EXISTS (
            SELECT 1 FROM assistant.release_check rc
              JOIN governance.change_request cr ON cr.id = rc.change_request_id
             WHERE rc.id = NEW.release_check_id AND rc.assistant_version_id = NEW.id
               AND rc.passed AND cr.status = 'applied' AND cr.org_id = NEW.org_id
               -- the approval is for promoting this very version, not any applied change
               AND cr.kind = 'assistant_promotion' AND cr.diff->>'after' = NEW.id::text) THEN
            RAISE EXCEPTION USING ERRCODE = '42501',
                MESSAGE = 'release needs a passing release check and an applied change request';
        END IF;
        NEW.released_at := now();
    END IF;
    IF OLD.status = 'released' AND NEW.config IS DISTINCT FROM OLD.config THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'a released version is immutable';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER assistant_version_release BEFORE UPDATE ON assistant.assistant_version
    FOR EACH ROW EXECUTE FUNCTION assistant.guard_release();
"""

ID = "ORG: UUIDv7 identifier"
ORG_ID = "ORG: owning organisation; RLS key"
COMMENTS: dict[str, dict[str, str]] = {
    "assistant": {
        "id": ID, "org_id": ORG_ID, "slug": "ORG: URL name", "name": "ORG: display name",
        "description": "ORG: what it answers", "owner_user_id": "PER: assistant owner",
        "status": "ORG: draft, published or retired",
        "gate_overrides": "ORG: stricter gate values than the platform's (never looser)",
        "created_at": "ORG: creation time", "updated_at": "ORG: last change",
    },
    "test_set": {
        "id": ID, "org_id": ORG_ID, "assistant_id": "ORG: assistant; null = platform set",
        "kind": "ORG: golden, leak, red team, safety or benign", "name": "ORG: name",
        "version": "ORG: version", "status": "ORG: draft, approved or retired",
        "case_count": "ORG: number of cases", "object_id": "ORG: stored file with the cases",
        "created_by": "PER: author", "approved_by": "PER: approver; never the author",
        "approved_at": "AUD: approval time", "created_at": "ORG: creation time",
    },
    "assistant_version": {
        "id": ID, "org_id": ORG_ID, "assistant_id": "ORG: assistant",
        "version_no": "ORG: version number", "config": "ORG: prompt, route and sources",
        "status": "ORG: draft, candidate, released or retired", "created_by": "PER: author",
        "created_at": "ORG: creation time", "released_at": "AUD: release time",
        "release_check_id": "ORG: release check that allowed the release",
    },
    "eval_run": {
        "id": ID, "org_id": ORG_ID, "assistant_version_id": "ORG: version evaluated",
        "test_set_id": "ORG: test set used", "status": "ORG: queued, running, done or failed",
        "scores": "ORG: metric name to value (correct, false refusals, ...)",
        "judge_model": "ORG: judge model id", "error_code": "ORG: failure class",
        "created_by": "PER: who started the run", "created_at": "ORG: queue time",
        "started_at": "ORG: start time", "finished_at": "ORG: end time",
    },
    "release_check": {
        "id": ID, "org_id": ORG_ID, "assistant_version_id": "ORG: version checked",
        "eval_run_id": "ORG: eval run used", "gates": "ORG: thresholds at check time",
        "results": "ORG: measured values", "passed": "ORG: every gate met",
        "change_request_id": "ORG: promotion change request",
        "created_at": "AUD: check time",
    },
}  # fmt: skip

ORG = "org_id = (SELECT ops.current_org())"


def roles(*names: str) -> str:
    return f"((SELECT ops.current_roles()) && ARRAY[{', '.join(repr(n) for n in names)}])"


OWNERS = roles("assistant_owner", "platform_admin")
READERS = roles("assistant_owner", "platform_admin", "knowledge_owner", "auditor")
API = "utinix_api"
WORKER = "utinix_worker"
POLICIES = {
    "assistant": [
        ("assistant_read", "SELECT", API, f"USING ({ORG} AND (status = 'published' OR {READERS}))"),
        ("assistant_write", "INSERT", API, f"WITH CHECK ({ORG} AND {OWNERS})"),
        ("assistant_edit", "UPDATE", API, f"USING ({ORG} AND {OWNERS}) WITH CHECK ({ORG})"),
        ("assistant_worker", "SELECT", WORKER, f"USING ({ORG})"),
    ],
    "test_set": [
        ("test_set_read", "SELECT", API, f"USING ({ORG} AND {READERS})"),
        ("test_set_write", "INSERT", API, f"WITH CHECK ({ORG} AND {READERS} AND status = 'draft' "
            "AND created_by = (SELECT ops.current_user_id()))"),
        ("test_set_approve", "UPDATE", API, f"USING ({ORG} AND {OWNERS}) WITH CHECK ({ORG} AND "
            "(approved_by IS NULL OR approved_by = (SELECT ops.current_user_id())))"),
        ("test_set_worker", "SELECT", WORKER, f"USING ({ORG})"),
    ],
    "assistant_version": [
        ("version_read", "SELECT", API, f"USING ({ORG} AND {READERS})"),
        ("version_write", "INSERT", API, f"WITH CHECK ({ORG} AND {OWNERS} AND status = 'draft')"),
        ("version_edit", "UPDATE", API, f"USING ({ORG} AND {OWNERS}) WITH CHECK ({ORG})"),
        ("version_worker", "SELECT", WORKER, f"USING ({ORG})"),
    ],
    "eval_run": [
        ("eval_run_read", "SELECT", API, f"USING ({ORG} AND {READERS})"),
        ("eval_run_queue", "INSERT", API, f"WITH CHECK ({ORG} AND {OWNERS} AND status = 'queued')"),
        ("eval_run_worker", "ALL", WORKER, f"USING ({ORG}) WITH CHECK ({ORG})"),
    ],
    "release_check": [
        ("release_check_read", "SELECT", API, f"USING ({ORG} AND {READERS})"),
        ("release_check_link", "UPDATE", API, f"USING ({ORG} AND {OWNERS}) WITH CHECK ({ORG})"),
        ("release_check_worker", "ALL", WORKER, f"USING ({ORG}) WITH CHECK ({ORG})"),
    ],
}  # fmt: skip
GRANTS = {
    "assistant": (
        "SELECT, INSERT, UPDATE (name, description, status, gate_overrides, owner_user_id)",
        "SELECT",
    ),
    "test_set": ("SELECT, INSERT, UPDATE (status, approved_by, approved_at)", "SELECT"),
    "assistant_version": ("SELECT, INSERT, UPDATE (status, config, release_check_id)", "SELECT"),
    "eval_run": ("SELECT, INSERT", "SELECT, INSERT, UPDATE"),
    "release_check": ("SELECT, UPDATE (change_request_id)", "SELECT, INSERT"),
}


def upgrade() -> None:
    op.execute("CREATE SCHEMA assistant")
    op.execute("COMMENT ON SCHEMA assistant IS 'Vault: assistants and Proof records'")
    op.execute("REVOKE ALL ON SCHEMA assistant FROM PUBLIC")
    op.execute(TABLES)
    for table, columns in COMMENTS.items():
        for column, comment in columns.items():
            quoted = comment.replace("'", "''")
            op.execute(f"COMMENT ON COLUMN assistant.{table}.{column} IS '{quoted}'")
    op.execute(f"GRANT USAGE ON SCHEMA assistant TO {API}, {WORKER}")
    for table, (api, worker) in GRANTS.items():
        op.execute(f"GRANT {api.replace(' (', '(')} ON assistant.{table} TO {API}")
        op.execute(f"GRANT {worker} ON assistant.{table} TO {WORKER}")
        op.execute(f"ALTER TABLE assistant.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE assistant.{table} FORCE ROW LEVEL SECURITY")
        for name, command, role, rule in POLICIES[table]:
            op.execute(f"CREATE POLICY {name} ON assistant.{table} FOR {command} TO {role} {rule}")


def downgrade() -> None:
    op.execute("DROP SCHEMA assistant CASCADE")
