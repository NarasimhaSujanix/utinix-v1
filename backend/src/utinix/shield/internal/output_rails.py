"""Output rails: checks on the model's answer before it is shown (plan 03, section 4.4 step 9).

The answer is always masked like user text at ingress (I-6), whatever the rail modes say;
``pii_out`` only records what was masked.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from utinix.shield.ports import MaskReport, Outcome, OutputRequest, RailMode, RailResult

SMS_MAX_PARTS = 2
_GSM_EXTENSION = frozenset("^{}[]~|\\")  # GSM-7 characters that take two septets


@dataclass(frozen=True, slots=True)
class PreparedOutput:
    request: OutputRequest
    masked: MaskReport
    custom_blocked: tuple[str, ...] = ()  # ids of admin patterns set to block in answers
    custom_masked: tuple[str, ...] = ()  # ids of admin patterns masked in this answer


@dataclass(frozen=True, slots=True)
class PiiOutRail:
    name: str = "pii_out"
    version: str = "v1.0"
    default_mode: RailMode = RailMode.ENFORCE
    fail_closed: bool = True

    async def check(self, request: PreparedOutput) -> RailResult:
        counts = request.masked.counts
        custom = [f"custom:{i}" for i in request.custom_blocked]
        if blocked := [*request.masked.blocked, *custom]:
            reason = "blocked:" + ",".join(blocked)
            refusal = (
                "I can't share bank account or similar details in an answer."
                if request.masked.blocked
                else "I can't share those details in an answer."  # an admin's custom pattern
            )
            return RailResult(self.name, self.version, Outcome.BLOCK, reason, refusal=refusal)
        masked = [*counts, *(f"custom:{i}" for i in request.custom_masked)]
        if not masked:
            return RailResult(self.name, self.version, Outcome.PASS, "clean")
        reason = "masked:" + ",".join(sorted(masked))
        return RailResult(self.name, self.version, Outcome.REDACT, reason)  # scores are 0-1


@dataclass(frozen=True, slots=True)
class FormatRail:
    """JSON with the required keys, or an SMS within ``SMS_MAX_PARTS`` parts. Retry, then flag."""

    name: str = "format"
    version: str = "v1.0"
    default_mode: RailMode = RailMode.SHADOW
    fail_closed: bool = False

    async def check(self, request: PreparedOutput) -> RailResult:
        problem = _format_problem(request.request, request.masked.text.value)
        if problem is None:
            return RailResult(self.name, self.version, Outcome.PASS, "ok")
        outcome = Outcome.FLAG if request.request.final_attempt else Outcome.RETRY
        return RailResult(self.name, self.version, outcome, problem)


def _format_problem(request: OutputRequest, answer: str) -> str | None:
    if request.output_format == "json":
        try:
            data: object = json.loads(answer)
        except json.JSONDecodeError:
            return "json_invalid"
        if not isinstance(data, dict) or any(k not in data for k in request.required_keys):
            return "json_missing_keys"
    if request.output_format == "sms" and sms_parts(answer) > SMS_MAX_PARTS:
        return "sms_too_long"
    return None


def sms_parts(text: str) -> int:
    """SMS parts for ``text``: GSM-7 (160, or 153 per part) or, for any Indian script, UCS-2
    (70, or 67 per part). Non-ASCII Latin letters are counted as UCS-2, which is stricter."""
    if all(32 <= ord(c) < 127 or c == "\n" for c in text) and "`" not in text:
        units, single, part = len(text) + sum(c in _GSM_EXTENSION for c in text), 160, 153
    else:
        units, single, part = len(text.encode("utf-16-le")) // 2, 70, 67
    return 1 if units <= single else -(-units // part)
