"""The /admin/v1/guardrails read routes: the console's Personal data and Topic rails pages.

`contracts/openapi/admin.yaml` is the source of truth; these Pydantic models are hand-written
until the generator exists, and a contract test asserts they match the YAML. Everything comes
from Shield's public surface, so the console shows what the chat path does: identifier rows and
the masker (AD-SF-04/05), live custom patterns (AD-SF-06) and the topic rails of the chat path's
Shield (AD-SF-07). Read-only: adding a pattern or changing a rail needs a stored four-eyes
ChangeRequest (I-9), not built yet. The mask preview stores nothing and logs neither the sample
nor the result (I-1). Identity comes from the console session only (I-2).

Owner: Shield + Proof (Kartick), with Converse admin (Joel) for the screens.
"""

from __future__ import annotations

from typing import Final

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from utinix.api.auth import require_permission
from utinix.api.problems import problem_response
from utinix.keystone import Principal
from utinix.keystone.access import Permission
from utinix.shield import api as shield

MAX_SAMPLE_CHARS: Final = 4000
_MAX_BODY_BYTES: Final = 64 * 1024  # 4,000 characters, even JSON-escaped, fit inside this
_ACRONYMS: Final = frozenset({"hr", "sop"})


class PiiRow(BaseModel):
    id: str
    identifier: str
    detection: str
    inPrompts: str
    inAnswers: str
    inLogs: str
    example: str
    custom: bool


class PiiRowList(BaseModel):
    items: list[PiiRow]
    total: int


class PiiMaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(max_length=MAX_SAMPLE_CHARS)


class PiiMaskFound(BaseModel):
    identifier: str
    count: int


class PiiMaskResult(BaseModel):
    masked: str
    found: list[PiiMaskFound]


class TopicRail(BaseModel):
    id: str
    assistant: str
    allowed: list[str]
    blocked: list[str]
    refusal: str
    pending: bool


class TopicRailList(BaseModel):
    items: list[TopicRail]
    total: int


def _pii_row(*values: str | bool) -> PiiRow:
    return PiiRow.model_validate(dict(zip(PiiRow.model_fields, values, strict=True)))


def pii_view() -> PiiRowList:
    """Shield's identifier rows, then the live custom patterns, if any."""
    rows = [(str(r.kind), r.identifier, r.detection, r.prompts, r.answers, r.logs,
             r.example_after_masking, False) for r in shield.pii_rows()]  # fmt: skip
    live, act = shield.live_patterns(), shield.PII_ACTION_LABEL
    for p in live.patterns if live else ():
        example = shield.mask_for_logs(p.should_match[0]).value if p.should_match else ""
        rows.append((p.id, p.label, p.regex, act[p.prompt], act[p.answer], act[p.log], example,
                     True))  # fmt: skip
    items = [_pii_row(*row) for row in rows]
    return PiiRowList(items=items, total=len(items))


def mask_view(text: str) -> PiiMaskResult:
    """``text`` masked as the chat path masks a question: the built-in rules, then the live
    custom patterns. Counts are named by the identifier's label, or the pattern's."""
    live = shield.live_patterns()
    preview = shield.try_masking(text, live)
    names = {str(r.kind): r.identifier for r in shield.pii_rows()}
    names |= {p.id: p.label for p in (live.patterns if live else ())}
    found = [PiiMaskFound(identifier=names.get(k, k), count=n) for k, n in preview.counts.items()]
    return PiiMaskResult(masked=preview.text.value, found=[f for f in found if f.count > 0])


def _assistant_name(assistant_id: str) -> str:
    name = " ".join(w.upper() if w in _ACRONYMS else w for w in assistant_id.split("_"))
    return name[:1].upper() + name[1:]


def topics_view(engine: shield.Shield | None) -> TopicRailList:
    """The rails the chat path's Shield holds for each assistant, else the starting seeds.
    ``pending`` is false until ChangeRequests are stored (I-9)."""
    items = [
        TopicRail(
            id=s.assistant_id,
            assistant=_assistant_name(s.assistant_id),
            allowed=[t.label for t in s.allowed],
            blocked=[t.label for t in s.blocked],
            refusal=s.refusal.get("en", ""),
            pending=False,
        )
        for s in shield.topic_rail_sets(engine.topic_rails if engine else None)
    ]
    return TopicRailList(items=items, total=len(items))


def build_router(engine: shield.Shield | None) -> APIRouter:
    """``engine`` is the chat path's Shield, whose topic rails the Topic rails page shows."""
    router = APIRouter()

    async def _who(request: Request) -> Principal | JSONResponse:
        return await require_permission(request, Permission.VIEW_DASHBOARDS)

    @router.get("/admin/v1/guardrails/pii", operation_id="listPii", response_model=PiiRowList)
    async def list_pii(request: Request) -> PiiRowList | JSONResponse:
        who = await _who(request)
        return who if isinstance(who, JSONResponse) else pii_view()

    @router.post(
        "/admin/v1/guardrails/pii/actions/mask",
        operation_id="maskSample",
        response_model=PiiMaskResult,
    )
    async def mask_sample(request: Request) -> PiiMaskResult | JSONResponse:
        who = await _who(request)  # before the body is read: no session, no parsing
        if isinstance(who, JSONResponse):
            return who
        raw = await request.body()
        try:
            if len(raw) > _MAX_BODY_BYTES:
                raise ValueError("body_too_large")
            body = PiiMaskRequest.model_validate_json(raw)
        except ValueError:  # pydantic's ValidationError too; never echoed: it holds the text
            return problem_response(
                status_code=422,
                title="The request is not valid",
                code="validation_failed",
                detail=f"Send JSON with only `text`, at most {MAX_SAMPLE_CHARS:,} characters.",
            )
        return mask_view(body.text)

    @router.get(
        "/admin/v1/guardrails/topics", operation_id="listTopicRails", response_model=TopicRailList
    )
    async def list_topic_rails(request: Request) -> TopicRailList | JSONResponse:
        who = await _who(request)
        return who if isinstance(who, JSONResponse) else topics_view(engine)

    return router
