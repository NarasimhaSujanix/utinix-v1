"""governance: ChangeRequest, four-eyes approvals, policy values

Plan 03 §4.7 and I-9: a policy value changes only by applying an approved ChangeRequest. The API
has no write access to `policy_value`; `governance.apply_change_request()` is the only path, and
it writes the value and an audit outbox event in one transaction. The proposer never approves
(trigger), and an approver must hold the required role when approving (RLS).
"""

from __future__ import annotations

from alembic import op

revision: str = "0009_governance"
down_revision: str | None = "0008_conversation"

TABLES = r"""
-- `required` lists who must approve: admin roles only, each at least once. The proposer writes
-- it, so without this check a count of 0 (or the role 'member') would let them apply alone.
CREATE FUNCTION governance.valid_required(p jsonb) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT jsonb_typeof(p) = 'array' AND jsonb_array_length(p) BETWEEN 1 AND 5
       AND NOT EXISTS (
           SELECT 1 FROM jsonb_array_elements(p) e
            WHERE jsonb_typeof(e) <> 'object'
               OR NOT coalesce((e->>'role') = ANY (ARRAY['platform_admin', 'security_admin',
                                                'assistant_owner', 'knowledge_owner',
                                                'budget_owner']), false)
               OR coalesce(jsonb_typeof(e->'count'), 'missing') <> 'number'
               OR (e->>'count')::numeric NOT IN (1, 2, 3, 4, 5)) $$;
CREATE TABLE governance.change_request (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind ~ '^[a-z][a-z0-9_]{1,63}$'),
    target_ref text NOT NULL CHECK (length(target_ref) BETWEEN 1 AND 200),
    scope text NOT NULL DEFAULT 'org' CHECK (scope ~ '^[a-z][a-z0-9_:.-]{0,119}$'),
    diff jsonb NOT NULL CHECK (jsonb_typeof(diff) = 'object' AND diff ? 'after'),
    proposer_id uuid NOT NULL,
    reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 2000),
    required jsonb NOT NULL DEFAULT '[{"role": "platform_admin", "count": 1}]'
        CHECK (governance.valid_required(required)),
    proof_run_id uuid,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'proof_running',
        'proof_failed', 'rejected', 'expired', 'applied')),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT now() + interval '7 days',
    applied_at timestamptz,
    CHECK ((status = 'applied') = (applied_at IS NOT NULL)),
    CHECK (expires_at > created_at)
);
CREATE INDEX change_request_open ON governance.change_request (org_id, created_at)
    WHERE status IN ('pending', 'proof_running');
CREATE TABLE governance.change_approval (
    change_request_id uuid NOT NULL REFERENCES governance.change_request (id),
    org_id uuid NOT NULL,
    approver_id uuid NOT NULL,
    role text NOT NULL,
    decision text NOT NULL CHECK (decision IN ('approve', 'reject')),
    comment text CHECK (length(comment) <= 2000),
    decided_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (change_request_id, approver_id)
);
CREATE TABLE governance.policy_value (
    org_id uuid NOT NULL,
    key text NOT NULL CHECK (key ~ '^[a-z][a-z0-9_.]{1,119}$'),
    scope text NOT NULL,
    value jsonb NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    applied_cr_id uuid NOT NULL REFERENCES governance.change_request (id),
    applied_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, key, scope)
);
CREATE FUNCTION governance.reject_self_approval() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM governance.change_request
                WHERE id = NEW.change_request_id AND proposer_id = NEW.approver_id) THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'the proposer cannot approve (I-9)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM governance.change_request
                    WHERE id = NEW.change_request_id AND status IN ('pending', 'proof_running')
                      AND expires_at > now()) THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'change request is not open';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER change_approval_four_eyes BEFORE INSERT ON governance.change_approval
    FOR EACH ROW EXECUTE FUNCTION governance.reject_self_approval();

-- The only way a policy value changes. Owned by utinix_policy_writer, so the API needs no write
-- grant on policy_value; it checks the caller's org and the approvals itself.
CREATE FUNCTION governance.apply_change_request(p_id uuid) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    cr governance.change_request;
    need jsonb;
    v_version integer;
BEGIN
    SELECT * INTO cr FROM governance.change_request
     WHERE id = p_id AND org_id = ops.current_org() FOR UPDATE;
    IF NOT FOUND OR cr.status <> 'pending' OR cr.expires_at <= now() THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'change request is not applicable';
    END IF;
    IF EXISTS (SELECT 1 FROM governance.change_approval
                WHERE change_request_id = p_id AND decision = 'reject') THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'change request was rejected';
    END IF;
    FOR need IN SELECT jsonb_array_elements(cr.required) LOOP
        IF (SELECT count(*) FROM governance.change_approval
             WHERE change_request_id = p_id AND decision = 'approve'
               AND role = need->>'role') < coalesce((need->>'count')::int, 1) THEN
            RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'approvals are missing';
        END IF;
    END LOOP;
    INSERT INTO governance.policy_value AS p (org_id, key, scope, value, version, applied_cr_id)
    VALUES (cr.org_id, cr.target_ref, cr.scope, cr.diff->'after', 1, cr.id)
    ON CONFLICT (org_id, key, scope) DO UPDATE
       SET value = EXCLUDED.value, version = p.version + 1,
           applied_cr_id = EXCLUDED.applied_cr_id, applied_at = now()
    RETURNING version INTO v_version;
    UPDATE governance.change_request SET status = 'applied', applied_at = now() WHERE id = p_id;
    INSERT INTO ops.outbox (org_id, topic, payload)
    VALUES (cr.org_id, 'audit.change_request_applied', jsonb_build_object(
        'change_request_id', cr.id, 'kind', cr.kind, 'target_ref', cr.target_ref,
        'version', v_version, 'actor_id', ops.current_user_id()));
    RETURN v_version;
END $$;
"""

ID = "ORG: UUIDv7 identifier"
ORG_ID = "ORG: owning organisation; RLS key"
COMMENTS: dict[str, dict[str, str]] = {
    "change_request": {
        "id": ID, "org_id": ORG_ID,
        "kind": "ORG: what is changed (release_gate, shield_rail, retention, role_grant, ...)",
        "target_ref": "ORG: policy key or object changed", "scope": "ORG: org or narrower scope",
        "diff": "ORG: before and after values; no personal data",
        "proposer_id": "PER: admin who proposed the change", "reason": "ORG: why",
        "required": "ORG: approvals needed, [{role, count}]",
        "proof_run_id": "ORG: Proof run for gate-affecting kinds", "status": "ORG: lifecycle",
        "created_at": "AUD: proposal time", "expires_at": "ORG: proposal expiry (7 days)",
        "applied_at": "AUD: time applied",
    },
    "change_approval": {
        "change_request_id": "ORG: change request", "org_id": ORG_ID,
        "approver_id": "PER: approver; never the proposer (I-9)",
        "role": "ORG: role the approver acted in", "decision": "ORG: approve or reject",
        "comment": "ORG: approver note", "decided_at": "AUD: decision time",
    },
    "policy_value": {
        "org_id": ORG_ID, "key": "ORG: policy key (Appendix C)", "scope": "ORG: scope",
        "value": "ORG: current value, validated by contracts/policy", "version": "ORG: version",
        "applied_cr_id": "ORG: change request that set it", "applied_at": "AUD: time applied",
    },
}  # fmt: skip

ORG = "org_id = (SELECT ops.current_org())"
ADMINS = "'platform_admin', 'security_admin', 'assistant_owner', 'knowledge_owner'"
PROPOSERS = f"((SELECT ops.current_roles()) && ARRAY[{ADMINS}])"
READERS = f"((SELECT ops.current_roles()) && ARRAY[{ADMINS}, 'auditor'])"
WRITER = "utinix_policy_writer"  # owns apply_change_request(); no login, no other rights


def upgrade() -> None:
    op.execute("CREATE SCHEMA governance")
    op.execute("COMMENT ON SCHEMA governance IS 'Vault: change requests and policy values'")
    op.execute("REVOKE ALL ON SCHEMA governance FROM PUBLIC")
    op.execute(TABLES)
    for table, columns in COMMENTS.items():
        for column, comment in columns.items():
            quoted = comment.replace("'", "''")
            op.execute(f"COMMENT ON COLUMN governance.{table}.{column} IS '{quoted}'")

    op.execute("GRANT USAGE ON SCHEMA governance TO utinix_api")
    op.execute("REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA governance FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION governance.apply_change_request(uuid) TO utinix_api")
    op.execute("GRANT SELECT, INSERT, UPDATE (status, proof_run_id) "
               "ON governance.change_request TO utinix_api")  # fmt: skip
    op.execute("GRANT SELECT, INSERT ON governance.change_approval TO utinix_api")
    op.execute("GRANT SELECT ON governance.policy_value TO utinix_api")
    policies = {
        "change_request_read": ("change_request", "SELECT", f"USING ({ORG} AND {READERS})"),
        "change_request_propose": ("change_request", "INSERT", f"WITH CHECK ({ORG} AND {PROPOSERS}"
            " AND proposer_id = (SELECT ops.current_user_id()) AND status = 'pending')"),
        # Only an open request moves; a rejected, expired or failed one is never reopened.
        "change_request_status": ("change_request", "UPDATE", f"USING ({ORG} AND {PROPOSERS} "
            "AND status IN ('pending', 'proof_running')) "
            "WITH CHECK (status IN ('pending', 'proof_running', 'proof_failed', 'rejected', "
            "'expired'))"),
        "change_approval_read": ("change_approval", "SELECT", f"USING ({ORG} AND {READERS})"),
        "change_approval_decide": ("change_approval", "INSERT", f"WITH CHECK ({ORG} AND "
            "approver_id = (SELECT ops.current_user_id()) AND (SELECT ops.has_role(role)))"),
        "policy_value_read": ("policy_value", "SELECT", f"USING ({ORG})"),
    }  # fmt: skip
    for table in ("change_request", "change_approval", "policy_value"):
        op.execute(f"ALTER TABLE governance.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE governance.{table} FORCE ROW LEVEL SECURITY")
    for name, (table, command, rule) in policies.items():
        op.execute(f"CREATE POLICY {name} ON governance.{table} FOR {command} "
                   f"TO utinix_api {rule}")  # fmt: skip

    op.execute(
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{WRITER}') "  # noqa: S608 - constant role name
        f"THEN CREATE ROLE {WRITER} NOLOGIN; END IF; END $$"
    )
    op.execute(f"GRANT USAGE ON SCHEMA ops, governance TO {WRITER}")
    op.execute(f"GRANT EXECUTE ON FUNCTION ops.current_org(), ops.current_user_id(), "
               f"ops.uuid7() TO {WRITER}")  # fmt: skip
    op.execute(
        f"GRANT SELECT, UPDATE (status, applied_at) ON governance.change_request TO {WRITER}"
    )
    op.execute(f"GRANT SELECT ON governance.change_approval TO {WRITER}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON governance.policy_value TO {WRITER}")
    op.execute(f"GRANT INSERT ON ops.outbox TO {WRITER}")
    for table in ("change_request", "change_approval", "policy_value"):
        op.execute(f"CREATE POLICY {table}_apply ON governance.{table} TO {WRITER} "
                   f"USING ({ORG}) WITH CHECK ({ORG})")  # fmt: skip
    op.execute(f"CREATE POLICY outbox_policy_writer ON ops.outbox FOR INSERT TO {WRITER} "
               f"WITH CHECK ({ORG})")  # fmt: skip
    op.execute(f"ALTER FUNCTION governance.apply_change_request(uuid) OWNER TO {WRITER}")
    # The CHECK on `required` runs with the rights of whoever writes the row.
    op.execute(
        f"GRANT EXECUTE ON FUNCTION governance.valid_required(jsonb) TO utinix_api, {WRITER}"
    )


def downgrade() -> None:
    op.execute("DROP POLICY outbox_policy_writer ON ops.outbox")
    op.execute("DROP SCHEMA governance CASCADE")
    # Roles are cluster-wide and may be shared by other databases: the role stays, its rights go.
    op.execute(f"REVOKE ALL ON ops.outbox FROM {WRITER}")
    op.execute(f"REVOKE ALL ON ALL FUNCTIONS IN SCHEMA ops FROM {WRITER}")
    op.execute(f"REVOKE ALL ON SCHEMA ops FROM {WRITER}")
