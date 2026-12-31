"""Composition root for the api deployable: wires adapters to ports, holds no logic.

Every error leaves here as application/problem+json with a stable `code`, because that is what
the contracts declare and what the generated client is typed for. FastAPI's own 422 and 404/405
envelopes (`{"detail": ...}`) carry no `code`, so a client branching on one would fall through
every case silently.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Final, cast

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from utinix import __version__
from utinix.api.artifacts import router as artifacts_router
from utinix.api.auth import router as auth_router
from utinix.api.chat import router as chat_router
from utinix.api.chat_files import router as chat_files_router
from utinix.api.chats import router as chats_router
from utinix.api.collections_admin import build_router as build_collections_router
from utinix.api.files import FileServices
from utinix.api.files import router as files_router
from utinix.api.gateway_admin import GatewayAdmin
from utinix.api.gateway_admin import build_router as build_gateway_admin_router
from utinix.api.guardrails_admin import build_router as build_guardrails_admin_router
from utinix.api.ingestion import JobsFor
from utinix.api.ingestion import build_router as build_ingestion_router
from utinix.api.knowledge import build_router as build_knowledge_router
from utinix.api.knowledge_suggestions import READ_SECONDS as SUGGESTION_READ_SECONDS
from utinix.api.knowledge_suggestions import build_router as build_suggestions_router
from utinix.api.knowledge_uploads import KnowledgeFiles, StoresFor, build_upload_router
from utinix.api.monitoring import router as monitoring_router
from utinix.api.monitoring_alerts import build_router as build_monitoring_alerts_router
from utinix.api.monitoring_usage import build_router as build_monitoring_usage_router
from utinix.api.problems import problem_response
from utinix.api.read_quality import build_router as build_read_quality_router
from utinix.api.suggestions import router as suggestions_router
from utinix.api.uploads import router as uploads_router
from utinix.api.wiring import ChatServices, build_ingestion_deps
from utinix.keystone import Keystone
from utinix.lens.api import IngestionDeps
from utinix.pulse import TelemetryMiddleware
from utinix.pulse.alerts import AlertCentre
from utinix.vault.ports import (
    CollectionAdmin,
    HeldReview,
    KnowledgeReader,
    KnowledgeSuggestions,
    MonitoringStore,
    ReadingReview,
)

health = APIRouter()

# Stable codes per status. Anything not listed gets `http_error`, so a new status cannot
# reach a client as an untyped envelope.
_HTTP_CODES: Final[dict[int, str]] = {
    400: "bad_request",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    415: "unsupported_media_type",
    429: "rate_limited",
}
_HTTP_TITLES: Final[dict[int, str]] = {
    404: "No such resource",
    405: "Method not allowed",
}
# Field locations may be reported; submitted values may not (invariant I-1). A location is
# still caller-controlled for an unexpected key, so it is reduced to this safe alphabet.
_SAFE_LOCATION = re.compile(r"[^A-Za-z0-9_.\[\]-]")
_MAX_LOCATION = 64
_MAX_LOCATIONS = 10


def _safe_location(error: Mapping[str, object]) -> str:
    """`body.effective_from (date_from_datetime_parsing)` - where and what kind, never what."""
    loc: object = error.get("loc")
    # Pydantic types `loc` as a tuple of untyped parts; narrow it to something printable.
    parts = cast("Sequence[object]", loc) if isinstance(loc, tuple | list) else ()
    where = ".".join(str(part) for part in parts) or "body"
    kind = str(error.get("type", "invalid"))
    trimmed = _SAFE_LOCATION.sub("?", where)[:_MAX_LOCATION]
    return f"{trimmed} ({_SAFE_LOCATION.sub('?', kind)[:_MAX_LOCATION]})"


async def _on_validation_error(_: Request, exc: Exception) -> JSONResponse:
    """422 as Problem. Pydantic's own errors carry `input`, i.e. the caller's text, so the
    detail is rebuilt from locations and error kinds only."""
    errors: Sequence[Mapping[str, object]] = (
        exc.errors() if isinstance(exc, RequestValidationError) else []
    )
    locations = [_safe_location(error) for error in errors[:_MAX_LOCATIONS]]
    detail = "The request is not valid at: " + ("; ".join(locations) or "an unnamed field")
    return problem_response(
        status_code=422,
        title="The request is not valid",
        code="validation_failed",
        detail=detail,
    )


async def _on_http_error(_: Request, exc: Exception) -> JSONResponse:
    """404, 405 and every routed HTTPException as Problem.

    405 is deliberately not declared per-operation in the contract: it is produced by the
    router for any method the document does not define, so declaring it would repeat on every
    operation without giving a client a branch it could not already derive. What matters is
    that the envelope is the declared one, which is what this handler guarantees.
    """
    status_code = exc.status_code if isinstance(exc, StarletteHTTPException) else 500
    code = _HTTP_CODES.get(status_code, "http_error")
    response = problem_response(
        status_code=status_code,
        title=_HTTP_TITLES.get(status_code, "Request failed"),
        code=code,
        # Never `exc.detail`: for a routed HTTPException that string is ours, but for 404 it
        # would be derived from the path the caller asked for.
        detail="The request could not be served at this path and method.",
    )
    # Keep protocol metadata such as Allow (required on 405), WWW-Authenticate and
    # Retry-After when replacing the framework's error body.
    if isinstance(exc, StarletteHTTPException) and exc.headers:
        response.headers.update(exc.headers)
    return response


async def _on_unhandled_error(_: Request, exc: Exception) -> JSONResponse:
    """A crash still leaves as Problem. Starlette re-raises afterwards, so the traceback
    still reaches the logs and the test client; only the wire format is fixed here."""
    return problem_response(
        status_code=500,
        title="Internal error",
        code="internal_error",
        detail="The request failed. The incident is logged; nothing is echoed back.",
    )


@health.get("/api/v1/healthz", operation_id="getHealth")
async def get_health() -> dict[str, str]:
    """Liveness probe. Readiness (model warm-up, DB) arrives with the Bedrock charts."""
    return {"status": "ok", "version": __version__}


@health.get("/admin/v1/healthz", operation_id="getAdminHealth")
async def get_admin_health() -> dict[str, str]:
    """Liveness probe for the admin API surface."""
    return {"status": "ok", "version": __version__}


def create_app(  # noqa: PLR0913 - keyword-only; one injectable store per group of routes
    chat: ChatServices | None = None,
    ingestion_deps: IngestionDeps | None = None,
    *,
    keystone: Keystone | None = None,
    jobs_for: JobsFor | None = None,
    stores_for: StoresFor | None = None,
    held_review: HeldReview | None = None,
    files: FileServices | None = None,
    readings: ReadingReview | None = None,
    gateway_admin: GatewayAdmin | None = None,
    collections: CollectionAdmin | None = None,
    knowledge: KnowledgeReader | None = None,
    monitoring: MonitoringStore | None = None,
    alerts: AlertCentre | None = None,
    knowledge_suggestions: KnowledgeSuggestions | None = None,
) -> FastAPI:
    """Build the API.

    `chat` and `ingestion_deps` are injectable so tests and future deployments choose their own
    adapters; omitted, the chat endpoint answers 503 and the ingestion routes use the fakes in
    `wiring`. With `keystone`, every route takes its caller from a signed-in session; without
    it, from the dev principal in `chat` (server configuration). `jobs_for` gives the ingestion
    routes a job store scoped to each caller's organisation and roles, and `stores_for` gives
    the knowledge upload route their object store; omitted, that route answers 503.
    `held_review` is Vault's store of held documents, for the routes that list, accept and
    reject them; omitted, those routes answer 503.
    routes a job store scoped to each caller's organisation and roles. Without `files`, the
    /api/v1/files routes answer 503 `files_disabled` (capability off).
    `readings` is Vault's Read Quality, for the routes that show and answer it; omitted, 503.
    `gateway_admin` is what the AI gateway admin routes read (#622); omitted, they answer 503.
    The guardrails admin routes read Shield; the Topic rails page shows `chat`'s Shield's rails.
    `collections` is Vault's store of knowledge collections, for the admin collection routes
    (AD-KN-01/02/03); omitted, they answer 503.
    `knowledge` is Vault's reader of the collections an employee may read, for the chat app's
    /api/v1/knowledge reads; omitted, they answer 503. `knowledge_suggestions` is Vault's store
    of the files people send in for them (ADR 0042); omitted, sending and deciding answer 503.
    `monitoring` is Vault's usage totals and feedback reviews, for Monitoring & audit (AD-MO-01);
    omitted, those routes answer 503.
    `alerts` reads this machine's Alertmanager and Prometheus, for Monitoring & audit > Alerts;
    omitted, those routes answer 503.
    """
    app = FastAPI(
        title="Utinix AI",
        version=__version__,
        # contracts/openapi/*.yaml is the source of truth; FastAPI does not publish its own.
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
        # FastAPI >= 0.16x has built-in OpenTelemetry that records raw URLs and duplicates
        # Pulse's request span. Pulse owns telemetry (I-1), so the native layer is off.
        telemetry={
            "tracing": False,
            "metrics": False,
            "logs": False,
            "operation_spans": False,
            "auto_configure": False,
        },
    )
    app.add_exception_handler(RequestValidationError, _on_validation_error)
    app.add_exception_handler(StarletteHTTPException, _on_http_error)
    app.add_exception_handler(Exception, _on_unhandled_error)
    app.include_router(health)
    app.include_router(auth_router)
    app.include_router(chat_router)
    app.include_router(chats_router)
    app.include_router(chat_files_router)
    app.include_router(suggestions_router)
    app.include_router(artifacts_router)
    app.include_router(uploads_router)
    app.include_router(monitoring_router)
    app.include_router(
        build_ingestion_router(
            ingestion_deps or build_ingestion_deps(), jobs_for, held_review, collections
        )
    )
    app.include_router(build_upload_router(KnowledgeFiles(stores_for)))
    app.include_router(build_read_quality_router(readings))
    app.include_router(files_router)
    app.include_router(build_gateway_admin_router(gateway_admin))
    app.include_router(build_guardrails_admin_router(None if chat is None else chat.shield_engine))
    app.include_router(build_collections_router(collections))
    app.include_router(build_monitoring_usage_router(monitoring))
    app.include_router(build_monitoring_alerts_router(alerts))
    app.include_router(build_knowledge_router(knowledge, knowledge_suggestions))
    sent_in = KnowledgeFiles(stores_for, SUGGESTION_READ_SECONDS)
    app.include_router(
        build_suggestions_router(knowledge, knowledge_suggestions, sent_in, collections)
    )
    app.state.chat = chat  # None: the chat endpoint answers 503
    app.state.keystone = keystone
    app.state.files = files
    app.state.dev_principal = None if keystone is not None or chat is None else chat.principal
    app.add_middleware(TelemetryMiddleware)
    return app
