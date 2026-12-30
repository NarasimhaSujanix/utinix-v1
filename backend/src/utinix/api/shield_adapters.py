"""Shield's `DecisionSink` on Vault's decision log (AD-SF-11, I-11).

Shield turns each `DecisionRecord` into a table row (`shield.api.to_log_row`); Vault stores the
rows (`ShieldDecisionRepository`). This class only joins the two, so both stay testable with
their fakes. The real repository is built in `utinix_server`.

A decision the log cannot take (a rule id the table rejects) is dropped and logged. A storage
failure or timeout is logged and not raised: the sink runs inside the chat path, and a lost
log row must not fail the user's question, the same trade Conduit makes for its request log.
Records carry codes and ids only, so nothing logged here holds content (I-1).

Owner: Vault (Indra).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence

from utinix.shield.api import DecisionLogRow, to_log_row
from utinix.shield.ports import DecisionRecord
from utinix.vault.ports import ShieldDecisionRepository

DROPPED_EVENT = "shield.decision_log.dropped"
FAILED_EVENT = "shield.decision_log.failed"
WRITE_TIMEOUT_S = 2.0

_log = logging.getLogger(__name__)


class VaultDecisionSink:
    """Implements `shield.ports.DecisionSink`: writes each stage's decisions to Vault."""

    def __init__(
        self,
        repository: ShieldDecisionRepository,
        *,
        timeout_s: float = WRITE_TIMEOUT_S,
        logger: logging.Logger = _log,
    ) -> None:
        self._repository = repository
        self._timeout_s = timeout_s
        self._logger = logger

    async def record(self, records: Sequence[DecisionRecord]) -> None:
        rows: list[DecisionLogRow] = []
        for record in records:
            try:
                rows.append(to_log_row(record))
            except ValueError:
                self._logger.warning(DROPPED_EVENT)
        if not rows:
            return
        try:
            async with asyncio.timeout(self._timeout_s):
                await self._repository.write(rows)
        except Exception as exc:
            self._logger.exception(
                FAILED_EVENT,
                extra={"error.type": type(exc).__name__, "utinix.items": len(rows)},
            )
