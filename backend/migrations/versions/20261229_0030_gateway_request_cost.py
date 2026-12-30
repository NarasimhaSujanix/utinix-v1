"""Provider, cost and LiteLLM call id on each gateway request (ADR 0033, #579)

`gateway.gateway_request` gains three nullable columns, written by Conduit:

- `provider`: who served the answer, `local` (our vLLM) or the outside provider (`anthropic`);
- `cost_inr`: rupees for the request, from its tokens times the catalogue price at the time it
  ran (LiteLLM sends no cost header on a stream); NULL when the catalogue has no price, and NULL
  when the stream did not finish (its token count is then an estimate, not the model's);
- `litellm_call_id`: the `x-litellm-call-id` reply header, so the nightly comparison can join a
  row to LiteLLM's spend log. Set for every call through the proxy, also a cut or abandoned one;
  NULL for the direct engine.

No content column (I-1): an enum, a number and an opaque id. Old rows stay NULL.

Revision number: kept as 0030, chained after `0029_search_titles` (#606), the head on `main`.
`0025`, `0031`, `0032` and `0035` are taken by open PRs (#251, #699, #700, #716); whichever
merges later re-chains (order agreed in #692).
"""

from __future__ import annotations

from alembic import op

revision: str = "0030_gateway_request_cost"
down_revision: str | None = "0029_search_titles"

COMMENTS = {
    "provider": "ORG: who served the answer (local or the outside provider)",
    "cost_inr": "ORG: rupees at the catalogue price; NULL with no price or an unfinished stream",
    "litellm_call_id": "ORG: LiteLLM call id, joins the spend log of the proxy",
}


def upgrade() -> None:
    op.execute(
        "ALTER TABLE gateway.gateway_request "
        "ADD COLUMN provider text CHECK (provider ~ '^[a-z][a-z0-9_-]{0,31}$'), "
        "ADD COLUMN cost_inr numeric(14, 4) CHECK (cost_inr >= 0), "
        "ADD COLUMN litellm_call_id text CHECK (litellm_call_id ~ '^[A-Za-z0-9._:-]{1,128}$')"
    )
    for column, comment in COMMENTS.items():
        op.execute(f"COMMENT ON COLUMN gateway.gateway_request.{column} IS '{comment}'")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE gateway.gateway_request "
        "DROP COLUMN litellm_call_id, DROP COLUMN cost_inr, DROP COLUMN provider"
    )
