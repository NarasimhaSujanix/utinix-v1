"""The /admin/v1/ingestions routes.

`contracts/openapi/admin.yaml` is the source of truth. These Pydantic models are hand-written
only because the generator (`make contracts`, Weave) does not exist yet; a contract test
asserts they match the YAML and fails on drift, and they are replaced when the generator
lands. Do not let them diverge in the meantime.

Identity is not a parameter here. `collection_id` says where a document goes; who is asking
comes from the verified session, never from a body or a query (invariant I-2), which is why
`IngestionRequest` forbids extra fields outright rather than ignoring them.

Held documents (ADR 0032): a document whose table numbers two OCR readers disagreed on is
stored but not searchable until a knowledge owner accepts or rejects it. The list and the
findings carry places and counts only (I-1). Accept and reject take no body at all: the
decider is the session's user, and Vault checks the role again in SQL (I-5).

A collection's "What to include" settings (AD-KN-02) are enforced when a job is created, before
it exists: `collections_admin.admit` reads the collection and the stored object from Vault as
the caller and refuses with a typed Problem, which the console shows next to the file.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Header, Query, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from utinix.api.auth import authenticate, forbidden
from utinix.api.collections_admin import Refusal, admit
from utinix.api.lens_adapters import to_job
from utinix.api.problems import Problem, problem_response
from utinix.keystone import Principal
from utinix.lens.api import (
    FailureReason,
    IngestionDeps,
    IngestionError,
    IngestionJob,
    JobState,
    JobStorePort,
    check_filename,
)
from utinix.vault.ports import (
    DECIDERS,
    Caller,
    CollectionAdmin,
    HeldReview,
    IngestionJobRow,
    ReviewOutcome,
)

_log = logging.getLogger("utinix.api.ingestion")

QUARANTINE_PATH = "/admin/v1/ingestions/quarantine"
HELD_PATH = "/admin/v1/ingestions/held"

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
    # The 1-based pages the failure is about; absent when it is not about particular pages.
    pages: list[int] | None = None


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


class HeldList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[IngestionStatus]


class HeldFinding(BaseModel):
    """One doubtful table: its place and counts. No field could carry a digit or a cell (I-1)."""

    model_config = ConfigDict(extra="forbid")

    page: int
    bbox: tuple[float, float, float, float]
    numbers: int
    missing: int
    extra: int
    substitutions: int
    unfinished: bool


class HeldFindings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    state: JobState
    decision: Literal["accepted", "rejected"] | None = None
    decided_at: datetime | None = None
    findings: list[HeldFinding]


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


def to_status(job: IngestionJob) -> IngestionStatus:
    failures = (
        []
        if job.failure is None
        else [
            IngestionFailure(
                reason=job.failure.reason,
                detail_code=job.failure.detail_code or None,
                retryable=job.failure.retryable,
                pages=list(job.failure.pages) or None,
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


def _filename_problem(filename: str | None) -> JSONResponse | None:
    """A 422 for a filename the intake rules refuse, else None.

    Refused here, where the caller can still be told: only the extension is kept with the job,
    so the worker never sees the name to judge it (OWASP file upload: validate the name before
    anything else). The code says what was wrong, never the name itself (I-1).
    """
    if filename is None:
        return None
    try:
        check_filename(filename)
    except IngestionError as error:
        return problem_response(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            title="Filename not allowed",
            code=error.detail_code,
            detail="The filename is not one this service accepts.",
        )
    return None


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

# Why a held document was not decided, as the 409 the contract declares for each.
_CONFLICTS: Final[dict[ReviewOutcome, tuple[str, str]]] = {
    "not_held": (
        "Not waiting for a decision",
        "The job was never held, or it was already accepted or rejected.",
    ),
    "version_superseded": (
        "A newer version is in force",
        "A version of this document written after this one was held is in force. "
        "This one can only be rejected.",
    ),
    "window_ended": (
        "Its period in force is over",
        "The document's last day in force has passed. It can only be rejected.",
    ),
}


def _replayed(existing: IngestionJob, fingerprint: str) -> IngestionAccepted | JSONResponse:
    """The answer to a key already used: the same job for the same body, else a 409."""
    if existing.request_fingerprint != fingerprint:
        # Returning the first job here would silently drop this document.
        return problem_response(
            status_code=status.HTTP_409_CONFLICT,
            title="Idempotency-Key reused",
            code="idempotency_key_reused",
            detail="This key was already used for a different request body.",
        )
    return IngestionAccepted(job_id=existing.job_id, state=existing.state)


def job_not_found() -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_404_NOT_FOUND,
        title="No such ingestion job",
        code="job_not_found",
        detail="The job id is unknown.",
    )


def _review_unavailable() -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        title="Held documents unavailable",
        code="held_review_unavailable",
        detail="Held documents cannot be read or decided now. Try again later.",
    )


def caller_of(who: Principal) -> Caller:
    """The verified caller as Vault takes it (I-2). The dev principal names its user by a
    string, so it gets a UUID derived from its organisation and name, as in
    `knowledge_uploads._staff_id`."""
    try:
        user = uuid.UUID(who.user_id)
    except ValueError:
        user = uuid.uuid5(who.org_id, who.user_id)
    return Caller(org_id=who.org_id, user_id=user, roles=who.roles)


def parse_id(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def _to_findings(row: IngestionJobRow) -> HeldFindings:
    job = to_job(row)
    return HeldFindings(
        job_id=job.job_id,
        state=job.state,
        decision=row.decision,
        decided_at=row.decided_at,
        findings=[
            HeldFinding(
                page=finding.page,
                bbox=finding.bbox,
                numbers=finding.numbers,
                missing=finding.missing,
                extra=finding.extra,
                substitutions=finding.substitutions,
                unfinished=finding.unfinished,
            )
            for finding in row.findings
        ],
    )


_OWNERS_ONLY: Final = "Deciding a held document needs the knowledge owner role."


def _refusal(outcome: ReviewOutcome) -> JSONResponse:
    """Why Vault did not decide the job, as the Problem the contract declares."""
    if outcome == "self_approval":
        return problem_response(
            status_code=status.HTTP_403_FORBIDDEN,
            title="Another owner must decide",
            code="self_approval",
            detail="You started this ingestion, so another knowledge owner must accept it.",
        )
    if outcome in _CONFLICTS:
        title, detail = _CONFLICTS[outcome]
        return problem_response(
            status_code=status.HTTP_409_CONFLICT, title=title, code=outcome, detail=detail
        )
    return job_not_found()


async def _decide(
    store: HeldReview, caller: Caller, job_id: uuid.UUID, *, accept: bool
) -> IngestionStatus | JSONResponse:
    """Accept or reject one held job as `caller`, and answer with the job as it now is."""
    try:
        outcome = await (store.accept if accept else store.reject)(caller, job_id)
        row = await store.get(caller, job_id) if outcome in {"accepted", "rejected"} else None
    except PermissionError:
        # Vault checked the role in SQL and refused (I-5): the session's roles are stale.
        return forbidden(_OWNERS_ONLY)
    except ConnectionError:
        _log.warning("api.ingestion.held_review_unavailable")
        return _review_unavailable()
    # The outcome is one of a fixed set of codes; the job row and the audit keep the ids.
    _log.info("api.ingestion.held_decided", extra={"utinix.outcome": outcome})
    return _refusal(outcome) if row is None else to_status(to_job(row))


def build_router(  # noqa: PLR0915 - one closure per route; the routes themselves are short
    deps: IngestionDeps,
    jobs_for: JobsFor | None = None,
    review: HeldReview | None = None,
    collections: CollectionAdmin | None = None,
) -> APIRouter:
    """Wire the ingest routes to one set of adapters.

    The caller comes from `authenticate` (I-2) and needs a knowledge owner's or a platform
    admin's role (an auditor may read). `jobs_for` scopes the job store to the caller's
    organisation and roles, so Vault's row-level security checks the same roles again. Without
    a caller at all (no Keystone, no dev principal: the in-memory fakes) the routes stay open,
    as they were before Keystone, for local tests only.

    The held routes are never open: a decision needs a decider, so they always authenticate.
    `review` is Vault's held store; None (no database configured) answers 503.
    `collections` is Vault's collection store, which a new job is admitted against; None (no
    database configured, or the open fakes) admits as before.
    """
    router = APIRouter()

    async def reviewer(
        request: Request, roles: tuple[str, ...], denied: str
    ) -> tuple[HeldReview, Caller] | JSONResponse:
        who = await authenticate(request)
        if isinstance(who, JSONResponse):
            return who
        if not who.has_any_role(*roles):
            return forbidden(denied)
        if review is None:
            return _review_unavailable()
        return review, caller_of(who)

    async def decide(http: Request, job_id: str, accept: bool) -> IngestionStatus | JSONResponse:
        found = await reviewer(http, tuple(sorted(DECIDERS)), _OWNERS_ONLY)
        if isinstance(found, JSONResponse):
            return found
        store, caller = found
        parsed = parse_id(job_id)
        if parsed is None:
            return job_not_found()
        return await _decide(store, caller, parsed, accept=accept)

    async def caller_jobs(
        request: Request, roles: tuple[str, ...]
    ) -> tuple[JobStorePort, Principal | None] | JSONResponse:
        app = request.app.state
        if getattr(app, "keystone", None) is None and getattr(app, "dev_principal", None) is None:
            return deps.jobs, None
        who = await authenticate(request)
        if isinstance(who, JSONResponse):
            return who
        if not who.has_any_role(*roles):
            return forbidden("Ingestion needs the knowledge owner or platform admin role.")
        return (jobs_for(who) if jobs_for is not None else deps.jobs), who

    async def admitted(
        who: Principal | None, request: IngestionRequest
    ) -> date | JSONResponse | None:
        """The job's effective date once the collection admits the file, or its refusal."""
        if who is None or collections is None:
            return request.effective_from
        try:
            return await admit(
                collections,
                who,
                collection_ref=request.collection_id,
                object_ref=request.object_ref,
                filename=request.filename,
                effective_from=request.effective_from,
            )
        except Refusal as refused:
            return refused.response()

    async def jobs(request: Request, roles: tuple[str, ...]) -> JobStorePort | JSONResponse:
        found = await caller_jobs(request, roles)
        return found if isinstance(found, JSONResponse) else found[0]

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
        found = await caller_jobs(http, WRITERS)
        if isinstance(found, JSONResponse):
            return found
        store, who = found
        bad_key = _key_problem(idempotency_key) or _filename_problem(request.filename)
        if bad_key is not None:
            return bad_key
        assert idempotency_key is not None  # noqa: S101 - _key_problem rejected None
        fingerprint = request_fingerprint(request)
        existing = await store.find_by_key(idempotency_key)
        if existing is not None:
            response.status_code = status.HTTP_202_ACCEPTED
            return _replayed(existing, fingerprint)
        effective_from = await admitted(who, request)
        if isinstance(effective_from, JSONResponse):
            return effective_from
        job = IngestionJob(
            job_id=str(uuid.uuid4()),
            collection_id=request.collection_id,
            object_ref=request.object_ref,
            doc_family_id=request.doc_family_id,
            state=JobState.PENDING,
            filename=request.filename,
            effective_from=effective_from,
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
        return QuarantineList(items=[to_status(job) for job in held])

    @router.get(
        HELD_PATH,
        operation_id="listHeldIngestions",
        response_model=HeldList,
        response_model_exclude_none=True,
    )
    async def list_held(
        http: Request,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> HeldList | JSONResponse:
        found = await reviewer(http, READERS, "Held documents need an admin or auditor role.")
        if isinstance(found, JSONResponse):
            return found
        store, caller = found
        try:
            rows = await store.held(caller, limit)
        except ConnectionError:
            _log.warning("api.ingestion.held_review_unavailable")
            return _review_unavailable()
        return HeldList(items=[to_status(to_job(row)) for row in rows])

    @router.get(
        "/admin/v1/ingestions/{job_id}/findings",
        operation_id="getIngestionFindings",
        response_model=HeldFindings,
        response_model_exclude_none=True,
    )
    async def get_findings(http: Request, job_id: str) -> HeldFindings | JSONResponse:
        found = await reviewer(http, READERS, "Held documents need an admin or auditor role.")
        if isinstance(found, JSONResponse):
            return found
        store, caller = found
        parsed = parse_id(job_id)
        try:
            row = None if parsed is None else await store.get(caller, parsed)
        except ConnectionError:
            _log.warning("api.ingestion.held_review_unavailable")
            return _review_unavailable()
        return job_not_found() if row is None else _to_findings(row)

    @router.post(
        "/admin/v1/ingestions/{job_id}/accept",
        operation_id="acceptHeldIngestion",
        response_model=IngestionStatus,
        response_model_exclude_none=True,
    )
    async def accept_held(http: Request, job_id: str) -> IngestionStatus | JSONResponse:
        return await decide(http, job_id, accept=True)

    @router.post(
        "/admin/v1/ingestions/{job_id}/reject",
        operation_id="rejectHeldIngestion",
        response_model=IngestionStatus,
        response_model_exclude_none=True,
    )
    async def reject_held(http: Request, job_id: str) -> IngestionStatus | JSONResponse:
        return await decide(http, job_id, accept=False)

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
            return job_not_found()
        return to_status(job)

    return router


__all__ = [
    "HeldFinding",
    "HeldFindings",
    "HeldList",
    "IngestionAccepted",
    "IngestionFailure",
    "IngestionRequest",
    "IngestionStatus",
    "JobsFor",
    "Problem",
    "QuarantineList",
    "build_router",
    "caller_of",
    "job_not_found",
    "parse_id",
    "problem_response",
    "request_fingerprint",
    "to_status",
]
