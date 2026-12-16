"""The ingest API against contracts/openapi/admin.yaml, which is the source of truth."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
import pytest_asyncio
import yaml

from utinix.api.app import create_app
from utinix.api.ingestion import IngestionRequest
from utinix.lens.api import IngestionDeps, default_registry, run_pending_job
from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
)

REPO = Path(__file__).resolve().parents[3]
ADMIN = REPO / "contracts" / "openapi" / "admin.yaml"

GOOD_BODY = {"collection_id": "c1", "object_ref": "o1"}


def _spec() -> dict[str, Any]:
    return cast("dict[str, Any]", yaml.safe_load(ADMIN.read_text(encoding="utf-8")))


@pytest.fixture
def deps() -> IngestionDeps:
    return IngestionDeps(
        objects=FakeObjectStore({"o1": b"# Tariff\n\nThe rate is 4.5 per unit.", "bad": b"   "}),
        mask=FakeMask(),
        embedder=FakeEmbedder(),
        chunks=FakeChunkStore(),
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=default_registry(),
    )


@pytest_asyncio.fixture
async def client(deps: IngestionDeps) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=create_app(ingestion_deps=deps))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as made:
        yield made


def test_the_ingest_paths_are_in_the_contract() -> None:
    paths = _spec()["paths"]
    assert "/admin/v1/ingestions" in paths
    assert "/admin/v1/ingestions/{job_id}" in paths
    assert "/admin/v1/ingestions/quarantine" in paths


def test_the_request_model_matches_the_contract_schema() -> None:
    """Drift gate until `make contracts` generates these models."""
    declared = _spec()["components"]["schemas"]["IngestionRequest"]
    assert set(declared["required"]) == {"collection_id", "object_ref"}
    assert set(declared["properties"]) == set(IngestionRequest.model_fields)


def test_no_request_schema_accepts_a_user_identifier() -> None:
    """I-2: identity comes from the verified session, never from a request."""
    for name, schema in _spec()["components"]["schemas"].items():
        properties = set(schema.get("properties", {}))
        assert not properties & {"user_id", "user", "actor", "subject"}, name


async def test_posting_an_ingestion_returns_202_and_a_job_id(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/admin/v1/ingestions", json=GOOD_BODY, headers={"Idempotency-Key": "k1"}
    )
    assert response.status_code == 202
    assert response.json()["job_id"]


async def test_a_repeated_key_with_the_same_body_returns_the_same_job(
    client: httpx.AsyncClient,
) -> None:
    headers = {"Idempotency-Key": "k1"}
    first = await client.post("/admin/v1/ingestions", json=GOOD_BODY, headers=headers)
    again = await client.post("/admin/v1/ingestions", json=GOOD_BODY, headers=headers)
    assert again.status_code == 202
    assert first.json()["job_id"] == again.json()["job_id"]


async def test_a_reused_key_with_a_different_body_is_rejected(
    client: httpx.AsyncClient,
) -> None:
    """Review Focus 5: silently returning the first job would drop this document."""
    headers = {"Idempotency-Key": "k1"}
    await client.post("/admin/v1/ingestions", json=GOOD_BODY, headers=headers)
    clash = await client.post(
        "/admin/v1/ingestions",
        json={"collection_id": "c1", "object_ref": "o2"},
        headers=headers,
    )
    assert clash.status_code == 409
    assert clash.json()["code"] == "idempotency_key_reused"
    assert clash.headers["content-type"].startswith("application/problem+json")


async def test_a_missing_idempotency_key_is_rejected(client: httpx.AsyncClient) -> None:
    response = await client.post("/admin/v1/ingestions", json=GOOD_BODY)
    assert response.status_code == 400
    assert response.json()["code"] == "idempotency_key_required"


async def test_an_unknown_collection_field_is_rejected(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/admin/v1/ingestions",
        json={**GOOD_BODY, "user_id": "someone"},
        headers={"Idempotency-Key": "k1"},
    )
    assert response.status_code == 422


async def test_job_status_reports_state_and_chunk_count(client: httpx.AsyncClient) -> None:
    created = await client.post(
        "/admin/v1/ingestions", json=GOOD_BODY, headers={"Idempotency-Key": "k1"}
    )
    job_id = created.json()["job_id"]
    body = (await client.get(f"/admin/v1/ingestions/{job_id}")).json()
    assert set(body) >= {"job_id", "state", "chunk_count", "failures"}
    assert body["state"] == "pending"


async def test_an_unknown_job_is_a_problem_response(client: httpx.AsyncClient) -> None:
    response = await client.get("/admin/v1/ingestions/does-not-exist")
    assert response.status_code == 404
    assert response.json()["code"] == "job_not_found"


async def test_a_completed_job_reports_its_chunk_count(
    client: httpx.AsyncClient, deps: IngestionDeps
) -> None:
    created = await client.post(
        "/admin/v1/ingestions", json=GOOD_BODY, headers={"Idempotency-Key": "k1"}
    )
    await run_pending_job(deps)
    body = (await client.get(f"/admin/v1/ingestions/{created.json()['job_id']}")).json()
    assert body["state"] == "succeeded"
    assert body["chunk_count"] > 0


async def test_quarantine_lists_only_quarantined_jobs(
    client: httpx.AsyncClient, deps: IngestionDeps
) -> None:
    await client.post(
        "/admin/v1/ingestions",
        json={"collection_id": "c1", "object_ref": "bad"},
        headers={"Idempotency-Key": "k1"},
    )
    await run_pending_job(deps)
    body = (await client.get("/admin/v1/ingestions/quarantine")).json()
    assert body["items"]
    assert all(item["state"] == "quarantined" for item in body["items"])
    assert body["items"][0]["failures"][0]["reason"] == "empty_document"


async def test_a_quarantine_listing_carries_no_document_text(
    client: httpx.AsyncClient, deps: IngestionDeps
) -> None:
    """I-1: the admin SPA shows why a document failed, never what it said."""
    await client.post(
        "/admin/v1/ingestions",
        json={"collection_id": "c1", "object_ref": "bad"},
        headers={"Idempotency-Key": "k1"},
    )
    await run_pending_job(deps)
    body = (await client.get("/admin/v1/ingestions/quarantine")).json()
    assert "text" not in body["items"][0]
