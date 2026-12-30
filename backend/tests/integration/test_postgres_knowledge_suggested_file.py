"""A file an employee sends in, on real Postgres: nobody can find it until an owner approves,
and then Lens reads it and the collection's readers see it (#167, ADR 0042)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.api.app import create_app
from utinix.api.lens_adapters import build_worker_deps
from utinix.cortex.fakes import FakeEmbedder
from utinix.keystone import Principal
from utinix.lens.api import IngestionJob, JobState, run_pending_job
from utinix.vault.api import (
    create_chunk_repository,
    create_collection_admin,
    create_ingestion_queue,
    create_knowledge_intake,
    create_knowledge_reader,
    create_knowledge_suggestions,
    create_object_store,
)
from utinix.vault.internal.objects import LocalObjectStore
from utinix.vault.ports import ObjectStore

pytestmark = pytest.mark.integration

NOTE = (
    b"Security deposit rules for domestic consumers of the licensee. The deposit is refundable "
    b"when the connection is closed and all dues are settled in full."
)


async def test_a_sent_file_is_found_only_after_an_owner_approves(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, migrated_engine: Engine, tmp_path: Path
) -> None:
    org_id, collection = uuid.uuid4(), uuid.uuid4()
    with migrated_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO knowledge.collection (id, org_id, name, privacy_class, "
                "default_audience) VALUES (:c, :o, 'Supply code', 'ORG', '{field-staff}')"
            ),
            {"c": collection, "o": org_id},
        )

    def person(*roles: str) -> Principal:
        return Principal(
            user_id=str(uuid.uuid4()),
            org_id=org_id,
            groups=frozenset({"field-staff"}),
            roles=frozenset(roles),
        )

    sender, owner = person(), person("knowledge_owner")

    def stores_for(caller: Principal) -> ObjectStore:
        return LocalObjectStore(api_engine, caller.org_id, tmp_path, tuple(sorted(caller.roles)))

    async def work() -> IngestionJob | None:
        return await run_pending_job(
            build_worker_deps(
                org_id=org_id,
                worker="w1",
                queue=create_ingestion_queue(worker_engine, org_id),
                intake=create_knowledge_intake(worker_engine, org_id),
                chunks=create_chunk_repository(worker_engine),
                objects=create_object_store(worker_engine, org_id, tmp_path),
                embedder=FakeEmbedder(dim=1024),
            )
        )

    app = create_app(
        stores_for=stores_for,
        collections=create_collection_admin(api_engine),
        knowledge=create_knowledge_reader(api_engine),
        knowledge_suggestions=create_knowledge_suggestions(api_engine),
    )
    path = f"/api/v1/knowledge/{collection}"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:

        async def seen_by(who: Principal) -> dict[str, Any]:
            app.state.dev_principal = who
            answer = await client.get(path)
            assert answer.status_code == 200, answer.text
            return answer.json()

        app.state.dev_principal = sender
        sent = await client.post(
            f"{path}/docs:suggest",
            data={"reason": "Asked for every week"},
            files={"file": ("deposit.txt", NOTE, "text/plain")},
        )
        assert sent.status_code == 202, sent.text
        review = f"{path}/review/{sent.json()['id']}"

        with migrated_engine.connect() as conn:
            object_id = conn.execute(
                text("SELECT object_id FROM knowledge.suggestion WHERE org_id = :o"),
                {"o": org_id},
            ).scalar_one()
        await LocalObjectStore(worker_engine, org_id, tmp_path, roles=("scanner",)).record_verdict(
            object_id, "clean", move_to="ut-documents", engine="clamav:1.4/27512"
        )
        assert await work() is None  # Lens is given nothing before an owner decides
        assert (await seen_by(sender))["docs"] == []

        assert (await client.post(review, json={"decision": "approve"})).status_code == 403
        asked = await seen_by(owner)
        assert [(d["name"], d["reason"]) for d in asked["review"]] == [
            ("deposit.txt", "Asked for every week")
        ]
        assert (await client.get(f"{review}/content")).content == NOTE
        approved = await client.post(review, json={"decision": "approve"})
        assert (approved.status_code, approved.json()) == (200, {"outcome": "approved"})

        job = await work()
        assert job is not None
        assert job.state is JobState.SUCCEEDED, job.failure
        after = await seen_by(sender)
        assert [d["status"] for d in after["docs"]] == ["live"]
        assert (after["mySuggestions"], (await seen_by(owner))["review"]) == ([], [])
