"""SIEM shipping: a cursor per org, a shipper role, and retention that waits for the SIEM

CERT-In (I-11) wants the audit trail in the customer's security monitoring. The shipper
(`utinix_audit_shipper`, no login; a shipper login is a member) reads `audit_event` in `seq` order
and remembers the last `seq` the SIEM accepted in `audit.siem_cursor`. When the SIEM is down the
cursor stops and the rows wait here: Postgres is the buffer, so there is no second queue to lose.

The cursor only moves forward. Once an org has a cursor, retention refuses to drop a month that
still holds rows the SIEM has not been sent, so an outage longer than the retention window can
never lose evidence silently.
"""

from __future__ import annotations

from alembic import op

revision: str = "a004_siem_cursor"
down_revision: str | None = "a003_audit_retention"

ROLE = "utinix_audit_shipper"
ORG = "org_id = nullif(current_setting('app.org_id', true), '')::uuid"

DDL = r"""
CREATE TABLE audit.siem_cursor (
    org_id uuid PRIMARY KEY,
    seq bigint NOT NULL DEFAULT 0 CHECK (seq >= 0),
    sent_at timestamptz,
    failed_at timestamptz,
    last_error_code text CHECK (last_error_code ~ '^[a-z][a-z0-9_]{0,39}$'),
    updated_at timestamptz NOT NULL DEFAULT now()
);
COMMENT ON COLUMN audit.siem_cursor.org_id IS 'ORG: organisation; RLS key';
COMMENT ON COLUMN audit.siem_cursor.seq IS 'AUD: last audit_event seq the SIEM was sent';
COMMENT ON COLUMN audit.siem_cursor.sent_at IS 'AUD: when the cursor last moved';
COMMENT ON COLUMN audit.siem_cursor.failed_at IS 'AUD: when sending last failed';
COMMENT ON COLUMN audit.siem_cursor.last_error_code IS 'AUD: code of the last failure, never text';
COMMENT ON COLUMN audit.siem_cursor.updated_at IS 'AUD: last change';

CREATE FUNCTION audit.siem_cursor_forward() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF NEW.seq < OLD.seq THEN
        RAISE EXCEPTION USING ERRCODE = '22023',
            MESSAGE = 'siem cursor only moves forward; resend by replaying from the SIEM side';
    END IF;
    NEW.updated_at := now();
    RETURN NEW;
END $$;
CREATE TRIGGER siem_cursor_forward BEFORE UPDATE ON audit.siem_cursor
    FOR EACH ROW EXECUTE FUNCTION audit.siem_cursor_forward();
CREATE TRIGGER siem_cursor_no_delete BEFORE DELETE OR TRUNCATE ON audit.siem_cursor
    FOR EACH STATEMENT EXECUTE FUNCTION audit.refuse_change();
"""

DROP_FN = "audit.drop_month_partitions_before(text,date)"
GUARD_OLD = (
    "    v_dropped integer := 0;\n",
    "            EXECUTE format('DROP TABLE %s', v_child);\n",
)
GUARD_NEW = (
    "    v_dropped integer := 0;\n    v_unsent boolean;\n",
    "            IF p_table = 'audit.audit_event' THEN\n"
    "                EXECUTE format('SELECT EXISTS (SELECT 1 FROM %s e JOIN audit.siem_cursor s '\n"
    "                    'USING (org_id) WHERE e.seq > s.seq)', v_child) INTO v_unsent;\n"
    "                IF v_unsent THEN\n"
    "                    RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = format(\n"
    "                        'retention: %s holds rows the SIEM has not been sent', v_child);\n"
    "                END IF;\n"
    "            END IF;\n"
    "            EXECUTE format('DROP TABLE %s', v_child);\n",
)


def _lit(value: str) -> str:
    return "E'" + value.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n") + "'"


def _patch(fn: str, old: tuple[str, ...], new: tuple[str, ...]) -> None:
    """Rewrite part of a function in place, failing loudly if the text to replace is not there."""
    sql = f"pg_get_functiondef('{fn}'::regprocedure)"
    for a in old:
        op.execute(
            f"DO $$ BEGIN IF position({_lit(a)} IN pg_get_functiondef('{fn}'::regprocedure)) = 0 "
            f"THEN RAISE EXCEPTION 'patch target missing in {fn}'; END IF; END $$"
        )
    for a, b in zip(old, new, strict=True):
        sql = f"replace({sql}, {_lit(a)}, {_lit(b)})"
    op.execute(f"DO $$ BEGIN EXECUTE {sql}; END $$")


def upgrade() -> None:
    op.execute(
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') "  # noqa: S608 - constant role name
        f"THEN CREATE ROLE {ROLE} NOLOGIN; END IF; END $$"
    )
    op.execute(DDL)
    _patch(DROP_FN, GUARD_OLD, GUARD_NEW)

    op.execute(f"GRANT USAGE ON SCHEMA audit TO {ROLE}")
    op.execute(f"GRANT SELECT ON audit.audit_event TO {ROLE}")
    op.execute(f"CREATE POLICY audit_event_ship ON audit.audit_event FOR SELECT TO {ROLE} "
               f"USING ({ORG})")  # fmt: skip
    # The shipper serves every org, so it may list the orgs that have a chain and their heads.
    op.execute(f"GRANT SELECT ON audit.chain_head TO {ROLE}")
    op.execute(f"CREATE POLICY chain_head_ship ON audit.chain_head FOR SELECT TO {ROLE} "
               "USING (true)")  # fmt: skip
    # Rows retention removed before an org had a cursor can never be sent: start after them.
    op.execute(f"GRANT SELECT ON audit.chain_anchor TO {ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON audit.siem_cursor TO {ROLE}")
    op.execute("GRANT SELECT ON audit.siem_cursor TO utinix_auditor")
    # ENABLE without FORCE: the retention function (SECURITY DEFINER, run as the owner) must see
    # every org's cursor to know what is unsent; everyone else is limited to the org they set.
    op.execute("ALTER TABLE audit.siem_cursor ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY siem_cursor_ship ON audit.siem_cursor TO {ROLE} "
               f"USING ({ORG}) WITH CHECK ({ORG})")  # fmt: skip
    op.execute(f"CREATE POLICY siem_cursor_read ON audit.siem_cursor FOR SELECT "
               f"TO utinix_auditor USING ({ORG})")  # fmt: skip


def downgrade() -> None:
    _patch(DROP_FN, GUARD_NEW, GUARD_OLD)
    op.execute("DROP POLICY chain_head_ship ON audit.chain_head")
    op.execute("DROP POLICY audit_event_ship ON audit.audit_event")
    op.execute("DROP TABLE audit.siem_cursor")
    op.execute("DROP FUNCTION audit.siem_cursor_forward()")
    op.execute(f"REVOKE ALL ON audit.chain_head, audit.chain_anchor, audit.audit_event "
               f"FROM {ROLE}")  # fmt: skip
    op.execute(f"REVOKE ALL ON SCHEMA audit FROM {ROLE}")
    # Roles are cluster-wide and may be shared by other databases: the role stays.
