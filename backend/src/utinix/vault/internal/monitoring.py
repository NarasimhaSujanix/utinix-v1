"""Postgres adapter for `MonitoringStore`: usage totals and feedback review (AD-MO-01).

Runs as `utinix_api`, under the caller's request context. The functions of migration
0035_monitoring_reads check the role (I-5): a caller without one gets zeros, no rows or None.

Owner: Vault (Indra).
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Final

from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.internal.outages import outages_as_connection_error
from utinix.vault.ports import (
    Caller,
    FeedbackReview,
    FeedbackTotals,
    UsageGroup,
    UsageGroupBy,
    UsageTotals,
    require_aware,
)

_CONTEXT: Final = sql("SELECT ops.set_request_context(:o, :u, '{}', :r)")
_TOTALS: Final = sql("SELECT * FROM conversation.usage_totals(:since, :until)")
_GROUPS: Final = sql(
    "SELECT * FROM conversation.usage_by(:by, :since, :until) "
    "ORDER BY CASE WHEN :by = 'day' THEN key END, questions DESC, name NULLS LAST"
)
_FEEDBACK: Final = sql("SELECT * FROM conversation.feedback_totals(:since)")
_REVIEWS: Final = sql("SELECT * FROM conversation.feedback_reviews(:since, :n)")
_CLOSE: Final = sql("SELECT conversation.close_feedback(:m)")
_AUDIT: Final = sql(
    "INSERT INTO ops.outbox (org_id, topic, payload) "
    "VALUES (ops.current_org(), 'audit.feedback_closed', CAST(:p AS jsonb))"
)


def _context(caller: Caller) -> dict[str, object]:
    return {"o": caller.org_id, "u": caller.user_id, "r": sorted(caller.roles)}


class PostgresMonitoringStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def usage(self, caller: Caller, since: datetime, until: datetime) -> UsageTotals:
        require_aware(since)
        require_aware(until)
        with outages_as_connection_error():
            async with self._engine.begin() as conn:
                await conn.execute(_CONTEXT, _context(caller))
                row = (await conn.execute(_TOTALS, {"since": since, "until": until})).first()
        return UsageTotals() if row is None else UsageTotals(*row)

    async def usage_by(
        self, caller: Caller, since: datetime, until: datetime, by: UsageGroupBy
    ) -> list[UsageGroup]:
        require_aware(since)
        require_aware(until)
        with outages_as_connection_error():
            async with self._engine.begin() as conn:
                await conn.execute(_CONTEXT, _context(caller))
                rows = await conn.execute(_GROUPS, {"by": by, "since": since, "until": until})
                return [UsageGroup(*row) for row in rows]

    async def feedback(
        self, caller: Caller, since: datetime, limit: int = 100
    ) -> tuple[FeedbackTotals, list[FeedbackReview]]:
        require_aware(since)
        with outages_as_connection_error():
            async with self._engine.begin() as conn:
                await conn.execute(_CONTEXT, _context(caller))
                totals = (await conn.execute(_FEEDBACK, {"since": since})).one()
                rows = await conn.execute(_REVIEWS, {"since": since, "n": limit})
                return FeedbackTotals(*totals), [FeedbackReview(*row) for row in rows]

    async def close_feedback(self, caller: Caller, message_id: uuid.UUID) -> bool:
        with outages_as_connection_error():
            async with self._engine.begin() as conn:
                await conn.execute(_CONTEXT, _context(caller))
                result = (await conn.execute(_CLOSE, {"m": message_id})).scalar_one()
                if result == "closed":
                    payload = {"message_id": str(message_id), "actor_id": str(caller.user_id)}
                    await conn.execute(_AUDIT, {"p": json.dumps(payload, sort_keys=True)})
                return result is not None
