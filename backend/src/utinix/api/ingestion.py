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
from collections.abc import Callable
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Header, Query, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from utinix.api.auth import authenticate, forbidden
from utinix.api.problems import Problem, problem_response
from utinix.keystone import Principal
from utinix.lens.api import FailureReason, IngestionDeps, IngestionJob, JobState, JobStorePort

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
    doc_family_id: str | None = Field(default=None, max_length=200)
    filename: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None

    @model_validator(mode="after")
    def _window_is_forward(self) -> IngestionRequest:
        if (
            self.effective_from is not None
            and self.effective_to is not None
            and self.effective_to <= self.effective_from
        ):
            raise ValueError("effective_to must be after effective_from")
        return self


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


def _key_problem(idempotency_key: str | None) -> JSONResponse | None:
    """Why an Idempotency-Key cannot be used, or None."""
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
    return None


JobsFor = Callable[[Principal], JobStorePort]
WRITERS = ("knowledge_owner", "platform_admin")
READERS = (*WRITERS, "auditor")


def build_router(deps: IngestionDeps, jobs_for: JobsFor | None = None) -> APIRouter:
    """Wire the ingest routes to one set of adapters.

    The caller comes from `authenticate` (I-2) and needs a knowledge owner's or a platform
    admin's role (an auditor may read). `jobs_for` scopes the job store to the caller's
    organisation and roles, so Vault's row-level security checks the same roles again. Without
    a caller at all (no Keystone, no dev principal: the in-memory fakes) the routes stay open,
    as they were before Keystone, for local tests only.
    """
    router = APIRouter()

    async def jobs(request: Request, roles: tuple[str, ...]) -> JobStorePort | JSONResponse:
        app = request.app.state
        if getattr(app, "keystone", None) is None and getattr(app, "dev_principal", None) is None:
            return deps.jobs
        who = await authenticate(request)
        if isinstance(who, JSONResponse):
            return who
        if not who.has_any_role(*roles):
            return forbidden("Ingestion needs the knowledge owner or platform admin role.")
        return jobs_for(who) if jobs_for is not None else deps.jobs

    @router.post(
        "/admin/v1/ingestions",
        operation_id="createIngestion",
        status_code=status.HTTP_202_ACCEPTED,
        response_model=IngestionAccepted,
    )
    async def create_ingestion(
        http: Request,
        request: IngestionRequest,
        response: Response,
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> IngestionAccepted | JSONResponse:
        store = await jobs(http, WRITERS)
        if isinstance(store, JSONResponse):
            return store
        bad_key = _key_problem(idempotency_key)
        if bad_key is not None:
            return bad_key
        assert idempotency_key is not None  # noqa: S101 - _key_problem rejected None
        fingerprint = request_fingerprint(request)
        existing = await store.find_by_key(idempotency_key)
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
        try:
            created = await store.create(job, idempotency_key=idempotency_key)
        except LookupError:
            # The job store could not resolve collection_id or object_ref for this org. Which
            # one is said, but not the value: it is caller input (I-1).
            return problem_response(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                title="Unknown collection or object",
                code="unknown_reference",
                detail="collection_id or object_ref does not name one of this organisation's.",
            )
        return IngestionAccepted(job_id=created.job_id, state=created.state)

    @router.get(
        QUARANTINE_PATH,
        operation_id="listQuarantinedIngestions",
        response_model=QuarantineList,
        # Only `detail_code` is nullable under here; absent, the contract wants it absent.
        response_model_exclude_none=True,
    )
    async def list_quarantined(
        http: Request,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> QuarantineList | JSONResponse:
        store = await jobs(http, READERS)
        if isinstance(store, JSONResponse):
            return store
        held = await store.list_quarantined(limit=limit)
        return QuarantineList(items=[_to_status(job) for job in held])

    @router.get(
        "/admin/v1/ingestions/{job_id}",
        operation_id="getIngestion",
        response_model=IngestionStatus,
        response_model_exclude_none=True,
    )
    async def get_ingestion(http: Request, job_id: str) -> IngestionStatus | JSONResponse:
        store = await jobs(http, READERS)
        if isinstance(store, JSONResponse):
            return store
        job = await store.get(job_id)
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
    "JobsFor",
    "Problem",
    "QuarantineList",
    "build_router",
    "problem_response",
    "request_fingerprint",
]
