"""tool-call audit (CO-10): one append-only row per agent tool call, arguments as a digest only

Same rules as audit_event: writers INSERT for their own org, auditors read it, nobody updates,
deletes or truncates, and 180-day retention drops monthly partitions. The arguments are stored
as a SHA-256, so an investigator can match a known call without the table holding its content.
"""

from __future__ import annotations

from alembic import op

revision: str = "a002_tool_call_audit"
down_revision: str | None = "a001_audit_foundation"

DDL = r"""
CREATE TABLE audit.tool_call_audit (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    at timestamptz NOT NULL DEFAULT now(),
    run_id uuid NOT NULL,
    tool text NOT NULL CHECK (tool ~ '^[a-z][a-z0-9_.]{1,79}$'),
    args_sha256 text NOT NULL CHECK (args_sha256 ~ '^[0-9a-f]{64}$'),
    outcome text NOT NULL CHECK (outcome IN ('success', 'denied', 'failure', 'timeout')),
    latency_ms integer NOT NULL CHECK (latency_ms >= 0),
    actor_hmac text CHECK (actor_hmac ~ '^[A-Za-z0-9_=+/-]{16,128}$'),
    PRIMARY KEY (id, at)
) PARTITION BY RANGE (at);
CREATE TABLE audit.tool_call_audit_default PARTITION OF audit.tool_call_audit DEFAULT;
CREATE INDEX tool_call_audit_run ON audit.tool_call_audit (org_id, run_id, at);
CREATE FUNCTION audit.check_row_time() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM audit.check_event_time(NEW.at);
    RETURN NEW;
END $$;
CREATE TRIGGER tool_call_time BEFORE INSERT ON audit.tool_call_audit
    FOR EACH ROW EXECUTE FUNCTION audit.check_row_time();
CREATE TRIGGER tool_call_append_only BEFORE UPDATE OR DELETE ON audit.tool_call_audit
    FOR EACH ROW EXECUTE FUNCTION audit.refuse_change();
CREATE TRIGGER tool_call_no_truncate BEFORE TRUNCATE ON audit.tool_call_audit
    FOR EACH STATEMENT EXECUTE FUNCTION audit.refuse_change();
"""

COMMENTS = {
    "id": "AUD: identifier", "org_id": "ORG: organisation; RLS key",
    "at": "AUD: call time; partition key", "run_id": "AUD: agent run",
    "tool": "AUD: tool name", "args_sha256": "AUD: digest of the arguments, not the arguments",
    "outcome": "AUD: success, denied, failure or timeout", "latency_ms": "AUD: duration",
    "actor_hmac": "PER: keyed hash of the user the run acts for",
}  # fmt: skip

ORG = "org_id = nullif(current_setting('app.org_id', true), '')::uuid"
PARTITION_FN = "audit.ensure_month_partitions(text,date,int)"
OLD_LIST, NEW_LIST = "('audit.audit_event')", "('audit.audit_event', 'audit.tool_call_audit')"


def _swap_allow_list(old: str, new: str) -> None:
    """Re-create the partition helper with another allow-list, keeping the rest as it is."""
    old_sql, new_sql = old.replace("'", "''"), new.replace("'", "''")
    op.execute(
        f"DO $$ BEGIN EXECUTE replace(pg_get_functiondef('{PARTITION_FN}'::regprocedure), "
        f"'{old_sql}', '{new_sql}'); END $$"
    )


def upgrade() -> None:
    op.execute(DDL)
    for column, comment in COMMENTS.items():
        op.execute(f"COMMENT ON COLUMN audit.tool_call_audit.{column} IS '{comment}'")
    _swap_allow_list(OLD_LIST, NEW_LIST)
    op.execute(
        "SELECT audit.ensure_month_partitions('audit.tool_call_audit', "
        "(now() - interval '1 month')::date, 5)"
    )
    op.execute("GRANT INSERT ON audit.tool_call_audit TO utinix_audit_writer")
    op.execute("GRANT SELECT ON audit.tool_call_audit TO utinix_auditor")
    op.execute("ALTER TABLE audit.tool_call_audit ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE audit.tool_call_audit FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tool_call_audit_write ON audit.tool_call_audit FOR INSERT "
        f"TO utinix_audit_writer WITH CHECK ({ORG})"
    )
    op.execute(
        "CREATE POLICY tool_call_audit_read ON audit.tool_call_audit FOR SELECT "
        f"TO utinix_auditor USING ({ORG})"
    )


def downgrade() -> None:
    _swap_allow_list(NEW_LIST, OLD_LIST)
    op.execute("DROP TABLE audit.tool_call_audit")
    op.execute("DROP FUNCTION audit.check_row_time()")
