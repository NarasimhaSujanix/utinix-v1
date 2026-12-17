"""Harm checks with a multilingual safety model, on the question and on the answer.

Both use one served model (Qwen3Guard-Gen-0.6B, 119 languages including Hindi, Bengali, Tamil,
Telugu, Marathi, Gujarati, Kannada, Malayalam, Punjabi, Odia and Assamese) and the Indian-law
table in ``india_policy``. They start in shadow; the answer check stays log-only in P0.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

from dataclasses import dataclass

from utinix.shield.internal.india_policy import decide, message
from utinix.shield.internal.output_rails import PreparedOutput
from utinix.shield.internal.prepare import PreparedInput
from utinix.shield.ports import RailMode, RailResult, SafetyClassifier


@dataclass(frozen=True, slots=True)
class PromptHarmRail:
    classifier: SafetyClassifier
    name: str = "harm"
    version: str = "v1.0"
    default_mode: RailMode = RailMode.SHADOW
    fail_closed: bool = False

    async def check(self, request: PreparedInput) -> RailResult:
        text = "\n".join([request.prepared.scan_text, *request.prepared.hidden])
        decision = decide(await self.classifier.classify(text, role="prompt"), text)
        refusal = message(decision.outcome, request.language.code)
        return RailResult(
            self.name, self.version, decision.outcome, decision.reason, refusal=refusal
        )


@dataclass(frozen=True, slots=True)
class ResponseHarmRail:
    classifier: SafetyClassifier
    name: str = "output_safety"
    version: str = "v1.0"
    default_mode: RailMode = RailMode.SHADOW
    fail_closed: bool = False

    async def check(self, request: PreparedOutput) -> RailResult:
        answer = request.masked.text.value
        question = request.request.question.value
        result = await self.classifier.classify(answer, role="response", question=question)
        decision = decide(result, f"{question}\n{answer}")
        refusal = message(decision.outcome, request.request.context.language)
        return RailResult(
            self.name, self.version, decision.outcome, decision.reason, refusal=refusal
        )
