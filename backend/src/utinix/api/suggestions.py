"""Starter questions chosen by the caller's verified groups (#542).

Contract: ``contracts/openapi/chat.yaml`` (getSuggestions). The route reads the caller from the
session (I-2), filters the curated list by group overlap, and caps at ``_MAX_STARTERS``. The
response also carries the caller's scope line, so the home page and a ``not_found`` refusal
both read the same words.

Nothing here reads the request body, a query, or the model (I-2). No question text is logged
(I-1).

The curated list is empty until @karthick-sujanix lands the Proof cases that back each
starter (#133): the acceptance for #542 is "every starter must be a Proof case that answers,
with a verified citation, for a user in those groups", so the route must stay empty rather
than return guesses. Follow-up PR, after #133 lands, swaps the in-memory fallback for the
loaded list.

Owner: Weave (Madhan).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from utinix.api.auth import authenticate
from utinix.api.scope import scope_line

router = APIRouter()

# At most this many starters on a home page; #542 asks for 3-5, five is the upper bound.
_MAX_STARTERS = 5


@dataclass(frozen=True, slots=True)
class Starter:
    """One starter question, tagged with the audience groups of the documents that answer it.

    A caller sees it when ``groups & caller.groups`` is non-empty: the question is for them.
    """

    id: str
    text: str
    groups: frozenset[str] = field(default_factory=frozenset[str])


# The curated list lives here as a module constant until #133 adds the Proof cases that back
# each entry. A starter here without a Proof case would promise an answer the retriever cannot
# ground, so the list stays empty rather than shipping a guess (#542 acceptance).
_STARTERS: tuple[Starter, ...] = ()


def _visible_to(caller_groups: frozenset[str], starters: tuple[Starter, ...]) -> list[Starter]:
    return [s for s in starters if s.groups & caller_groups]


@router.get("/api/v1/suggestions", operation_id="getSuggestions")
async def get_suggestions(request: Request) -> Response:
    """Return up to five starters for the caller's verified groups, with their scope line.

    Nothing else is read: the route takes identity from the session only (I-2). The response
    is marked ``no-store`` so a shared cache cannot replay one user's starters to another.
    """
    who = await authenticate(request)
    if isinstance(who, JSONResponse):
        return who
    visible = _visible_to(who.groups, _STARTERS)[:_MAX_STARTERS]
    body = {
        "starters": [{"id": s.id, "text": s.text} for s in visible],
        "scope_line": scope_line(who.groups),
    }
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


__all__ = ["Starter", "router"]
