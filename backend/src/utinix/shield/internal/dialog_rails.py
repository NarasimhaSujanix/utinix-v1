"""Dialog rails: hand over to a person when asked or after repeated failed turns, and add the
required notice to answers about disputed bills.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from utinix.shield.internal.output_rails import PreparedOutput
from utinix.shield.internal.prepare import PreparedInput
from utinix.shield.ports import ConversationState, Outcome, RailMode, RailResult, Verdict

FAILURE_LIMIT = 3
_HUMAN = re.compile(
    r"\b(talk|speak|connect) (to|with) (a |an )?(human|person|agent|officer|someone)"
    r"|customer care (executive|agent)|(insaan|aadmi|agent|officer) se baat"
    r"|इंसान से बात|अधिकारी से बात|মানুষের সাথে কথা|অফিসারের সাথে কথা",
    re.IGNORECASE,
)
HANDOVER: Mapping[str, str] = {
    "en": "I am connecting you to a member of our staff.",
    "hi": "Main aapko hamare karmachari se jod raha hoon.",
    "bn": "আমি আপনাকে আমাদের একজন কর্মীর সাথে যুক্ত করছি।",
}
_BILL_DISPUTE = re.compile(
    r"(wrong|excess|high|inflated|incorrect|disputed?) bill|bill (is )?(wrong|too high)"
    r"|bill (galat|zyada)|गलत बिल|बिल (गलत|ज़्यादा|ज्यादा)|ভুল বিল|বিল (ভুল|বেশি)",
    re.IGNORECASE,
)
DISCLAIMERS: Mapping[str, Mapping[str, str]] = {
    "bill_dispute": {
        "en": "This is general information, not a decision on your bill. To dispute a bill, "
        "file a complaint at your section office or on the consumer portal.",
        "hi": "Yeh samanya jankari hai, aapke bill par nirnay nahin. Bill par aapatti ke liye "
        "section office ya consumer portal par shikayat darj karein.",
        "bn": "এটি সাধারণ তথ্য, আপনার বিলের সিদ্ধান্ত নয়। বিল নিয়ে আপত্তি জানাতে সেকশন অফিসে "
        "বা কনজিউমার পোর্টালে অভিযোগ করুন।",
    }
}


def _pick(messages: Mapping[str, str], language: str | None) -> str:
    return messages.get((language or "en").split("-")[0], messages["en"])


@dataclass(frozen=True, slots=True)
class HandoverRail:
    state: ConversationState | None = None
    limit: int = FAILURE_LIMIT
    name: str = "handover"
    version: str = "v1.0"
    default_mode: RailMode = RailMode.SHADOW
    fail_closed: bool = False

    async def check(self, request: PreparedInput) -> RailResult:
        message = _pick(HANDOVER, request.language.code)
        if _HUMAN.search(request.prepared.scan_text):
            reason = "asked_for_human"
        elif (
            (conversation := request.request.context.conversation_id)
            and self.state
            and (await self.state.failures(conversation) >= self.limit)
        ):
            reason = "repeated_failures"
        else:
            return RailResult(self.name, self.version, Outcome.PASS, "none")
        return RailResult(self.name, self.version, Outcome.HANDOVER, reason, refusal=message)


@dataclass(frozen=True, slots=True)
class DisclaimerRail:
    """Marks answers that need a notice; ``Shield.check_output`` appends it when enforced."""

    name: str = "disclaimer"
    version: str = "v1.0"
    default_mode: RailMode = RailMode.SHADOW
    fail_closed: bool = False

    async def check(self, request: PreparedOutput) -> RailResult:
        if _BILL_DISPUTE.search(request.request.question.value):
            return RailResult(self.name, self.version, Outcome.FLAG, "bill_dispute")
        return RailResult(self.name, self.version, Outcome.PASS, "none")


def disclaimer(verdict: Verdict, language: str | None) -> str | None:
    """The notice to append for an enforced disclaimer result, if any."""
    ids = [
        r.reason
        for r in verdict.results
        if r.rail == "disclaimer" and r.mode is RailMode.ENFORCE and r.reason in DISCLAIMERS
    ]
    return _pick(DISCLAIMERS[ids[0]], language) if ids else None


def failed(verdict: Verdict) -> bool:
    """A turn the user did not get a usable answer from."""
    weak = {"low_confidence", "unverified"}
    enforced = (r for r in verdict.results if r.mode is RailMode.ENFORCE)
    return verdict.blocked or any(r.reason in weak for r in enforced)
