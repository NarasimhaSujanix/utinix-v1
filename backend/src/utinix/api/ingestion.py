"""The /admin/v1/ingestions routes.

`contracts/openapi/admin.yaml` is the source of truth. These Pydantic models are hand-written
only because the generator (`make contracts`, Weave) does not exist yet; a contract test
asserts they match the YAML and fails on drift, and they are replaced when the generator
lands. Do not let them diverge in the meantime.

Identity is not a parameter here. `collection_id` says where a document goes; who is asking
comes from the verified session, never from a body or a query (invariant I-2), which is why
`IngestionRequest` forbids extra fields outright rather than ignoring them.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Header, Query, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from utinix.lens.api import FailureReason, IngestionDeps, IngestionJob, JobState

PROBLEM_MEDIA_TYPE = "application/problem+json"
PROBLEM_TYPE_BASE = "https://utinix.invalid/problems"
QUARANTINE_PATH = "/admin/v1/ingestions/quarantine"

# admin.yaml constrains the Idempotency-Key header; the bounds live here so the 400 can say
# which rule was broken instead of collapsing into FastAPI's 422 body-validation bucket.
IDEMPOTENCY_KEY_MIN = 8
IDEMPOTENCY_KEY_MAX = 255


class IngestionRequest(BaseModel):
    """What a caller sends to ingest one stored object."""

    model_config = ConfigDict(extra="forbid")

    collection_id: str = Field(min_length=1)
    object_ref: str = Field(min_length=1)
    doc_family_id: str | None = None
    filename: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None


class IngestionFailure(BaseModel):
    """Why a document did not become chunks. Carries a slug, never content."""

    model_config = ConfigDict(extra="forbid")

    # The enum, not `str`: a bare `str` would let response_model serialise any value and the
    # generated client's switch over the nine declared reasons would gain a silent default.
    reason: FailureReason
    # Optional in the contract and described as "a short stable slug", so an absent one is
    # omitted rather than emitted as "". The routes serialise with exclude_none for this.
    detail_code: str | None = None
    retryable: bool = False


class IngestionAccepted(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    state: JobState


class IngestionStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    collection_id: str
    state: JobState
    chunk_count: int
    failures: list[IngestionFailure]


class QuarantineList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[IngestionStatus]


class Problem(BaseModel):
    """RFC 9457 problem details. `code` is the stable key clients branch on, not `title`."""

    model_config = ConfigDict(extra="forbid")

    type: str
    title: str
    status: int
    detail: str | None = None
    code: str


def problem_response(*, status_code: int, title: str, code: str, detail: str) -> JSONResponse:
    """RFC 9457 problem details with a stable machine-readable code.

    Shared with the app-wide exception handlers so that a hand-written refusal and a framework
    rejection are the same shape on the wire. `detail` is written by the caller of this
    function and must never contain request content (invariant I-1).
    """
    body = Problem(
        type=f"{PROBLEM_TYPE_BASE}/{code}",
        title=title,
        status=status_code,
        detail=detail,
        code=code,
    )
    return JSONResponse(
        status_code=status_code,
        media_type=PROBLEM_MEDIA_TYPE,
        content=body.model_dump(exclude_none=True),
    )


def request_fingerprint(request: IngestionRequest) -> str:
    """A stable hash of the whole request body, for comparing two uses of one key.

    Canonical JSON (sorted keys, no spaces, dates as ISO strings) so that re-sending the same
    body with its keys in another order is still the same request. Comparing a subset of the
    fields would let a second request's supersession target and validity window be discarded
    behind a 202.
    """
    canonical = json.dumps(
        request.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _to_status(job: IngestionJob) -> IngestionStatus:
    failures = (
        []
        if job.failure is None
        else [
            IngestionFailure(
                reason=job.failure.reason,
                detail_code=job.failure.detail_code or None,
                retryable=job.failure.retryable,
            )
        ]
    )
    return IngestionStatus(
        job_id=job.job_id,
        collection_id=job.collection_id,
        state=job.state,
        chunk_count=job.chunk_count,
        failures=failures,
    )


def build_router(deps: IngestionDeps) -> APIRouter:
    """Wire the ingest routes to one set of adapters."""
    router = APIRouter()

    @router.post(
        "/admin/v1/ingestions",
        operation_id="createIngestion",
        status_code=status.HTTP_202_ACCEPTED,
        response_model=IngestionAccepted,
    )
    async def create_ingestion(
        request: IngestionRequest,
        response: Response,
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> IngestionAccepted | JSONResponse:
        if idempotency_key is None:
            return problem_response(
                status_code=status.HTTP_400_BAD_REQUEST,
                title="Idempotency-Key is required",
                code="idempotency_key_required",
                detail="Mutating admin calls must carry an Idempotency-Key header.",
            )
        if not IDEMPOTENCY_KEY_MIN <= len(idempotency_key) <= IDEMPOTENCY_KEY_MAX:
            # Present but unusable, including the empty string: malformed, not missing. A
            # caller told "it is missing" would retry with the same broken key forever.
            return problem_response(
                status_code=status.HTTP_400_BAD_REQUEST,
                title="Idempotency-Key is malformed",
                code="idempotency_key_malformed",
                detail=(
                    f"Idempotency-Key must be {IDEMPOTENCY_KEY_MIN} to "
                    f"{IDEMPOTENCY_KEY_MAX} characters long."
                ),
            )

        fingerprint = request_fingerprint(request)
        existing = await deps.jobs.find_by_key(idempotency_key)
        if existing is not None:
            if existing.request_fingerprint != fingerprint:
                # Returning the first job here would silently drop this document.
                return problem_response(
                    status_code=status.HTTP_409_CONFLICT,
                    title="Idempotency-Key reused",
                    code="idempotency_key_reused",
                    detail="This key was already used for a different request body.",
                )
            response.status_code = status.HTTP_202_ACCEPTED
            return IngestionAccepted(job_id=existing.job_id, state=existing.state)

        job = IngestionJob(
            job_id=str(uuid.uuid4()),
            collection_id=request.collection_id,
            object_ref=request.object_ref,
            doc_family_id=request.doc_family_id,
            state=JobState.PENDING,
            filename=request.filename,
            effective_from=request.effective_from,
            effective_to=request.effective_to,
            request_fingerprint=fingerprint,
        )
        created = await deps.jobs.create(job, idempotency_key=idempotency_key)
        return IngestionAccepted(job_id=created.job_id, state=created.state)

    @router.get(
        QUARANTINE_PATH,
        operation_id="listQuarantinedIngestions",
        response_model=QuarantineList,
        # Only `detail_code` is nullable under here; absent, the contract wants it absent.
        response_model_exclude_none=True,
    )
    async def list_quarantined(
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> QuarantineList:
        jobs = await deps.jobs.list_quarantined(limit=limit)
        return QuarantineList(items=[_to_status(job) for job in jobs])

    @router.get(
        "/admin/v1/ingestions/{job_id}",
        operation_id="getIngestion",
        response_model=IngestionStatus,
        response_model_exclude_none=True,
    )
    async def get_ingestion(job_id: str) -> IngestionStatus | JSONResponse:
        job = await deps.jobs.get(job_id)
        if job is None:
            return problem_response(
                status_code=status.HTTP_404_NOT_FOUND,
                title="No such ingestion job",
                code="job_not_found",
                detail="The job id is unknown.",
            )
        return _to_status(job)

    return router


__all__ = [
    "IngestionAccepted",
    "IngestionFailure",
    "IngestionRequest",
    "IngestionStatus",
    "Problem",
    "QuarantineList",
    "build_router",
    "problem_response",
    "request_fingerprint",
]
