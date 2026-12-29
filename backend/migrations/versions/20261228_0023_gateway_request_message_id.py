"""Gateway request log: the chat message id each model call served (#560)

Conduit now records which chat answer a model call served: Weave's message id, the same id
Shield records as `request_id` in `governance.shield_decision`. The trace lookup can then join a
chat answer to its model calls exactly, instead of by the same user and the answer's time window.

- `message_id uuid` (nullable): an id only, never content (I-1). NULL for calls outside a chat
  answer and for rows written before this migration.
- `gateway_request_message` index on `(org_id, message_id)` for the trace lookup.

Adds only: no existing row changes. On the partitioned parent, so every partition gets both.
"""

from __future__ import annotations

from alembic import op

revision: str = "0023_gateway_request_message_id"
down_revision: str | None = "0022_ingestion_held"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE gateway.gateway_request ADD COLUMN message_id uuid")
    op.execute(
        "COMMENT ON COLUMN gateway.gateway_request.message_id IS "
        "'ORG: chat message id the call served; joins traces to model calls'"
    )
    op.execute(
        "CREATE INDEX gateway_request_message ON gateway.gateway_request (org_id, message_id)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS gateway.gateway_request_message")
    op.execute("ALTER TABLE gateway.gateway_request DROP COLUMN message_id")
