"""The ingest API against contracts/openapi/admin.yaml, which is the source of truth."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
import pytest_asyncio
import yaml
from fastapi.routing import APIRoute
from jsonschema import Draft202012Validator
from pydantic import BaseModel

from utinix.api.app import create_app
from utinix.api.ingestion import (
    HeldFinding,
    HeldFindings,
    HeldList,
    IngestionAccepted,
    IngestionFailure,
    IngestionRequest,
    IngestionStatus,
    Problem,
    QuarantineList,
    build_router,
)
from utinix.api.knowledge_uploads import KnowledgeUpload
from utinix.api.wiring import build_ingestion_deps
from utinix.keystone import Principal
from utinix.lens.api import (
    FailureReason,
    FailureRecord,
    IngestionDeps,
    IngestionJob,
    JobState,
    default_registry,
    run_pending_job,
)
from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
)
from utinix.vault import ports as vault
from utinix.vault.fakes import (
    FakeChunkRepository,
    FakeHeldReview,
    FakeIngestionQueue,
    FakeRetrieval,
)

REPO = Path(__file__).resolve().parents[3]
ADMIN = REPO / "contracts" / "openapi" / "admin.yaml"
CHAT = REPO / "contracts" / "openapi" / "chat.yaml"

GOOD_BODY = {"collection_id": "c1", "object_ref": "o1"}
# admin.yaml constrains Idempotency-Key to 8..255 characters; every test uses a legal one.
KEY = "idem-key-0001"
HEADERS = {"Idempotency-Key": KEY}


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
    assert "/admin/v1/uploads" in paths
    assert "/admin/v1/ingestions" in paths
    assert "/admin/v1/ingestions/{job_id}" in paths
    assert "/admin/v1/ingestions/quarantine" in paths
    assert "/admin/v1/ingestions/held" in paths
    assert "/admin/v1/ingestions/{job_id}/findings" in paths
    assert "/admin/v1/ingestions/{job_id}/accept" in paths
    assert "/admin/v1/ingestions/{job_id}/reject" in paths


def test_the_request_model_matches_the_contract_schema() -> None:
    """Drift gate until `make contracts` generates these models."""
    declared = _spec()["components"]["schemas"]["IngestionRequest"]
    assert set(declared["required"]) == {"collection_id", "object_ref"}
    assert set(declared["properties"]) == set(IngestionRequest.model_fields)


@pytest.mark.parametrize(
    ("schema_name", "model"),
    [
        ("KnowledgeUpload", KnowledgeUpload),
        ("IngestionRequest", IngestionRequest),
        ("IngestionAccepted", IngestionAccepted),
        ("IngestionStatus", IngestionStatus),
        ("IngestionFailure", IngestionFailure),
        ("QuarantineList", QuarantineList),
        ("HeldList", HeldList),
        ("HeldFinding", HeldFinding),
        ("HeldFindings", HeldFindings),
        ("Problem", Problem),
    ],
)
def test_every_hand_written_model_matches_the_contract_schema(
    schema_name: str, model: type[BaseModel]
) -> None:
    """Field-name drift gate for the whole surface, not just the request body."""
    declared = _spec()["components"]["schemas"][schema_name]
    assert set(declared["properties"]) == set(model.model_fields), schema_name


def test_the_job_state_enum_matches_the_contract() -> None:
    declared = _spec()["components"]["schemas"]["IngestionState"]["enum"]
    assert {state.value for state in JobState} == set(declared)


def test_the_failure_reason_enum_matches_the_contract() -> None:
    declared = _spec()["components"]["schemas"]["IngestionFailure"]["properties"]["reason"]["enum"]
    assert {reason.value for reason in FailureReason} == set(declared)
    annotation = IngestionFailure.model_fields["reason"].annotation
    assert annotation is FailureReason, "reason must be the enum, not a bare str"


IDENTIFIERS = frozenset({"user_id", "userId", "user", "actor", "actor_hmac", "subject"})
# Path parameters that name the person an admin acts on, never the caller: the caller still comes
# from the session, and the route checks their role. Add one only after checking its route.
TARGETS = frozenset({("PUT /admin/v1/files/quotas/{userId}", "userId")})  # whose storage limit


def _request_names(spec: dict[str, Any], node: object, seen: set[str]) -> set[str]:
    """Every property name a request body can carry, following refs and composition."""
    if not isinstance(node, dict):
        return set()
    schema = cast("dict[str, Any]", node)
    ref = schema.get("$ref")
    if isinstance(ref, str):
        if ref in seen:
            return set()
        seen.add(ref)
        name = ref.rsplit("/", 1)[-1]
        return _request_names(spec, spec["components"]["schemas"][name], seen)
    names = set(cast("dict[str, Any]", schema.get("properties", {})))
    children: list[object] = [*cast("dict[str, Any]", schema.get("properties", {})).values()]
    children.append(schema.get("items"))
    children.append(schema.get("additionalProperties"))
    for key in ("allOf", "oneOf", "anyOf"):
        children += cast("list[object]", schema.get(key, []))
    for child in children:
        names |= _request_names(spec, child, seen)
    return names


def test_no_request_accepts_a_user_identifier() -> None:
    """I-2: identity comes from the verified session, never from a request.

    Checks what a request can carry: every parameter and every request body, followed through
    its references. Responses may name who acted (the audit log's `actor` label), because they
    are built by the server from the verified store, never taken from the caller.
    """
    spec = _spec()
    for path, item in spec["paths"].items():
        for method, operation in cast("dict[str, Any]", item).items():
            where = f"{method.upper()} {path}"
            for parameter in operation.get("parameters", []):
                if parameter["in"] == "path" and (where, parameter["name"]) in TARGETS:
                    continue
                assert parameter["name"] not in IDENTIFIERS, where
            body = operation.get("requestBody", {}).get("content", {})
            for media in cast("dict[str, Any]", body).values():
                names = _request_names(spec, media.get("schema"), set())
                assert not names & IDENTIFIERS, where


def test_the_identifier_check_sees_through_refs_and_composition() -> None:
    inner = {"properties": {"user_id": {"type": "string"}}}
    listed = {"type": "array", "items": {"$ref": "#/components/schemas/Inner"}}
    outer = {"oneOf": [{"properties": {"items": listed}}]}
    spec: dict[str, Any] = {"components": {"schemas": {"Inner": inner, "Outer": outer}}}
    names = _request_names(spec, {"$ref": "#/components/schemas/Outer"}, set())
    assert "user_id" in names


def test_a_chat_files_error_codes_match_the_contract() -> None:
    """What the worker stores: a Lens refusal, or one of its own codes (ADR 0035)."""
    chat = yaml.safe_load(CHAT.read_text(encoding="utf-8"))
    declared = chat["components"]["schemas"]["ChatFile"]["properties"]["error"]["enum"]
    own = {"blocked_by_scan", "file_missing", "file_corrupt", "chunk_invalid"}
    codes = {reason.value for reason in FailureReason} | own
    assert set(declared) == codes | {None}


async def test_posting_an_ingestion_returns_202_and_a_job_id(client: httpx.AsyncClient) -> None:
    response = await client.post("/admin/v1/ingestions", json=GOOD_BODY, headers=HEADERS)
    assert response.status_code == 202
    assert response.json()["job_id"]


async def test_a_repeated_key_with_the_same_body_returns_the_same_job(
    client: httpx.AsyncClient,
) -> None:
    headers = dict(HEADERS)
    first = await client.post("/admin/v1/ingestions", json=GOOD_BODY, headers=headers)
    again = await client.post("/admin/v1/ingestions", json=GOOD_BODY, headers=headers)
    assert again.status_code == 202
    assert first.json()["job_id"] == again.json()["job_id"]


async def test_a_reused_key_with_a_different_body_is_rejected(
    client: httpx.AsyncClient,
) -> None:
    """Review Focus 5: silently returning the first job would drop this document."""
    headers = dict(HEADERS)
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
        headers=HEADERS,
    )
    assert response.status_code == 422


async def test_job_status_reports_state_and_chunk_count(client: httpx.AsyncClient) -> None:
    created = await client.post("/admin/v1/ingestions", json=GOOD_BODY, headers=HEADERS)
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
    created = await client.post("/admin/v1/ingestions", json=GOOD_BODY, headers=HEADERS)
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
        headers=HEADERS,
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
        headers=HEADERS,
    )
    await run_pending_job(deps)
    body = (await client.get("/admin/v1/ingestions/quarantine")).json()
    assert "text" not in body["items"][0]


# --------------------------------------------------------------- problem+json error envelope


def _assert_problem(response: httpx.Response, *, status_code: int, code: str) -> None:
    assert response.status_code == status_code
    assert response.headers["content-type"].startswith("application/problem+json")
    body = cast("dict[str, Any]", response.json())
    assert set(body) >= {"type", "title", "status", "code"}
    assert body["status"] == status_code
    assert body["code"] == code


async def test_a_rejected_body_is_a_problem_response(client: httpx.AsyncClient) -> None:
    """422 is declared as application/problem+json, not FastAPI's {"detail": [...]} envelope."""
    response = await client.post(
        "/admin/v1/ingestions", json={**GOOD_BODY, "user_id": "someone"}, headers=HEADERS
    )
    _assert_problem(response, status_code=422, code="validation_failed")


async def test_a_rejected_body_does_not_echo_submitted_values(client: httpx.AsyncClient) -> None:
    """I-1: a validation problem names field locations, never what the caller typed."""
    response = await client.post(
        "/admin/v1/ingestions",
        json={
            "collection_id": "c1",
            "object_ref": "o1",
            "effective_from": "NOT-A-DATE-7c41f9",
            "user_id": "secret-person-3b2d",
        },
        headers=HEADERS,
    )
    assert response.status_code == 422
    assert "NOT-A-DATE-7c41f9" not in response.text
    assert "secret-person-3b2d" not in response.text
    assert "effective_from" in response.text


async def test_an_out_of_range_quarantine_limit_is_a_problem_response(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/admin/v1/ingestions/quarantine", params={"limit": 0})
    _assert_problem(response, status_code=422, code="validation_failed")


def test_the_quarantine_path_declares_its_422() -> None:
    responses = _spec()["paths"]["/admin/v1/ingestions/quarantine"]["get"]["responses"]
    assert "422" in responses
    assert "application/problem+json" in responses["422"]["content"]


async def test_an_unsupported_method_is_a_problem_response(client: httpx.AsyncClient) -> None:
    response = await client.put("/admin/v1/ingestions", json=GOOD_BODY, headers=HEADERS)
    _assert_problem(response, status_code=405, code="method_not_allowed")


async def test_a_method_problem_preserves_the_required_allow_header(
    client: httpx.AsyncClient,
) -> None:
    response = await client.put("/admin/v1/ingestions", json=GOOD_BODY, headers=HEADERS)
    _assert_problem(response, status_code=405, code="method_not_allowed")
    assert response.headers.get("allow") == "POST"


async def test_an_unknown_path_is_a_problem_response(client: httpx.AsyncClient) -> None:
    response = await client.get("/admin/v1/nope")
    _assert_problem(response, status_code=404, code="not_found")


# --------------------------------------------------------------- idempotency


async def test_a_reused_key_with_different_metadata_is_rejected(
    client: httpx.AsyncClient,
) -> None:
    """doc_family_id decides what a new version supersedes; ignoring it drops the document."""
    first_body = {
        **GOOD_BODY,
        "doc_family_id": "FAM-A",
        "filename": "a.pdf",
        "effective_from": "2024-01-01",
    }
    second_body = {
        **GOOD_BODY,
        "doc_family_id": "FAM-B",
        "filename": "b.pdf",
        "effective_from": "2099-12-31",
    }
    first = await client.post("/admin/v1/ingestions", json=first_body, headers=HEADERS)
    assert first.status_code == 202
    clash = await client.post("/admin/v1/ingestions", json=second_body, headers=HEADERS)
    _assert_problem(clash, status_code=409, code="idempotency_key_reused")


async def test_a_repeated_key_with_reordered_json_is_the_same_request(
    client: httpx.AsyncClient,
) -> None:
    """The fingerprint is canonical: key order is not part of the body's identity."""
    first = await client.post(
        "/admin/v1/ingestions",
        json={"object_ref": "o1", "collection_id": "c1", "doc_family_id": "FAM-A"},
        headers=HEADERS,
    )
    again = await client.post(
        "/admin/v1/ingestions",
        json={"doc_family_id": "FAM-A", "collection_id": "c1", "object_ref": "o1"},
        headers=HEADERS,
    )
    assert again.status_code == 202
    assert first.json()["job_id"] == again.json()["job_id"]


@pytest.mark.parametrize("key", ["k1", "x" * 256])
async def test_an_illegal_length_idempotency_key_is_rejected(
    client: httpx.AsyncClient, key: str
) -> None:
    """admin.yaml constrains the header to 8..255 characters."""
    response = await client.post(
        "/admin/v1/ingestions", json=GOOD_BODY, headers={"Idempotency-Key": key}
    )
    _assert_problem(response, status_code=400, code="idempotency_key_malformed")


async def test_an_empty_idempotency_key_is_malformed_not_missing(
    client: httpx.AsyncClient,
) -> None:
    """A present-but-empty header is malformed; reporting it as missing misleads the caller."""
    response = await client.post(
        "/admin/v1/ingestions", json=GOOD_BODY, headers={"Idempotency-Key": ""}
    )
    _assert_problem(response, status_code=400, code="idempotency_key_malformed")


def test_the_contract_explains_both_400_codes() -> None:
    description = _spec()["paths"]["/admin/v1/ingestions"]["post"]["responses"]["400"][
        "description"
    ]
    assert "idempotency_key_required" in description
    assert "idempotency_key_malformed" in description


# --------------------------------------------------------------- effective dates


async def test_the_effective_dates_reach_the_stored_job(
    client: httpx.AsyncClient, deps: IngestionDeps
) -> None:
    """A caller correcting a mis-extracted date must not get a silent 202."""
    created = await client.post(
        "/admin/v1/ingestions",
        json={**GOOD_BODY, "effective_from": "2024-04-01", "effective_to": "2025-03-31"},
        headers=HEADERS,
    )
    assert created.status_code == 202
    stored = await deps.jobs.get(created.json()["job_id"])
    assert stored is not None
    assert stored.effective_from == date(2024, 4, 1)
    assert stored.effective_to == date(2025, 3, 31)


# --------------------------------------------------------------- response shape


async def test_a_failure_without_a_detail_code_omits_it(
    client: httpx.AsyncClient, deps: IngestionDeps
) -> None:
    """The contract calls detail_code a short stable slug; "" is not a slug."""
    job = IngestionJob(
        job_id="job-without-detail",
        collection_id="c1",
        object_ref="o1",
        state=JobState.QUARANTINED,
        failure=FailureRecord(reason=FailureReason.CORRUPT),
    )
    await deps.jobs.create(job, idempotency_key="seeded-key-01")
    body = (await client.get("/admin/v1/ingestions/job-without-detail")).json()
    failure = body["failures"][0]
    assert failure["reason"] == "corrupt"
    assert "detail_code" not in failure


# --------------------------------------------------------------- default wiring


def test_the_default_wiring_refuses_a_production_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The all-fakes wiring is per-process state; under >1 worker it loses jobs silently."""
    monkeypatch.setenv("UTINIX_ENV", "production")
    with pytest.raises(RuntimeError, match="UTINIX_ENV"):
        build_ingestion_deps()


def test_the_default_wiring_still_builds_without_a_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("UTINIX_ENV", raising=False)
    assert build_ingestion_deps().jobs is not None


@pytest.mark.parametrize(
    ("effective_from", "effective_to"),
    [("2026-04-01", "2026-04-01"), ("2026-04-02", "2026-04-01")],
)
async def test_effective_to_not_after_from_is_422(
    client: httpx.AsyncClient, effective_from: str, effective_to: str
) -> None:
    response = await client.post(
        "/admin/v1/ingestions",
        json={**GOOD_BODY, "effective_from": effective_from, "effective_to": effective_to},
        headers=HEADERS,
    )
    _assert_problem(response, status_code=422, code="validation_failed")


async def test_effective_to_after_from_is_accepted(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/admin/v1/ingestions",
        json={**GOOD_BODY, "effective_from": "2026-04-01", "effective_to": "2026-04-02"},
        headers=HEADERS,
    )
    assert response.status_code == 202


async def test_doc_family_id_over_200_chars_is_422(client: httpx.AsyncClient) -> None:
    refused = await client.post(
        "/admin/v1/ingestions",
        json={**GOOD_BODY, "doc_family_id": "f" * 201},
        headers=HEADERS,
    )
    _assert_problem(refused, status_code=422, code="validation_failed")
    accepted = await client.post(
        "/admin/v1/ingestions",
        json={**GOOD_BODY, "doc_family_id": "f" * 200},
        headers=HEADERS,
    )
    assert accepted.status_code == 202


@pytest.mark.parametrize(
    ("filename", "code"),
    [
        ("../../etc/passwd", "filename_path_separator"),
        ("..%2f..%2fetc%2fpasswd", "filename_path_separator"),
        ("shell.php.pdf", "filename_double_extension"),
        ("order.pdf\x00.txt", "filename_control_character"),
        ("report.pdf:stream", "filename_colon"),
        ("CON.pdf", "filename_reserved_name"),
        ("a" * 300 + ".pdf", "filename_too_long"),
    ],
)
async def test_a_filename_the_intake_rules_refuse_is_a_422_that_never_echoes_it(
    client: httpx.AsyncClient, filename: str, code: str
) -> None:
    """OWASP file upload: the name is validated at submit, where the caller can be told."""
    response = await client.post(
        "/admin/v1/ingestions", json={**GOOD_BODY, "filename": filename}, headers=HEADERS
    )
    _assert_problem(response, status_code=422, code=code)
    assert filename not in response.text


async def test_an_ordinary_filename_is_accepted(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/admin/v1/ingestions",
        json={**GOOD_BODY, "filename": "Tariff Order 2026-27 (final).pdf"},
        headers=HEADERS,
    )
    assert response.status_code == 202


# ------------------------------------------------------------------------- held documents

HELD_OPERATIONS = {
    ("GET", "/admin/v1/ingestions/held"): "listHeldIngestions",
    ("GET", "/admin/v1/ingestions/{job_id}/findings"): "getIngestionFindings",
    ("POST", "/admin/v1/ingestions/{job_id}/accept"): "acceptHeldIngestion",
    ("POST", "/admin/v1/ingestions/{job_id}/reject"): "rejectHeldIngestion",
}


def _conforms(body: object, schema_name: str) -> None:
    """`body` is valid against the contract's own schema, references and all."""
    schema = {"$ref": f"#/components/schemas/{schema_name}", "components": _spec()["components"]}
    validator: Any = Draft202012Validator(schema)  # jsonschema's stubs leave iter_errors untyped
    assert [error.message for error in validator.iter_errors(body)] == []


def test_the_held_operations_are_served_under_the_contracts_names() -> None:
    paths = _spec()["paths"]
    served = {
        (method, route.path): route.operation_id
        for route in build_router(build_ingestion_deps()).routes
        if isinstance(route, APIRoute)
        for method in route.methods or ()
    }
    for (method, path), operation in HELD_OPERATIONS.items():
        assert paths[path][method.lower()]["operationId"] == operation
        assert served[method, path] == operation


def test_the_held_paths_declare_every_answer_the_routes_give() -> None:
    paths = _spec()["paths"]
    always = {"200", "401", "403", "503"}
    assert set(paths["/admin/v1/ingestions/held"]["get"]["responses"]) == always | {"422"}
    findings = paths["/admin/v1/ingestions/{job_id}/findings"]["get"]["responses"]
    assert set(findings) == always | {"404"}
    for decision in ("accept", "reject"):
        operation = paths[f"/admin/v1/ingestions/{{job_id}}/{decision}"]["post"]
        assert set(operation["responses"]) == always | {"404", "409"}
        assert "not_held" in operation["responses"]["409"]["description"]
        assert "requestBody" not in operation, "a decision has no body to forge a decider in"
    accept = paths["/admin/v1/ingestions/{job_id}/accept"]["post"]["responses"]
    assert "version_superseded" in accept["409"]["description"]


def test_a_finding_has_no_field_that_could_carry_text() -> None:
    """I-1: a place and counts. A string-typed field is where a digit or a cell would leak."""
    declared = _spec()["components"]["schemas"]["HeldFinding"]
    assert declared["additionalProperties"] is False
    assert set(declared["required"]) == set(declared["properties"])
    kinds = {name: schema["type"] for name, schema in declared["properties"].items()}
    assert set(kinds.values()) == {"integer", "array", "boolean"}
    assert declared["properties"]["bbox"]["items"]["type"] == "number"
    findings = _spec()["components"]["schemas"]["HeldFindings"]["properties"]
    assert not set(findings) & {"decided_by", "text", "content", "values", "filename"}


FINDING = vault.HeldFinding(page=3, bbox=(0.1, 0.2, 0.9, 0.6), numbers=12, missing=1, extra=1)


@pytest_asyncio.fixture
async def held() -> AsyncIterator[tuple[httpx.AsyncClient, str]]:
    """A signed-in knowledge owner's client, and the id of one held job in their organisation."""
    org_id, collection, document = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    queue = FakeIngestionQueue()
    chunks = FakeChunkRepository(FakeRetrieval(), queue=queue)
    chunks.documents[document] = org_id
    job = await queue.create(
        vault.NewIngestionJob(
            collection_id=collection,
            object_id=uuid.uuid4(),
            idempotency_key=KEY,
            request_fingerprint="a" * 64,
            doc_family_id="tariff",
            source_ext="pdf",
            max_attempts=4,
        )
    )
    assert await queue.claim("w1") is not None
    await chunks.hold_version(
        org_id,
        document,
        [vault.NewChunk("masked text", [1.0] + [0.0] * 1023, frozenset({"field-staff"}))],
        datetime.now(UTC),
        hold=vault.JobHold(job.id, "w1", 1, (FINDING,)),
    )
    app = create_app(held_review=FakeHeldReview(queue, chunks, org_id))
    app.state.dev_principal = Principal(
        user_id=str(uuid.uuid4()),
        org_id=org_id,
        groups=frozenset(),
        roles=frozenset({"knowledge_owner"}),
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as made:
        yield made, str(job.id)


async def test_the_held_answers_conform_to_the_contract(
    held: tuple[httpx.AsyncClient, str],
) -> None:
    client, job_id = held
    listing = await client.get("/admin/v1/ingestions/held")
    assert listing.status_code == 200
    _conforms(listing.json(), "HeldList")
    (item,) = listing.json()["items"]
    assert (item["job_id"], item["state"]) == (job_id, "held")
    assert item["failures"] == [
        {"reason": "low_quality", "detail_code": "digit_mismatch", "retryable": False, "pages": [3]}
    ]

    findings = await client.get(f"/admin/v1/ingestions/{job_id}/findings")
    assert findings.status_code == 200
    _conforms(findings.json(), "HeldFindings")
    assert findings.json() == {
        "job_id": job_id,
        "state": "held",
        "findings": [
            {
                "page": 3,
                "bbox": [0.1, 0.2, 0.9, 0.6],
                "numbers": 12,
                "missing": 1,
                "extra": 1,
                "substitutions": 0,
                "unfinished": False,
            }
        ],
    }

    accepted = await client.post(f"/admin/v1/ingestions/{job_id}/accept")
    assert accepted.status_code == 200
    _conforms(accepted.json(), "IngestionStatus")
    assert accepted.json()["state"] == "succeeded"
    decided = await client.get(f"/admin/v1/ingestions/{job_id}/findings")
    _conforms(decided.json(), "HeldFindings")
    assert decided.json()["decision"] == "accepted"

    again = await client.post(f"/admin/v1/ingestions/{job_id}/accept")
    _assert_problem(again, status_code=409, code="not_held")
    _conforms(again.json(), "Problem")


async def test_a_rejected_held_job_conforms_and_leaves_both_lists(
    held: tuple[httpx.AsyncClient, str],
) -> None:
    client, job_id = held
    rejected = await client.post(f"/admin/v1/ingestions/{job_id}/reject")
    assert rejected.status_code == 200
    _conforms(rejected.json(), "IngestionStatus")
    assert rejected.json()["state"] == "quarantined"
    assert (await client.get("/admin/v1/ingestions/held")).json() == {"items": []}
    _assert_problem(
        await client.post(f"/admin/v1/ingestions/{job_id}/reject"), status_code=409, code="not_held"
    )
    _assert_problem(
        await client.post(f"/admin/v1/ingestions/{uuid.uuid4()}/accept"),
        status_code=404,
        code="job_not_found",
    )


async def test_the_held_routes_need_a_session_even_where_the_others_are_open(
    client: httpx.AsyncClient,
) -> None:
    """The fakes-only app leaves ingestion open for local runs; a decision always has a decider."""
    _assert_problem(
        await client.get("/admin/v1/ingestions/held"), status_code=401, code="unauthenticated"
    )
    for decision in ("accept", "reject"):
        _assert_problem(
            await client.post(f"/admin/v1/ingestions/{uuid.uuid4()}/{decision}"),
            status_code=401,
            code="unauthenticated",
        )
