"""An owner adds a file in the Employee app, on real Postgres: seen by them while it is read,
and by the collection's readers once it is in force (#167)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.api.app import create_app
from utinix.api.lens_adapters import VaultJobStore, build_worker_deps
from utinix.cortex.fakes import FakeEmbedder
from utinix.keystone import Principal
from utinix.lens.api import JobState, JobStorePort, run_pending_job
from utinix.vault.api import (
    create_chunk_repository,
    create_ingestion_queue,
    create_knowledge_intake,
    create_knowledge_reader,
    create_object_store,
    create_reading_review,
    create_reading_store,
)
from utinix.vault.internal.objects import LocalObjectStore
from utinix.vault.ports import ObjectStore

pytestmark = pytest.mark.integration

NOTE = (
    b"Security deposit rules for domestic consumers of the licensee. The deposit is refundable "
    b"when the connection is closed and all dues are settled in full."
)


async def test_an_owners_file_goes_live_for_the_collections_readers(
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

    def person(group: str, *roles: str) -> Principal:
        return Principal(
            user_id=str(uuid.uuid4()),
            org_id=org_id,
            groups=frozenset({group}),
            roles=frozenset(roles),
        )

    owner, reader = person("field-staff", "knowledge_owner"), person("field-staff")

    def stores_for(caller: Principal) -> ObjectStore:
        return LocalObjectStore(api_engine, caller.org_id, tmp_path, tuple(sorted(caller.roles)))

    def jobs_for(caller: Principal) -> JobStorePort:
        roles = tuple(sorted(caller.roles))
        return VaultJobStore(
            create_ingestion_queue(api_engine, caller.org_id, roles),
            create_knowledge_intake(api_engine, caller.org_id, roles),
        )

    app = create_app(
        jobs_for=jobs_for,
        stores_for=stores_for,
        readings=create_reading_review(api_engine),
        knowledge=create_knowledge_reader(api_engine),
    )
    path = f"/api/v1/knowledge/{collection}"
    note = {"file": ("deposit.txt", NOTE, "text/plain")}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:

        async def listed(who: Principal) -> list[dict[str, Any]]:
            app.state.dev_principal = who
            answer = await client.get(path)
            assert answer.status_code == 200, answer.text
            return answer.json()["docs"]

        app.state.dev_principal = reader
        assert (await client.post(f"{path}/docs", files=note)).status_code == 403
        app.state.dev_principal = person("finance", "knowledge_owner")
        assert (await client.post(f"{path}/docs", files=note)).status_code == 404

        app.state.dev_principal = owner
        added = await client.post(f"{path}/docs", files=note)
        assert added.status_code == 202, added.text
        assert await listed(owner) == [added.json()]
        assert added.json() | {"id": ""} == {
            "id": "", "name": "deposit.txt", "type": "TXT", "status": "processing",
        }  # fmt: skip
        assert await listed(reader) == []

        with migrated_engine.connect() as conn:
            object_id = conn.execute(
                text("SELECT object_id FROM knowledge.ingestion_job WHERE org_id = :o"),
                {"o": org_id},
            ).scalar_one()
        await LocalObjectStore(worker_engine, org_id, tmp_path, roles=("scanner",)).record_verdict(
            object_id, "clean", move_to="ut-documents", engine="clamav:1.4/27512"
        )
        job = await run_pending_job(
            build_worker_deps(
                org_id=org_id,
                worker="w1",
                queue=create_ingestion_queue(worker_engine, org_id),
                intake=create_knowledge_intake(worker_engine, org_id),
                chunks=create_chunk_repository(worker_engine),
                objects=create_object_store(worker_engine, org_id, tmp_path),
                embedder=FakeEmbedder(dim=1024),
                readings=create_reading_store(worker_engine, org_id),
            )
        )
        assert job is not None
        assert job.state is JobState.SUCCEEDED, job.failure

        for who in (owner, reader):
            (doc,) = await listed(who)
            assert (doc["name"], doc["status"], doc["quality"]) == ("deposit.txt", "live", 100)
