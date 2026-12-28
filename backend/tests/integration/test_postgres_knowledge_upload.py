"""The Knowledge lane end to end on real Postgres: a scan uploaded through the admin API is
quarantined, cleared, queued, read by OCR in the worker, masked, and retrievable only by the
collection's audience."""

from __future__ import annotations

import struct
import uuid
import zlib
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.api.app import create_app
from utinix.api.lens_adapters import CortexOcr, VaultJobStore, build_api_deps, build_worker_deps
from utinix.cortex.fakes import FakeEmbedder, FakeOcrReader
from utinix.keystone import Principal
from utinix.lens.api import JobState, JobStorePort, OcrDeps, run_pending_job
from utinix.lens.fakes import FakePageRenderer
from utinix.vault.api import (
    create_chunk_repository,
    create_ingestion_queue,
    create_knowledge_intake,
    create_object_store,
    create_retrieval,
)
from utinix.vault.internal.objects import LocalObjectStore
from utinix.vault.ports import ObjectStore, RetrievalScope, ScanPending

pytestmark = pytest.mark.integration

DENSE = [1.0] + [0.0] * 1023
AS_OF = datetime(2100, 1, 1, tzinfo=UTC)
AADHAAR = "2345 6789 0124"  # Verhoeff-valid
PAGE = (
    "Security deposit rules for domestic consumers of the licensee. The security deposit is "
    "refundable when the connection is closed and all dues are settled in full. "
    f"Consumer Aadhaar {AADHAAR} is on record for this connection."
)
READING = {
    "width": 800,
    "height": 600,
    "parsing_res_list": [
        {"block_label": "text", "block_content": PAGE, "block_bbox": [40, 40, 760, 300]}
    ],
}


def _png(width: int = 800, height: int = 600) -> bytes:
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    crc = struct.pack(">I", zlib.crc32(b"IHDR" + header))
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + header + crc


async def test_an_uploaded_scan_becomes_masked_chunks_for_its_audience_only(
    api_engine: AsyncEngine, worker_engine: AsyncEngine, migrated_engine: Engine, tmp_path: Path
) -> None:
    org_id, collection, staff = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with migrated_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO knowledge.collection (id, org_id, name, privacy_class, "
                "default_audience) VALUES (:c, :o, 'Supply code', 'ORG', '{field-staff}')"
            ),
            {"c": collection, "o": org_id},
        )
    owner = Principal(
        user_id=str(staff),
        org_id=org_id,
        groups=frozenset(),
        roles=frozenset({"knowledge_owner"}),
    )

    def stores_for(caller: Principal) -> ObjectStore:
        return LocalObjectStore(api_engine, caller.org_id, tmp_path, tuple(sorted(caller.roles)))

    def jobs_for(caller: Principal) -> JobStorePort:
        roles = tuple(sorted(caller.roles))
        return VaultJobStore(
            create_ingestion_queue(api_engine, caller.org_id, roles),
            create_knowledge_intake(api_engine, caller.org_id, roles),
        )

    app = create_app(
        ingestion_deps=build_api_deps(
            create_ingestion_queue(api_engine, org_id, ()),
            create_knowledge_intake(api_engine, org_id, ()),
        ),
        jobs_for=jobs_for,
        stores_for=stores_for,
    )
    app.state.dev_principal = owner
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Upload: stored in quarantine, unreadable until the scan clears it.
        uploaded = await client.post(
            "/admin/v1/uploads", files={"file": ("deposit scan.png", _png(), "image/png")}
        )
        assert uploaded.status_code == 201, uploaded.text
        body = uploaded.json()
        assert (body["media_type"], body["name"]) == ("image/png", "deposit scan.png")
        object_id = uuid.UUID(body["object_ref"])
        worker_objects = create_object_store(worker_engine, org_id, tmp_path)
        with pytest.raises(ScanPending):
            await worker_objects.get(object_id)

        # 2. The scan worker's verdict, then the ingestion request.
        scanner = LocalObjectStore(worker_engine, org_id, tmp_path, roles=("scanner",))
        await scanner.record_verdict(
            object_id, "clean", move_to="ut-documents", engine="clamav:1.4/27512"
        )
        queued = await client.post(
            "/admin/v1/ingestions",
            json={
                "collection_id": str(collection),
                "object_ref": body["object_ref"],
                "filename": "deposit scan.png",
            },
            headers={"Idempotency-Key": f"upload-{object_id}"},
        )
        assert queued.status_code == 202, queued.text

        # 3. The worker: OCR reads the picture; the rest is the real pipeline on real tables.
        reader = FakeOcrReader({"ocr": READING})
        deps = build_worker_deps(
            org_id=org_id,
            worker="w1",
            queue=create_ingestion_queue(worker_engine, org_id),
            intake=create_knowledge_intake(worker_engine, org_id),
            chunks=create_chunk_repository(worker_engine),
            objects=worker_objects,
            embedder=FakeEmbedder(dim=1024),
            ocr=OcrDeps(ocr=CortexOcr(reader), renderer=FakePageRenderer()),
        )
        job = await run_pending_job(deps)
        assert job is not None
        assert job.failure is None
        assert job.state is JobState.SUCCEEDED
        assert reader.calls == [("ocr", "image/png", len(_png()))]

        status = (await client.get(f"/admin/v1/ingestions/{queued.json()['job_id']}")).json()
        assert (status["state"], status["failures"]) == ("succeeded", [])
        assert status["chunk_count"] >= 1

    # 4. Retrieval: the audience finds it, masked; another group and another org find nothing.
    port = create_retrieval(api_engine)
    hits = await port.retrieve(
        RetrievalScope(org_id, frozenset({"field-staff"})), "security deposit", DENSE, AS_OF
    )
    found = " ".join(hit.content for hit in hits)
    assert "security deposit is refundable" in found
    assert "2345 6789" not in found
    assert {hit.page_start for hit in hits} == {1}
    for scope in (
        RetrievalScope(org_id, frozenset({"vigilance"})),
        RetrievalScope(uuid.uuid4(), frozenset({"field-staff"})),
    ):
        assert await port.retrieve(scope, "security deposit", DENSE, AS_OF) == []
