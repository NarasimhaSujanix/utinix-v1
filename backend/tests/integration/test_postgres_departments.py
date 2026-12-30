"""The department codes the LiteLLM team sync reads, under RLS (#577)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault import api as vault

pytestmark = pytest.mark.integration


def _org_with(migrated_engine: Engine, codes: list[str]) -> uuid.UUID:
    with migrated_engine.begin() as c:
        org = c.execute(
            text("INSERT INTO identity.org (name, slug) VALUES ('D', :s) RETURNING id"),
            {"s": f"org-{uuid.uuid4().hex[:8]}"},
        ).scalar_one()
        for code in codes:
            c.execute(
                text("INSERT INTO identity.department (org_id, code, name) VALUES (:o, :c, :c)"),
                {"o": org, "c": code},
            )
    return org


async def test_each_org_sees_only_its_own_department_codes(
    api_engine: AsyncEngine, migrated_engine: Engine
) -> None:
    ours = _org_with(migrated_engine, ["HR", "Billing"])
    theirs = _org_with(migrated_engine, ["Legal"])
    directory = vault.create_department_directory(api_engine)

    assert await directory.codes(ours) == ["Billing", "HR"]
    assert await directory.codes(theirs) == ["Legal"]
    assert await directory.codes(uuid.uuid4()) == []
