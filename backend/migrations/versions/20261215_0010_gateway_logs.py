"""gateway register and request log (Conduit), Shield decision log

AD-MD-01 model register, AD-GW-02 routes (one read-only `general` route in P0), AD-GW-10 request
log shaped exactly like `conduit.ports.GatewayRequestRecord`, and AD-SF-11 Shield decision log.
Both logs are append-only, carry no content (I-1) and are partitioned by month so 180-day
retention (I-11) drops whole partitions.
"""

from __future__ import annotations

from alembic import op

revision: str = "0010_gateway_logs"
down_revision: str | None = "0009_governance"

OUTCOMES = (
    "ok",
    "unauthenticated",
    "invalid_request",
    "request_too_large",
    "forbidden",
    "policy_unavailable",
    "rate_limited",
    "overloaded",
    "circuit_open",
    "timeout",
    "unavailable",
    "bad_output",
    "cancelled",
    "error",
)  # fmt: skip — keep in step with conduit.ports.GatewayOutcome (a test checks)

TABLES = f"""
CREATE TABLE gateway.model_register (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    alias text NOT NULL CHECK (alias ~ '^[a-z][a-z0-9_.-]{{1,63}}$'),
    kind text NOT NULL CHECK (kind IN ('reason', 'embed', 'rerank', 'guard', 'ocr')),
    served_model text NOT NULL CHECK (length(served_model) BETWEEN 1 AND 200),
    digest text CHECK (digest ~ '^sha256:[0-9a-f]{{64}}$'),
    licence text CHECK (length(licence) <= 60),
    status text NOT NULL DEFAULT 'candidate' CHECK (status IN ('candidate', 'active', 'retired')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, alias)
);
CREATE TABLE gateway.model_route (
    id uuid PRIMARY KEY DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    name text NOT NULL CHECK (name ~ '^[a-z][a-z0-9_-]{{1,63}}$'),
    alias text NOT NULL,
    enabled boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, name),
    FOREIGN KEY (org_id, alias) REFERENCES gateway.model_register (org_id, alias)
);
CREATE TRIGGER model_register_updated_at BEFORE UPDATE ON gateway.model_register
    FOR EACH ROW EXECUTE FUNCTION ops.set_updated_at();
CREATE TABLE gateway.gateway_request (
    request_id uuid NOT NULL,
    org_id uuid NOT NULL,
    started_at timestamptz NOT NULL,
    route text NOT NULL CHECK (length(route) BETWEEN 1 AND 64),
    alias text NOT NULL CHECK (length(alias) BETWEEN 1 AND 64),
    model text CHECK (length(model) <= 200),
    user_hmac text NOT NULL CHECK (user_hmac ~ '^[A-Za-z0-9_=+/-]{{16,128}}$'),
    department text CHECK (length(department) <= 120),
    reserved_tokens integer NOT NULL CHECK (reserved_tokens >= 0),
    prompt_tokens integer NOT NULL CHECK (prompt_tokens >= 0),
    completion_tokens integer NOT NULL CHECK (completion_tokens >= 0),
    latency_ms integer NOT NULL CHECK (latency_ms >= 0),
    first_token_ms integer CHECK (first_token_ms >= 0),
    outcome text NOT NULL CHECK (outcome IN ({", ".join(f"'{o}'" for o in OUTCOMES)})),
    PRIMARY KEY (request_id, started_at)
) PARTITION BY RANGE (started_at);
CREATE TABLE gateway.gateway_request_default PARTITION OF gateway.gateway_request DEFAULT;
CREATE INDEX gateway_request_time ON gateway.gateway_request (org_id, started_at);
CREATE INDEX gateway_request_user ON gateway.gateway_request (org_id, user_hmac, started_at);

CREATE TABLE governance.shield_decision (
    id uuid NOT NULL DEFAULT ops.uuid7(),
    org_id uuid NOT NULL,
    at timestamptz NOT NULL DEFAULT now(),
    request_id uuid NOT NULL,
    stage text NOT NULL CHECK (stage IN ('ingress', 'pre_model', 'post_model', 'tool_output')),
    rule text NOT NULL CHECK (rule ~ '^[a-z][a-z0-9_.]{{1,79}}$'),
    action text NOT NULL CHECK (action IN ('mask', 'block', 'flag', 'log')),
    mode text NOT NULL CHECK (mode IN ('enforce', 'shadow', 'log_only')),
    score numeric(5, 4) CHECK (score BETWEEN 0 AND 1),
    rule_version text CHECK (length(rule_version) <= 60),
    PRIMARY KEY (id, at)
) PARTITION BY RANGE (at);
CREATE TABLE governance.shield_decision_default
    PARTITION OF governance.shield_decision DEFAULT;
CREATE INDEX shield_decision_rule ON governance.shield_decision (org_id, rule, at);
"""

ID = "ORG: UUIDv7 identifier"
ORG_ID = "ORG: owning organisation; RLS key"
COMMENTS: dict[str, dict[str, str]] = {
    "gateway.model_register": {
        "id": ID, "org_id": ORG_ID, "alias": "ORG: model alias callers use",
        "kind": "ORG: reason, embed, rerank, guard or ocr",
        "served_model": "ORG: served model id", "digest": "ORG: weights digest",
        "licence": "ORG: licence id (ADR 0002)", "status": "ORG: candidate, active or retired",
        "created_at": "ORG: registration time", "updated_at": "ORG: last change",
    },
    "gateway.model_route": {
        "id": ID, "org_id": ORG_ID, "name": "ORG: route name (P0: general)",
        "alias": "ORG: model alias the route serves", "enabled": "ORG: whether the route serves",
        "created_at": "ORG: creation time",
    },
    "gateway.gateway_request": {
        "request_id": "ORG: request id joining logs and traces", "org_id": ORG_ID,
        "started_at": "AUD: request start; partition key", "route": "ORG: route",
        "alias": "ORG: model alias", "model": "ORG: served model id",
        "user_hmac": "PER: keyed hash of the caller; not reversible without the key",
        "department": "ORG: caller's department", "reserved_tokens": "ORG: tokens reserved",
        "prompt_tokens": "ORG: prompt tokens", "completion_tokens": "ORG: completion tokens",
        "latency_ms": "ORG: total time", "first_token_ms": "ORG: time to first token",
        "outcome": "ORG: outcome class",
    },
    "governance.shield_decision": {
        "id": ID, "org_id": ORG_ID, "at": "AUD: decision time; partition key",
        "request_id": "ORG: request id", "stage": "ORG: where the rail ran",
        "rule": "ORG: rule or rail id", "action": "ORG: mask, block, flag or log",
        "mode": "ORG: enforce, shadow or log-only", "score": "ORG: classifier score",
        "rule_version": "ORG: rule or model version",
    },
}  # fmt: skip

ORG = "org_id = (SELECT ops.current_org())"


def roles(*names: str) -> str:
    return f"((SELECT ops.current_roles()) && ARRAY[{', '.join(repr(n) for n in names)}])"


POLICIES = {
    "gateway.model_register": {
        "model_register_read": ("SELECT", "utinix_api", f"USING ({ORG})"),
        "model_register_sync": ("ALL", "utinix_worker", f"USING ({ORG}) WITH CHECK ({ORG})"),
    },
    "gateway.model_route": {
        "model_route_read": ("SELECT", "utinix_api", f"USING ({ORG})"),
        "model_route_sync": ("ALL", "utinix_worker", f"USING ({ORG}) WITH CHECK ({ORG})"),
    },
    "gateway.gateway_request": {
        "gateway_request_write": ("INSERT", "utinix_api", f"WITH CHECK ({ORG})"),
        "gateway_request_read": ("SELECT", "utinix_api",
            f"USING ({ORG} AND {roles('platform_admin', 'budget_owner', 'auditor')})"),
    },
    "governance.shield_decision": {
        "shield_decision_write": ("INSERT", "utinix_api", f"WITH CHECK ({ORG})"),
        "shield_decision_read": ("SELECT", "utinix_api",
            f"USING ({ORG} AND {roles('security_admin', 'auditor')})"),
    },
}  # fmt: skip
GRANTS = {
    "gateway.model_register": ("SELECT", "SELECT, INSERT, UPDATE"),
    "gateway.model_route": ("SELECT", "SELECT, INSERT, UPDATE"),
    "gateway.gateway_request": ("SELECT, INSERT", None),
    "governance.shield_decision": ("SELECT, INSERT", None),
}
PARTITIONED = ("gateway.gateway_request", "governance.shield_decision")
PARTITION_FN = "ops.ensure_month_partitions(text,date,int)"
OLD_LIST = "('conversation.message')"
NEW_LIST = "('conversation.message', 'gateway.gateway_request', 'governance.shield_decision')"


def _swap_allow_list(old: str, new: str) -> None:
    """Re-create the partition helper with another allow-list, keeping the rest as it is."""
    old_sql, new_sql = old.replace("'", "''"), new.replace("'", "''")
    op.execute(
        f"DO $$ BEGIN EXECUTE replace(pg_get_functiondef('{PARTITION_FN}'::regprocedure), "
        f"'{old_sql}', '{new_sql}'); END $$"
    )


def upgrade() -> None:
    op.execute("CREATE SCHEMA gateway")
    op.execute("COMMENT ON SCHEMA gateway IS 'Vault for Conduit: models, routes, request log'")
    op.execute("REVOKE ALL ON SCHEMA gateway FROM PUBLIC")
    op.execute(TABLES)
    for table, columns in COMMENTS.items():
        for column, comment in columns.items():
            quoted = comment.replace("'", "''")
            op.execute(f"COMMENT ON COLUMN {table}.{column} IS '{quoted}'")
    _swap_allow_list(OLD_LIST, NEW_LIST)
    for table in PARTITIONED:
        op.execute(f"SELECT ops.ensure_month_partitions('{table}', "
                   "(now() - interval '1 month')::date, 5)")  # fmt: skip

    op.execute("GRANT USAGE ON SCHEMA gateway TO utinix_api, utinix_worker")
    for table, (api, worker) in GRANTS.items():
        op.execute(f"GRANT {api} ON {table} TO utinix_api")
        if worker:
            op.execute(f"GRANT {worker} ON {table} TO utinix_worker")
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        for name, (command, role, rule) in POLICIES[table].items():
            op.execute(f"CREATE POLICY {name} ON {table} FOR {command} TO {role} {rule}")


def downgrade() -> None:
    _swap_allow_list(NEW_LIST, OLD_LIST)
    op.execute("DROP TABLE governance.shield_decision")
    op.execute("DROP SCHEMA gateway CASCADE")
