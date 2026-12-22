"""Weave's replay buffer and workflow log: conversation.message_event, conversation.workflow_step

#306, for Weave Stage 5C (reconnect, feedback, thread list) and Stage 8 (durable workflows).

**message_event** is a short replay buffer: a stream reader that lost the socket resumes from
`Last-Event-ID` (= `seq`) instead of losing the answer. `message_id` is the id the SSE events
carry (the request id Weave stores on the message rows), not `conversation.message.id`: events
are written while the answer streams, before its message row exists. So a row hangs off its
chat (FK, cascade) and RLS goes through the chat. An event is visible for five minutes only, in
the policy itself, so expiry never waits for the reaper; `ops.reap_message_events()`
(worker) then deletes the expired rows.

**workflow_step** is an append-only, idempotent log: `(workflow_id, step_key)` is the primary
key, so a retried step is a no-op insert (`ON CONFLICT DO NOTHING`). Kept 180 days (I-11);
`ops.reap_workflow_steps(cutoff)` (worker) refuses any cutoff inside that floor. Not
partitioned: a partitioned table cannot keep `(workflow_id, step_key)` unique without the
partition key, and that uniqueness is the contract. `workflow_id` gains its FK when the
`workflow` table lands (Stage 8).

Payloads are JSON Weave has already authored and masked at ingress (I-6); column names carry no
content (I-1). Each person reads and writes only their own rows (I-5); no update, no delete.
"""

from __future__ import annotations

from alembic import op

revision: str = "0019_weave_events"
down_revision: str | None = "0018_tool_policy"
branch_labels: str | None = None
depends_on: str | None = None

SSE_TYPES = (
    "message.started", "message.completed", "message.stopped", "error", "thinking.delta",
    "text.delta", "block", "citation", "tool.started", "tool.finished", "research.step",
    "heartbeat",
)  # fmt: skip  # contracts/sse/events.schema.json; mirrored by utinix.vault.ports
STEP_TYPES = (
    "classify", "rewrite", "route", "retrieve", "generate", "verify", "tool_call", "approval",
    "feedback",
)  # fmt: skip
STEP_KEY = "^[a-z0-9][a-z0-9_.:-]{0,127}$"
EVENT_BYTES = 65536
STEP_BYTES = 262144


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


OWN = "org_id = (SELECT ops.current_org()) AND user_id = (SELECT ops.current_user_id())"
LIVE_CHAT = "chat_id IN (SELECT c.id FROM conversation.chat c WHERE c.deleted_at IS NULL)"
FRESH = "created_at > now() - interval '5 minutes'"

UPGRADE = f"""
CREATE TABLE conversation.message_event (
    message_id uuid NOT NULL,
    seq bigint NOT NULL CHECK (seq >= 0),
    org_id uuid NOT NULL,
    user_id uuid NOT NULL,
    chat_id uuid NOT NULL REFERENCES conversation.chat (id) ON DELETE CASCADE,
    event_type text NOT NULL CHECK (event_type IN ({_in(SSE_TYPES)})),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'
                                  AND octet_length(payload::text) <= {EVENT_BYTES}),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (message_id, seq)
);
CREATE INDEX message_event_expiry ON conversation.message_event (created_at);

CREATE TABLE conversation.workflow_step (
    workflow_id uuid NOT NULL,
    step_key text NOT NULL CHECK (step_key ~ '{STEP_KEY}'),
    org_id uuid NOT NULL,
    user_id uuid NOT NULL,
    step_type text NOT NULL CHECK (step_type IN ({_in(STEP_TYPES)})),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'
                                  AND octet_length(payload::text) <= {STEP_BYTES}),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workflow_id, step_key)
);
CREATE INDEX workflow_step_expiry ON conversation.workflow_step (created_at);

-- No created_at in the insert grant: the server's clock decides expiry and retention.
GRANT SELECT, INSERT (message_id, seq, org_id, user_id, chat_id, event_type, payload)
    ON conversation.message_event TO utinix_api;
GRANT SELECT, INSERT (workflow_id, step_key, org_id, user_id, step_type, payload)
    ON conversation.workflow_step TO utinix_api;
ALTER TABLE conversation.message_event ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversation.message_event FORCE ROW LEVEL SECURITY;
ALTER TABLE conversation.workflow_step ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversation.workflow_step FORCE ROW LEVEL SECURITY;
CREATE POLICY message_event_read ON conversation.message_event FOR SELECT TO utinix_api
    USING ({OWN} AND {LIVE_CHAT} AND {FRESH});
CREATE POLICY message_event_add ON conversation.message_event FOR INSERT TO utinix_api
    WITH CHECK ({OWN} AND {LIVE_CHAT});
CREATE POLICY workflow_step_own ON conversation.workflow_step TO utinix_api
    USING ({OWN}) WITH CHECK ({OWN});

-- Deletes replay events past their five minutes (already invisible). Returns how many.
CREATE FUNCTION ops.reap_message_events() RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE v_count integer;
BEGIN
    DELETE FROM conversation.message_event WHERE created_at < now() - interval '5 minutes';
    GET DIAGNOSTICS v_count = ROW_COUNT;
    RETURN v_count;
END $$;

-- Deletes workflow steps created before p_cutoff; never inside the 180-day floor (I-11).
CREATE FUNCTION ops.reap_workflow_steps(p_cutoff date) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE v_count integer;
BEGIN
    IF p_cutoff IS NULL OR p_cutoff > current_date - 180 THEN
        RAISE EXCEPTION USING ERRCODE = '22023',
            MESSAGE = 'retention cutoff is inside the locked 180-day floor (I-11)';
    END IF;
    DELETE FROM conversation.workflow_step WHERE created_at < p_cutoff;
    GET DIAGNOSTICS v_count = ROW_COUNT;
    RETURN v_count;
END $$;
"""  # noqa: S608 - built from the constants above, no input

FUNCTIONS = ("ops.reap_message_events()", "ops.reap_workflow_steps(date)")

ORG_ID = "ORG: owning organisation; RLS key"
OWNER = "PER: user who owns the row; RLS key"
COMMENTS: dict[str, dict[str, str]] = {
    "message_event": {
        "message_id": "ORG: message id the SSE events carry (the request id)",
        "seq": "ORG: event sequence number; Last-Event-ID",
        "org_id": ORG_ID, "user_id": OWNER,
        "chat_id": "PER: chat the answer streams into",
        "event_type": "ORG: one of the twelve SSE event types",
        "payload": "PER: the event body Weave authored, masked at ingress (I-6)",
        "created_at": "PER: receive time; visible for five minutes",
    },
    "workflow_step": {
        "workflow_id": "ORG: workflow the step belongs to",
        "step_key": "ORG: stable step name Weave picks; a retry reuses it",
        "org_id": ORG_ID, "user_id": OWNER,
        "step_type": "ORG: kind of step",
        "payload": "PER: step inputs and outputs, masked at ingress (I-6)",
        "created_at": "PER: step time; kept 180 days (I-11)",
    },
}  # fmt: skip


def upgrade() -> None:
    op.execute(UPGRADE)
    for fn in FUNCTIONS:
        op.execute(f"REVOKE EXECUTE ON FUNCTION {fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO utinix_worker")
    for table, columns in COMMENTS.items():
        for column, comment in columns.items():
            op.execute(f"COMMENT ON COLUMN conversation.{table}.{column} IS '{comment}'")


def downgrade() -> None:
    for fn in FUNCTIONS:
        op.execute(f"DROP FUNCTION {fn}")
    op.execute("DROP TABLE conversation.workflow_step")
    op.execute("DROP TABLE conversation.message_event")
