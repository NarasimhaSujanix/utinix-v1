"""Shield-backed ``SafetyGate`` for Weave.

The FSM talks to Shield through the ``SafetyGate`` Protocol so it never imports Shield
types or has to construct a ``PreparedInput``/``PreparedOutput``. This adapter owns that
translation. It holds one ``Shield`` instance (built in ``api.wiring``) and calls
``check_input`` / ``check_output`` with the masked text, turning the resulting ``Verdict``
into a ``GateVerdict``.

Policy modes (SHADOW / ENFORCE / OFF) and ``fail_closed`` are already honoured inside
Shield's ``StageRun``; a SHADOW block is recorded to the decision log and surfaces here as
``Outcome.PASS`` from an unenforced run. The FSM therefore only has to act on the effective
outcome returned by this adapter.

I-1: this module never logs user text — the gate returns rail codes and a policy-built
refusal string only. I-6: the masker runs at the API boundary before text reaches Weave,
so the ``query`` and ``answer`` strings handed to ``check_prompt``/``check_response`` are
already masked (``api.chat`` constructs ``ChatAnswerRequest.query`` from ``shield.mask``).

Owner: Weave (Madhanraj). Follows ADR 0020 Phase 1 wiring.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from utinix.contracts.text import MaskedText
from utinix.shield.ports import CheckContext, InputRequest, Outcome, OutputRequest, Verdict
from utinix.weave.api import GateVerdict

if TYPE_CHECKING:
    from utinix.shield.api import Shield


@dataclass(frozen=True, slots=True)
class ShieldSafetyGate:
    """``SafetyGate`` backed by a wired ``Shield`` instance.

    ``shield`` carries its own ``ShieldPorts`` (classifiers, entity detector, decision sink,
    clock) and policy modes; this adapter only shapes the call and translates the result.
    """

    shield: Shield

    async def check_prompt(self, *, query: str, request_id: str, assistant_id: str) -> GateVerdict:
        context = CheckContext(request_id=request_id, assistant_id=assistant_id)
        request = InputRequest(context=context, text=MaskedText(query))
        return _gate_verdict(await self.shield.check_input(request), "input_rails")

    async def check_response(
        self, *, question: str, answer: str, request_id: str, assistant_id: str
    ) -> GateVerdict:
        context = CheckContext(request_id=request_id, assistant_id=assistant_id)
        request = OutputRequest(context=context, question=MaskedText(question), answer=answer)
        verdict = await self.shield.check_output(request)
        gate = _gate_verdict(verdict, "output_rails")
        if gate.outcome == "allow" and verdict.text is not None:
            # Shield's text is the answer to show: masked by pii_out, with any notice (REDACT).
            return GateVerdict(outcome="allow", text=verdict.text)
        return gate

    def mask_quote(self, quote: str) -> str:
        return self.shield.mask_answer(quote).value


def _gate_verdict(verdict: Verdict, reason: str) -> GateVerdict:
    """BLOCK refuses; HANDOVER stops with Shield's message, never an allow (#419). The other
    enforced outcomes (FLAG, REDACT, RETRY, APPROVAL) do not stop a chat answer here."""
    if verdict.outcome is Outcome.BLOCK:
        return GateVerdict(outcome="block", reason=reason, refusal=verdict.refusal)
    if verdict.outcome is Outcome.HANDOVER:
        return GateVerdict(outcome="handover", reason=reason, refusal=verdict.refusal)
    return GateVerdict(outcome="allow")


__all__ = ["ShieldSafetyGate"]
