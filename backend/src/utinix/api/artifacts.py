"""Artifact read routes and the artifacts capability (ADR 0029 step 3).

Three read routes:

- ``GET /api/v1/artifacts`` — the caller's own artifacts, newest first, paginated
- ``GET /api/v1/artifacts/{id}`` — metadata for one artifact, with ``?version=N`` loading the
  body for that version (defaults to the current one)
- ``GET /api/v1/artifacts/{id}/versions`` — every version of one artifact, newest first,
  without bodies

And one capability-flag read:

- ``GET /api/v1/capabilities`` — an open map of booleans; ``artifacts`` is true only when
  ``ChatServices.artifacts`` is wired. Converse's ``PhaseGate`` reads this to decide whether
  to show the rail item.

Identity comes only from the verified session (I-2). RLS in the adapter keeps every read to
the caller's own rows (I-5): a cross-user id answers 404, same as a missing one. Nothing in
these routes logs titles or bodies (I-1).

Publish, share, comments and download stay mock-only in Converse; they need I-10 tokens (ADR
0025) and are not in this PR.

Owner: Weave (Madhan).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from utinix.api.auth import authenticate
from utinix.api.problems import problem_response
from utinix.api.wiring import ChatServices
from utinix.vault.ports import StoredArtifact

router = APIRouter()

_DEFAULT_LIMIT = 50


def _problem(status: int, code: str, detail: str) -> Response:
    return problem_response(status_code=status, title=detail, code=code, detail=detail)


def _services(request: Request) -> ChatServices | None:
    return getattr(request.app.state, "chat", None)


def _summary(artifact: StoredArtifact) -> dict[str, object]:
    return {
        "id": str(artifact.id),
        "type": artifact.type,
        "title": artifact.title.value,
        "updatedAt": artifact.updated_at.isoformat(),
    }


def _parse_uuid(raw: str) -> UUID | None:
    try:
        return UUID(raw)
    except ValueError:
        return None


@router.get("/api/v1/capabilities", operation_id="getCapabilities")
async def get_capabilities(request: Request) -> Response:
    """Open map of feature flags. Named flags are server configuration (I-2); the request body
    and query cannot change them."""
    services = _services(request)
    body: dict[str, bool] = {
        "artifacts": services is not None and services.artifacts is not None,
    }
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


@router.get("/api/v1/artifacts", operation_id="listArtifacts")
async def list_artifacts(request: Request) -> Response:
    services = _services(request)
    if services is None or services.artifacts is None:
        return _problem(503, "artifacts_unavailable", "Artifacts are not enabled on this server")
    principal = await authenticate(request)
    if isinstance(principal, JSONResponse):
        return principal
    scope = request.query_params.get("scope", "mine")
    if scope != "mine":
        # Only ``mine`` is served in step 3; shared and published need I-10 tokens (ADR 0025)
        # and their own PR. An unknown scope is a client bug — empty answer, not a 400.
        return JSONResponse({"items": []}, headers={"Cache-Control": "no-store"})
    cursor = request.query_params.get("cursor") or None
    artifact_type = request.query_params.get("type") or None
    q = request.query_params.get("q") or None
    try:
        page = await services.artifacts.list_mine(
            services.requester_for(principal),
            limit=_DEFAULT_LIMIT,
            cursor=cursor,
            artifact_type=artifact_type,
            q=q,
        )
    except ValueError:
        return _problem(400, "bad_request", "cursor is not valid")
    body: dict[str, Any] = {
        "items": [_summary(a) for a in page.items],
    }
    if page.cursor is not None:
        body["nextCursor"] = page.cursor
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


@router.get("/api/v1/artifacts/{artifact_id}", operation_id="getArtifact")
async def get_artifact(artifact_id: str, request: Request) -> Response:  # noqa: PLR0911 - one guard per invariant, no bundling
    services = _services(request)
    if services is None or services.artifacts is None:
        return _problem(503, "artifacts_unavailable", "Artifacts are not enabled on this server")
    principal = await authenticate(request)
    if isinstance(principal, JSONResponse):
        return principal
    parsed = _parse_uuid(artifact_id)
    if parsed is None:
        return _problem(404, "not_found", "No such artifact")
    who = services.requester_for(principal)
    stored = await services.artifacts.get(who, parsed)
    if stored is None:
        return _problem(404, "not_found", "No such artifact")
    version_arg = request.query_params.get("version")
    version_number = stored.current_version
    if version_arg is not None:
        try:
            version_number = int(version_arg)
            if version_number < 1:
                raise ValueError
        except ValueError:
            return _problem(400, "bad_request", "version must be a positive integer")
    version = await services.artifacts.get_version(who, parsed, version_number, with_body=True)
    if version is None:
        return _problem(404, "not_found", "No such version")
    body: dict[str, Any] = {
        **_summary(stored),
        "chatId": str(stored.chat_id),
        "versions": stored.current_version,
        "html": "",  # MR-37: Weave never stores HTML, the field stays empty.
        "lang": "",
    }
    if stored.type == "Code" and version.body is not None:
        body["code"] = version.body.value
    elif version.body is not None:
        # The rendered markdown body for a Document; Converse renders it with the same block
        # stack it uses for a chat answer (ADR 0026).
        body["code"] = version.body.value
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


@router.get("/api/v1/artifacts/{artifact_id}/versions", operation_id="listArtifactVersions")
async def list_artifact_versions(artifact_id: str, request: Request) -> Response:
    services = _services(request)
    if services is None or services.artifacts is None:
        return _problem(503, "artifacts_unavailable", "Artifacts are not enabled on this server")
    principal = await authenticate(request)
    if isinstance(principal, JSONResponse):
        return principal
    parsed = _parse_uuid(artifact_id)
    if parsed is None:
        return JSONResponse([], headers={"Cache-Control": "no-store"})
    who = services.requester_for(principal)
    versions = await services.artifacts.list_versions(who, parsed)
    body = [
        {
            "version": v.version,
            "at": v.created_at.isoformat(),
            # The contract's ``UserRef`` requires ``name``: we don't resolve user ids to
            # names here (I-1 — the UUID is already an opaque reference), so echo the id in
            # both fields. A client that needs a display name reads it from the chat scope's
            # participant list, where identity is attached to the session (I-2).
            "by": {"id": str(v.created_by), "name": str(v.created_by)},
        }
        for v in versions
    ]
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


__all__ = ["router"]
