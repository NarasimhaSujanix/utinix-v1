"""audit foundation: hash-chained audit events and roles (database utinix_audit)

AD-MO-05 audit log (180-day store, I-11). A trigger chains each event to the previous one of its
org (`seq`, `prev_hash`, `hash`), so an edited, deleted or reordered row breaks the chain and
`audit.verify_chain()` says where. Writers only INSERT; nobody may UPDATE, DELETE or TRUNCATE;
retention drops monthly partitions. Rows carry HMACs, codes and ids, never content (I-1).
"""

from __future__ import annotations

from alembic import op

revision: str = "a001_audit_foundation"
down_revision: str | None = None

ROLES = ("utinix_audit_writer", "utinix_auditor", "utinix_audit_chain")

DDL = r"""
CREATE SCHEMA audit;
REVOKE ALL ON SCHEMA audit FROM PUBLIC;
CREATE TABLE audit.chain_head (
    org_id uuid PRIMARY KEY,
    seq bigint NOT NULL CHECK (seq >= 0),
    hash text NOT NULL CHECK (hash ~ '^[0-9a-f]{64}$'),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE audit.audit_event (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    at timestamptz NOT NULL DEFAULT now(),
    seq bigint NOT NULL DEFAULT 0,
    actor_kind text NOT NULL CHECK (actor_kind IN ('user', 'service', 'system')),
    actor_hmac text CHECK (actor_hmac ~ '^[A-Za-z0-9_=+/-]{16,128}$'),
    action text NOT NULL CHECK (action ~ '^[a-z][a-z0-9_.]{1,79}$'),
    object_type text NOT NULL CHECK (object_type ~ '^[a-z][a-z0-9_.]{1,63}$'),
    object_id text CHECK (length(object_id) <= 200),
    outcome text NOT NULL CHECK (outcome IN ('success', 'denied', 'failure')),
    request_id uuid,
    details jsonb NOT NULL DEFAULT '{}'
        CHECK (jsonb_typeof(details) = 'object' AND pg_column_size(details) <= 4096),
    prev_hash text NOT NULL DEFAULT '',
    hash text NOT NULL DEFAULT '',
    PRIMARY KEY (id, at),
    CHECK ((actor_kind = 'user') = (actor_hmac IS NOT NULL))
) PARTITION BY RANGE (at);
CREATE TABLE audit.audit_event_default PARTITION OF audit.audit_event DEFAULT;
CREATE INDEX audit_event_chain ON audit.audit_event (org_id, seq);
CREATE INDEX audit_event_object ON audit.audit_event (org_id, object_type, object_id, at);
-- Canonical form: a JSON array, so no field can smuggle a separator into its neighbour.
CREATE FUNCTION audit.event_hash(e audit.audit_event) RETURNS text
LANGUAGE sql IMMUTABLE SET search_path = pg_catalog AS $$
    SELECT encode(sha256(convert_to(jsonb_build_array(
        e.prev_hash, e.org_id, e.seq, (extract(epoch FROM e.at) * 1000000)::bigint, e.actor_kind,
        e.actor_hmac, e.action, e.object_type, e.object_id, e.outcome, e.request_id, e.details
    )::text, 'UTF8')), 'hex') $$;

-- Writers may give the time an event happened (an outbox drain runs late), but not a time that
-- puts it in another retention window: at most 30 days back, never ahead of the clock.
CREATE FUNCTION audit.check_event_time(p_at timestamptz) RETURNS void
LANGUAGE plpgsql STABLE SET search_path = pg_catalog AS $$
BEGIN
    IF p_at > clock_timestamp() + interval '5 minutes'
       OR p_at < clock_timestamp() - interval '30 days' THEN
        RAISE EXCEPTION USING ERRCODE = '22023',
            MESSAGE = 'audit event time must be within the last 30 days and not in the future';
    END IF;
END $$;

CREATE FUNCTION audit.chain_event() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE head audit.chain_head;
BEGIN
    PERFORM audit.check_event_time(NEW.at);
    INSERT INTO audit.chain_head (org_id, seq, hash) VALUES (NEW.org_id, 0, repeat('0', 64))
    ON CONFLICT (org_id) DO NOTHING;
    SELECT * INTO head FROM audit.chain_head WHERE org_id = NEW.org_id FOR UPDATE;
    NEW.seq := head.seq + 1;
    NEW.prev_hash := head.hash;
    NEW.hash := audit.event_hash(NEW);
    UPDATE audit.chain_head SET seq = NEW.seq, hash = NEW.hash, updated_at = now()
     WHERE org_id = NEW.org_id;
    RETURN NEW;
END $$;
CREATE TRIGGER audit_event_chain BEFORE INSERT ON audit.audit_event
    FOR EACH ROW EXECUTE FUNCTION audit.chain_event();

CREATE FUNCTION audit.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION USING ERRCODE = '42501',
        MESSAGE = 'audit rows are append-only; retention drops whole partitions';
END $$;
CREATE TRIGGER audit_event_append_only BEFORE UPDATE OR DELETE ON audit.audit_event
    FOR EACH ROW EXECUTE FUNCTION audit.refuse_change();
CREATE TRIGGER audit_event_no_truncate BEFORE TRUNCATE ON audit.audit_event
    FOR EACH STATEMENT EXECUTE FUNCTION audit.refuse_change();

-- First broken sequence number for an org, or NULL when the whole chain and its head check out.
CREATE FUNCTION audit.verify_chain(p_org uuid) RETURNS bigint
LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    e audit.audit_event;
    expected_prev text := repeat('0', 64);
    expected_seq bigint := 1;
BEGIN
    IF p_org IS DISTINCT FROM nullif(current_setting('app.org_id', true), '')::uuid THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'verify_chain: only for your own org';
    END IF;
    FOR e IN SELECT * FROM audit.audit_event WHERE org_id = p_org ORDER BY seq LOOP
        IF e.seq <> expected_seq OR e.prev_hash <> expected_prev
           OR e.hash <> audit.event_hash(e) THEN
            RETURN expected_seq;
        END IF;
        expected_prev := e.hash;
        expected_seq := e.seq + 1;
    END LOOP;
    IF EXISTS (SELECT 1 FROM audit.chain_head h WHERE h.org_id = p_org
                AND (h.seq <> expected_seq - 1 OR h.hash <> expected_prev)) THEN
        RETURN expected_seq;  -- rows after the last one we saw were removed
    END IF;
    RETURN NULL;
END $$;

CREATE FUNCTION audit.ensure_month_partitions(p_table text, p_from date, p_months int)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    v_start date := date_trunc('month', p_from)::date;
    v_created integer := 0;
    v_name text;
BEGIN
    IF p_table NOT IN ('audit.audit_event') THEN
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
SELECT audit.ensure_month_partitions('audit.audit_event', (now() - interval '1 month')::date, 5);
"""

COMMENTS: dict[str, dict[str, str]] = {
    "chain_head": {
        "org_id": "ORG: organisation", "seq": "AUD: last sequence number",
        "hash": "AUD: hash of the last event; signed heads are exported from here",
        "updated_at": "AUD: last append",
    },
    "audit_event": {
        "id": "AUD: identifier", "org_id": "ORG: organisation; RLS key",
        "at": "AUD: when it happened; partition key", "seq": "AUD: position in the org's chain",
        "actor_kind": "AUD: user, service or system",
        "actor_hmac": "PER: keyed hash of the acting user; not reversible without the key",
        "action": "AUD: what was done, e.g. change_request.applied",
        "object_type": "AUD: kind of object acted on", "object_id": "AUD: object id",
        "outcome": "AUD: success, denied or failure", "request_id": "AUD: request id",
        "details": "AUD: codes and ids only, never content (I-1)",
        "prev_hash": "AUD: hash of the previous event", "hash": "AUD: hash of this event",
    },
}  # fmt: skip

ORG = "org_id = nullif(current_setting('app.org_id', true), '')::uuid"


def upgrade() -> None:
    for role in ROLES:
        op.execute(
            f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') "  # noqa: S608 - constant role names
            f"THEN CREATE ROLE {role} NOLOGIN; END IF; END $$"
        )
    op.execute(DDL)
    for table, columns in COMMENTS.items():
        for column, comment in columns.items():
            quoted = comment.replace("'", "''")
            op.execute(f"COMMENT ON COLUMN audit.{table}.{column} IS '{quoted}'")

    op.execute("REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA audit FROM PUBLIC")
    op.execute("GRANT USAGE ON SCHEMA audit TO utinix_audit_writer, utinix_auditor, "
               "utinix_audit_chain")  # fmt: skip
    op.execute("GRANT SELECT, INSERT, UPDATE ON audit.chain_head TO utinix_audit_chain")
    op.execute("GRANT EXECUTE ON FUNCTION audit.event_hash(audit.audit_event) "
               "TO utinix_audit_chain, utinix_auditor")  # fmt: skip
    op.execute("ALTER FUNCTION audit.chain_event() OWNER TO utinix_audit_chain")
    op.execute("GRANT INSERT ON audit.audit_event TO utinix_audit_writer")
    op.execute("GRANT EXECUTE ON FUNCTION audit.ensure_month_partitions(text, date, int) "
               "TO utinix_audit_writer")  # fmt: skip
    op.execute("GRANT SELECT ON ALL TABLES IN SCHEMA audit TO utinix_auditor")
    op.execute("GRANT EXECUTE ON FUNCTION audit.verify_chain(uuid) TO utinix_auditor")
    # chain_head: the chain trigger's role keeps it; auditors see only their own org's head.
    op.execute("GRANT EXECUTE ON FUNCTION audit.check_event_time(timestamptz) "
               "TO utinix_audit_chain, utinix_audit_writer")  # fmt: skip
    op.execute("ALTER TABLE audit.chain_head ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE audit.chain_head FORCE ROW LEVEL SECURITY")
    op.execute("CREATE POLICY chain_head_chain ON audit.chain_head TO utinix_audit_chain "
               "USING (true) WITH CHECK (true)")  # fmt: skip
    op.execute(f"CREATE POLICY chain_head_read ON audit.chain_head FOR SELECT "
               f"TO utinix_auditor USING ({ORG})")  # fmt: skip
    for table in ("audit_event",):
        op.execute(f"ALTER TABLE audit.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE audit.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {table}_write ON audit.{table} FOR INSERT "
                   f"TO utinix_audit_writer WITH CHECK ({ORG})")  # fmt: skip
        op.execute(f"CREATE POLICY {table}_read ON audit.{table} FOR SELECT "
                   f"TO utinix_auditor USING ({ORG})")  # fmt: skip


def downgrade() -> None:
    op.execute("DROP SCHEMA audit CASCADE")
    # Roles are cluster-wide and may be shared by other databases: they are left in place.
