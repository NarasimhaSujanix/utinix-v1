"""The fake decision log refuses what the Postgres adapter refuses (AD-SF-11)."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from utinix.shield.api import DecisionLogRow
from utinix.vault.fakes import FakeShieldDecisionRepository

ROW = DecisionLogRow(
    datetime(2026, 12, 24, 10, 0, tzinfo=UTC), str(uuid.uuid4()), "pre_model", "harm", "block",
    "enforce", 0.97, "v1.0",
)  # fmt: skip


async def test_the_fake_rejects_what_the_adapter_rejects() -> None:
    repo = FakeShieldDecisionRepository()
    with pytest.raises(ValueError, match="uuid"):
        await repo.write([ROW, replace(ROW, request_id="msg-1")])
    with pytest.raises(ValueError, match="timezone-aware"):
        await repo.write([replace(ROW, at=datetime(2026, 12, 24, 10, 0))])  # noqa: DTZ001 - naive on purpose
    assert repo.rows == []
    await repo.write([ROW])
    assert repo.rows == [ROW]
