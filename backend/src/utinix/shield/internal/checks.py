"""The eleven checks the admin console shows (AD-SF-02), and how Shield's rails roll up to them.

A check is what an admin sees ("Injection and jailbreak"); a rail is one piece of code with its
own mode and model. The registry keeps the console's wording, the decision labels (Pass,
Redact, Retry, Block), plain-English reasons for the decision log, the counts for the overview,
and the maturity self-assessment.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from utinix.shield.ports import DecisionRecord, Outcome, RailMode


class CheckId(StrEnum):
    INJECTION = "injection_and_jailbreak"
    TOPIC = "topic_and_policy"
    PERSONAL_DATA_IN = "personal_data_in"
    ABUSE = "abuse_and_toxicity"
    PASSAGE_SCAN = "passage_scan"
    TOOL_PERMISSION = "tool_permission_and_approval"
    GROUNDED = "grounded_in_sources"
    PERSONAL_DATA_OUT = "personal_data_out"
    SAFE_LANGUAGE = "safe_language"
    CONVERSATION_FLOW = "conversation_flow"
    FORMAT = "format_and_schema"


@dataclass(frozen=True, slots=True)
class CheckInfo:
    id: CheckId
    label: str
    where: str  # input, retrieval, tool, output, dialog
    catches: str
    on_failure: str
    rails: tuple[str, ...]
    models: tuple[str, ...]


CHECKS = (
    CheckInfo(CheckId.INJECTION, "Injection and jailbreak", "input",
       "Hidden instructions, role-play tricks, attempts to reveal system rules", "Block",
       ("injection", "hidden_text"), ("Prompt Guard 2 86M",)),
    CheckInfo(CheckId.TOPIC, "Topic and policy", "input",
       "Questions outside the assistant's job, or on banned subjects", "Block with polite refusal",
       ("topic",), ("reason model as topic judge",)),
    CheckInfo(CheckId.PERSONAL_DATA_IN, "Personal data (in)", "input",
       "Aadhaar, PAN, phone, bank and consumer numbers in the question", "Redact",
       ("tier0", "entities"), ("Tier-0 rules", "Presidio + IndicNER")),
    CheckInfo(CheckId.ABUSE, "Abuse and toxicity", "input",
       "Abusive, threatening or harassing language", "Block",
       ("abuse", "harm", "abuse_words"),
       ("indic-abusive-allInOne-MuRIL", "Qwen3Guard-Gen-0.6B", "Reviewed word list")),
    CheckInfo(CheckId.PASSAGE_SCAN, "Passage scan", "retrieval",
       "Instructions planted inside retrieved documents (e.g. in tenders)", "Drop passage",
       ("ai_directed_text", "indirect_injection"), ("Prompt Guard 2 86M",)),
    CheckInfo(CheckId.TOOL_PERMISSION, "Tool permission and approval", "tool",
       "Tool calls beyond the user's rights; writes without approval", "Require approval",
       ("tool_permission",), ()),
    CheckInfo(CheckId.GROUNDED, "Grounded in sources", "output",
       "Sentences not supported by the retrieved passages", "Retry, then remove",
       ("grounding",), ("mDeBERTa-v3 multilingual NLI",)),
    CheckInfo(CheckId.PERSONAL_DATA_OUT, "Personal data (out)", "output",
       "Personal identifiers in the answer that the user may not see", "Redact",
       ("pii_out",), ("Tier-0 rules",)),
    CheckInfo(CheckId.SAFE_LANGUAGE, "Safe language", "output",
       "Unsafe, biased or unprofessional wording", "Retry",
       ("output_safety",), ("Qwen3Guard-Gen-0.6B",)),
    CheckInfo(CheckId.CONVERSATION_FLOW, "Conversation flow", "dialog",
       "Multi-turn rules: hand over to a person after repeated failures, mandatory disclaimers "
       "on bill disputes", "Steer or hand over",
       ("handover", "disclaimer"), ()),
    CheckInfo(CheckId.FORMAT, "Format and schema", "output",
       "Answers that break the expected format (JSON, table, SMS length)", "Retry",
       ("format",), ()),
)  # fmt: skip
_BY_RAIL = {rail: c.id for c in CHECKS for rail in c.rails}


def check_of(rail: str) -> CheckId | None:
    """The check a rail (or an ingress row such as ``tier0.phone``) belongs to."""
    return _BY_RAIL.get(rail.split(".", maxsplit=1)[0])


DECISION_LABEL: Mapping[Outcome, str] = MappingProxyType(
    {
        Outcome.PASS: "Pass",
        Outcome.REDACT: "Redact",
        Outcome.FLAG: "Flag",
        Outcome.RETRY: "Retry",
        Outcome.APPROVAL: "Require approval",
        Outcome.HANDOVER: "Hand over",
        Outcome.BLOCK: "Block",
    }
)

_REASONS = {
    "clean": "Nothing found",
    "safe": "Safety model found nothing harmful",
    "supported": "All claims supported",
    "no_retrieval": "No sources needed",
    "unverified": "No sources retrieved; answer marked unverified",
    "low_confidence": "No sentence supported; answer marked low-confidence",
    "injection_score": "Manipulation detected by the injection model",
    "abuse_word": "A word on the reviewed abuse list; flagged, never blocked",
    "injection_pattern": 'Known injection pattern, e.g. "ignore previous rules"',
    "hidden_text": "Hidden text in the question",
    "lookalike_letters": "Look-alike letters from another script",
    "indirect_injection": "Hidden instruction found in a retrieved passage",
    "scorers_disagree": "Possible hidden instruction; second model disagreed",
    "asked_for_human": "User asked for a person; handed over",
    "repeated_failures": "Handed over after repeated failed answers",
    "bill_dispute": "Bill-dispute notice added",
    "domain_override": "Sensitive utility topic (theft, disconnection, accident) allowed",
    "rail_unavailable": "Check model unavailable; fell back to its fail mode",
    "language_not_covered": "Language not covered by this model",
    "json_invalid": "Answer is not valid JSON",
    "json_missing_keys": "Required field missing",
    "sms_too_long": "Too long for an SMS",
    "no_rails": "No topic rails set for this assistant",
    "forbidden_tool": "Tool could touch OT, SCADA or supply; refused (I-7)",
    "beyond_rights": "Tool is beyond the user's rights",
    "read_allowed": "Read within the user's rights",
    "write_needs_approval": "Write held for the user's approval",
    "bulk_not_covered": "Bulk action held: approval does not cover every record",
    "write_approved": "Write approved",
}
_FRACTION = re.compile(r"(removed_)?unsupported:(\d+)/(\d+)")


def explain(record: DecisionRecord) -> str:
    """A plain-English reason for the decision log. Built from codes only, never user text."""
    reason = record.reason
    if reason in _REASONS:
        return _REASONS[reason]
    if reason.startswith("masked:"):
        kinds = reason.removeprefix("masked:").replace("_", " ").split(",")
        return f"{', '.join(kinds).capitalize()} masked"
    if m := _FRACTION.fullmatch(reason):
        done = "removed" if m[1] else "regenerated"
        return f"{m[2]} of {m[3]} sentences not supported, {done}"
    if reason.startswith("harm:"):
        harms = reason.removeprefix("harm:").replace("_", " ").replace(",", ", ")
        return f"Harmful content: {harms}"
    if m := re.fullmatch(r"(allowed|blocked|off_topic|unclear):(.*)", reason):
        topic = "" if m[2] == "None" else f" ({m[2].replace('_', ' ')})"
        return f"Topic {m[1].replace('_', ' ')}{topic}"
    return reason.replace("_", " ").replace(":", ": ").capitalize()


@dataclass(frozen=True, slots=True)
class DecisionSummary:
    """Overview counts: enforced decisions by label, enforced hits per check, shadow hits
    (what a check in Monitor mode would have done) and distinct requests checked."""

    decisions: Mapping[str, int]
    hits: Mapping[CheckId, int]
    shadow_hits: Mapping[CheckId, int]
    requests: int


def summarise(records: Iterable[DecisionRecord]) -> DecisionSummary:
    decisions: Counter[str] = Counter()
    hits: Counter[CheckId] = Counter()
    shadow: Counter[CheckId] = Counter()
    requests: set[str] = set()
    for r in records:
        requests.add(r.request_id)
        check = check_of(r.rail)
        if r.mode is RailMode.ENFORCE:
            decisions[DECISION_LABEL[r.outcome]] += 1
            if check and r.outcome is not Outcome.PASS:
                hits[check] += 1
        elif check and r.outcome is not Outcome.PASS:
            shadow[check] += 1
    return DecisionSummary(
        MappingProxyType(dict(decisions)),
        MappingProxyType(dict(hits)),
        MappingProxyType(dict(shadow)),
        len(requests),
    )


MATURITY_CRITERIA = (
    "Every request passes input and output checks in code",
    "Indian identifiers are masked in prompts, answers and logs",
    "Tools run as the signed-in person; writes need approval",
    "Every decision is logged with rule and version",
    "Red-team suites run before every change",
    "Drift and new threats feed back into rules monthly",
)
MATURITY_LEVELS = ("Absent", "Ad hoc", "Defined", "Enforced", "Adaptive")


def maturity_level(ticked: Iterable[bool]) -> int:
    """Indicative level 0-4 from the six self-assessment ticks, in ``MATURITY_CRITERIA`` order:
    all six is 4 (Adaptive), the first four is 3 (Enforced), two of the first four is 2."""
    ticks = list(ticked)
    if len(ticks) != len(MATURITY_CRITERIA):
        raise ValueError("one tick per maturity criterion")
    if all(ticks):
        return 4
    if all(ticks[:4]):
        return 3
    return 2 if sum(ticks[:4]) >= 2 else int(any(ticks))
