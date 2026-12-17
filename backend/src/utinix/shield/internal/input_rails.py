"""Input rails: narrow checks on the masked user message (plan 03, section 4.4 step 3).

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

from dataclasses import dataclass

from utinix.shield.internal.prepare import PreparedInput
from utinix.shield.ports import Outcome, RailMode, RailResult


@dataclass(frozen=True, slots=True)
class HiddenTextRail:
    """Text hidden from the reader: Unicode tag text or bidi controls that reorder what is shown.

    Neither has a use in a staff chat, so both block once enforced; look-alike letters only flag.
    """

    name: str = "hidden_text"
    version: str = "v1.0"
    default_mode: RailMode = RailMode.SHADOW
    fail_closed: bool = False

    async def check(self, request: PreparedInput) -> RailResult:
        signals = request.prepared.signals
        for reason in ("hidden_text", "bidi_controls"):
            if signals.get(reason):
                return RailResult(self.name, self.version, Outcome.BLOCK, reason)
        if signals.get("mixed_script_tokens"):
            return RailResult(self.name, self.version, Outcome.FLAG, "lookalike_letters")
        return RailResult(self.name, self.version, Outcome.PASS, "clean")
