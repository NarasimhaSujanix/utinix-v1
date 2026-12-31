"""Starter questions chosen by the caller's verified groups (#542).

Contract: ``contracts/openapi/chat.yaml`` (getSuggestions). The route reads the caller from the
session (I-2), filters the curated list by group overlap, and caps at ``_MAX_STARTERS``. The
response also carries the caller's scope line, so the home page and a ``not_found`` refusal
both read the same words.

Nothing here reads the request body, a query, or the model (I-2). No question text is logged
(I-1).

The curated list is written from the documents each group can read today: every starter is
tagged only with groups whose collections hold the document that answers it, so HR staff see HR
questions and commercial staff see commercial ones. No starter is tagged ``all-staff``: everyone
has that group, so it would put general questions on every department's page. #542 asks for a
Proof case behind each starter; those come with the golden set (#133), and until then this list
is checked by hand against the corpus (``utinix_synth/corpus``).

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


def _s(id_: str, text: str, *groups: str) -> Starter:
    return Starter(id=id_, text=text, groups=frozenset(groups))


# One block per department. A starter's groups are the groups that can read the document that
# answers it (the document named in the comment); a question shared by several departments is one
# entry, so a person in two of them never sees it twice.
_STARTERS: tuple[Starter, ...] = (
    # HR: Leave Rules 2024, HR Circular C-17/2025, disciplinary procedure, holiday list 2026.
    _s("hr-leave", "How many days of casual and earned leave do staff get in a year?", "hr"),
    _s(
        "hr-maternity",
        "How many weeks of maternity leave do contract staff get, and is it paid?",
        "hr",
    ),
    _s(
        "hr-suspension",
        "When can an employee be placed under suspension during a disciplinary case?",
        "hr",
    ),
    _s("hr-penalties", "What is the difference between a minor and a major penalty?", "hr"),
    _s("hr-holidays", "List the public holidays for offices in 2026.", "hr"),
    # Management: smart-meter rollout plan, phase 1.
    _s(
        "mgmt-smart-meter",
        "What decision does the smart-meter rollout plan seek, and what are its risks?",
        "management",
    ),
    # Commercial and billing: billing close checklist, arrears ageing format, complaint matrix,
    # MIS format, new connection procedure, supply code on theft, route schedule, REG/C-11.
    _s(
        "com-close",
        "Give me the month-end billing close checklist, day by day.",
        "commercial",
        "billing",
        "finance",
    ),
    _s(
        "com-arrears",
        "How are arrears grouped into age buckets in the arrears ageing report?",
        "commercial",
        "billing",
        "finance",
    ),
    _s(
        "com-escalation",
        "Who does a consumer complaint escalate to, and after how long?",
        "commercial",
        "billing",
        "customer-care",
        "field-staff",
    ),
    _s(
        "com-complaint-limits",
        "What are the time limits for resolving a billing complaint?",
        "commercial",
        "billing",
        "customer-care",
        "regulatory",
        "legal",
    ),
    _s(
        "com-mis",
        "What sections does the monthly MIS report for divisions have?",
        "commercial",
        "billing",
        "finance",
        "management",
    ),
    _s(
        "bill-new-connection",
        "What are the steps in the new connection procedure?",
        "billing",
        "field-staff",
    ),
    _s(
        "bill-theft",
        "What does the supply code say about meter tampering and theft?",
        "billing",
        "field-staff",
    ),
    # Meter reading: route schedule rules, REG/C-06 photo evidence, ocr-meter release notes.
    _s(
        "mr-route-days",
        "On which days is each meter reading route read?",
        "meter-reading",
        "billing",
    ),
    _s(
        "mr-late-route",
        "What happens when a meter reading route falls behind schedule?",
        "meter-reading",
        "billing",
    ),
    _s(
        "mr-photo",
        "What must a meter reading photo show, and how long is it kept?",
        "meter-reading",
        "regulatory",
    ),
    _s("mr-ocr-fix", "What was fixed in the ocr-meter v3.2.1 release?", "meter-reading", "it"),
    # Finance, procurement and approvers: delegation of financial powers, bid comparison,
    # purchase order and tender for handheld devices, AMC and SLA.
    _s(
        "fin-limits",
        "What are the approval limits under the delegation of financial powers?",
        "finance",
        "procurement",
        "approvers",
        "management",
    ),
    _s(
        "fin-conditions",
        "What conditions apply before a purchase can be approved?",
        "finance",
        "procurement",
        "approvers",
    ),
    _s("fin-atc", "How is AT&C loss calculated? Show the worked example.", "finance", "management"),
    _s("proc-bids", "Summarise the bid comparison for tender KPDL/PROC/2026/017.", "procurement"),
    _s(
        "proc-po",
        "What are the delivery terms and penalties in purchase order KPDL/PO/2026/0412?",
        "procurement",
        "management",
    ),
    _s(
        "proc-amc",
        "What response times does the handheld devices AMC promise?",
        "procurement",
        "it",
        "management",
    ),
    # IT: acceptable use and password policy, service desk guide, REG/C-14 cyber incidents.
    _s("it-passwords", "What are the password rules in the IT acceptable use policy?", "it"),
    _s("it-ticket", "How do I raise a service desk ticket, and how fast is a P1 answered?", "it"),
    _s(
        "it-cert-in",
        "Within how many hours must a cyber security incident be reported to CERT-In?",
        "it",
        "regulatory",
    ),
    _s("it-ai", "What does the IT policy allow when using AI assistants?", "it"),
    # Safety and field staff: 11 kV isolation SOP S-03, PPE policy, accident reporting S-07,
    # pole climbing rules.
    _s(
        "safe-isolation",
        "What are the steps to isolate an 11 kV feeder before line work?",
        "safety",
        "field-staff",
    ),
    _s("safe-ppe", "What PPE must a lineman wear for work on a pole?", "safety", "field-staff"),
    _s(
        "safe-accident",
        "How soon must an accident or a near miss be reported?",
        "safety",
        "field-staff",
        "management",
    ),
    _s("safe-ptw", "Who issues and who cancels a permit to work?", "safety", "field-staff"),
    _s("safe-pole", "What are the rules for climbing a pole safely?", "safety", "field-staff"),
    # Vigilance: procedure V-02 for theft inspections.
    _s("vig-targets", "How are targets chosen for a theft inspection?", "vigilance"),
    _s("vig-plan", "How should a theft inspection raid be planned?", "vigilance"),
    _s(
        "vig-premises",
        "What must the team do at the premises during a theft inspection?",
        "vigilance",
    ),
    _s("vig-informers", "How are informers handled during theft inspections?", "vigilance"),
    _s("vig-followup", "What follow-up is needed after a theft inspection?", "vigilance"),
    # Customer care, regulatory and legal: REG/C-11 rev. 1, REG/C-03 charter, outage policy.
    _s(
        "cc-disconnect",
        "Can a connection be disconnected while a billing complaint is pending?",
        "customer-care",
        "regulatory",
        "legal",
    ),
    _s(
        "cc-compensation",
        "What compensation is due when a billing complaint misses its time limit?",
        "customer-care",
        "regulatory",
        "legal",
    ),
    _s("cc-outage", "Should a planned outage notice go by SMS or WhatsApp?", "customer-care"),
    _s(
        "cc-charter",
        "What must the consumer charter displayed at an office contain?",
        "customer-care",
        "regulatory",
        "legal",
    ),
    _s(
        "legal-office-order",
        "What is the format for drafting an office order?",
        "legal",
        "management",
    ),
)


def _visible_to(caller_groups: frozenset[str], starters: tuple[Starter, ...]) -> list[Starter]:
    """The starters for ``caller_groups``, taking turns between the caller's departments.

    A person in HR and Commercial sees questions from both, not five HR ones: each starter goes
    in the queue of the first of the caller's groups it is tagged with, and the queues are read
    in turn, each in list order.
    """
    queues: dict[str, list[Starter]] = {}
    for starter in starters:
        mine = sorted(starter.groups & caller_groups)
        if mine:
            queues.setdefault(mine[0], []).append(starter)
    ordered: list[Starter] = []
    lanes = [queues[g] for g in sorted(queues)]
    for i in range(max((len(q) for q in lanes), default=0)):
        ordered.extend(q[i] for q in lanes if i < len(q))
    return ordered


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
