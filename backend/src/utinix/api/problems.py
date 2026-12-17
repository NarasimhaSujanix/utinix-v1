"""RFC 9457 problem details: the one error shape every route and handler answers with."""

from __future__ import annotations

from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

PROBLEM_MEDIA_TYPE = "application/problem+json"
PROBLEM_TYPE_BASE = "https://utinix.invalid/problems"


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
