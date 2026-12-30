"""Postgres adapter for `ShieldDecisionRepository`: Shield's decision log (AD-SF-11).

Runs as `utinix_api`; RLS limits each insert to the org set for its transaction. The org is
the deployment's (one org per install in P0), fixed when the repository is built. The table
checks every code (stage, rule, action, mode, score range), so a bad row fails the insert.

Owner: Vault (Indra).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault.ports import ShieldLogRow, check_decision_rows

_INSERT = text(
    "INSERT INTO governance.shield_decision (org_id, at, request_id, stage, rule, action, mode, "
    "score, rule_version) VALUES (:org_id, :at, :request_id, :stage, :rule, :action, :mode, "
    ":score, :rule_version)"
)


class PostgresShieldDecisionRepository:
    def __init__(self, engine: AsyncEngine, org_id: uuid.UUID) -> None:
        self._engine = engine
        self._org_id = org_id

    async def write(self, rows: Sequence[ShieldLogRow]) -> None:
        request_ids = check_decision_rows(rows)
        if not rows:
            return
        params = [
            {
                "org_id": self._org_id,
                "at": row.at,
                "request_id": request_id,
                "stage": row.stage,
                "rule": row.rule,
                "action": row.action,
                "mode": row.mode,
                "score": row.score,
                "rule_version": row.rule_version,
            }
            for row, request_id in zip(rows, request_ids, strict=True)
        ]
        async with self._engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.org_id', :o, true)"), {"o": str(self._org_id)}
            )
            await conn.execute(_INSERT, params)
