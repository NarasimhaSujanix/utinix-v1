"""Shield's public surface. Other layers call these; everything else in Shield is private.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from utinix.contracts.text import MaskedText
from utinix.shield.internal.dialog_rails import DisclaimerRail, HandoverRail, disclaimer, failed
from utinix.shield.internal.engine import Rail, StageRun
from utinix.shield.internal.grounding import GroundingRail
from utinix.shield.internal.input_rails import (
    INDIC_GUARD_LANGUAGES,
    HiddenTextRail,
    InjectionRail,
    ScoreRail,
)
from utinix.shield.internal.output_rails import (
    AnswerScoreRail,
    FormatRail,
    PiiOutRail,
    PreparedOutput,
)
from utinix.shield.internal.passage_scan import (
    AiDirectedTextRail,
    IndirectInjectionRail,
    PreparedPassage,
    prepare_passage,
    visible,
)
from utinix.shield.internal.prepare import PreparedInput, guess_language, prepare
from utinix.shield.internal.seeded_scan import FileTarget, SeedSet, TargetReport
from utinix.shield.internal.seeded_scan import scan as scan_for_identifiers
from utinix.shield.internal.tier0 import mask_text
from utinix.shield.internal.topic_rails import TopicRail, TopicRailRegistry
from utinix.shield.ports import (
    ClaimVerifier,
    Clock,
    ConversationState,
    DecisionSink,
    InputRequest,
    LanguageIdentifier,
    MaskReport,
    OutputRequest,
    PassageScan,
    RailMode,
    Stage,
    TextScorer,
    ToolOutputRequest,
    TopicJudge,
    Verdict,
)


def mask(text: str) -> MaskedText:
    """Mask Aadhaar, phone, consumer, PAN and bank numbers in user text (CH-33).

    The only producer of ``MaskedText`` (I-6). Call it before the text is stored, embedded,
    logged or sent to a model. There is no unmask.
    """
    return mask_text(text).text


def mask_with_report(text: str) -> MaskReport:
    """Like ``mask``, plus per-kind counts for the decision log. Counts carry no content (I-1)."""
    return mask_text(text)


class Tier0Masker:
    """Production ``Masker``: the Tier-0 rules."""

    def mask(self, text: str) -> MaskedText:
        return mask(text)


@dataclass(frozen=True, slots=True)
class ShieldPorts:
    """What Shield needs from other layers. A rail whose model port is missing is not run."""

    sink: DecisionSink
    clock: Clock
    language: LanguageIdentifier | None = None
    injection: TextScorer | None = None  # Prompt Guard 2 86M
    abuse: TextScorer | None = None  # granite-guardian-hap-38m
    indic_safety: TextScorer | None = None  # IndicGuard; OFF until its ADR is accepted
    topic_judge: TopicJudge | None = None  # AD-SF-07, a later-phase feature: OFF by default
    output_safety: TextScorer | None = None  # Granite Guardian 4.1, log-only first
    claim_verifier: ClaimVerifier | None = None  # MiniCheck; without it only numbers are checked
    indirect_injection: TextScorer | None = None  # PG2-86M on passages
    indirect_second_opinion: TextScorer | None = None  # a second classifier; disagreement flags
    passage_thresholds: Mapping[str, float] = field(default_factory=dict[str, float])
    conversation: ConversationState | None = None  # failed-turn counts, for handover


class Shield:
    """Checks around the model (plan 03, section 4.4). ``modes`` (from policy) overrides each
    rail's default mode by name."""

    def __init__(self, ports: ShieldPorts, modes: Mapping[str, RailMode] | None = None) -> None:
        self._ports = ports
        self._modes = dict(modes or {})
        self.topic_rails = TopicRailRegistry()  # admins publish versions here (AD-SF-07)

    def _run(self, stage: Stage) -> StageRun:
        return StageRun(stage, self._ports.sink, self._ports.clock, self._modes)

    def input_rails(self) -> list[Rail[PreparedInput]]:
        """Rails run on every masked user message."""
        ports = self._ports
        rails: list[Rail[PreparedInput]] = [HiddenTextRail(), HandoverRail(ports.conversation)]
        if ports.injection:
            rails.append(InjectionRail(ports.injection))
        if ports.abuse:
            rails.append(ScoreRail(ports.abuse, "abuse"))
        if ports.indic_safety:
            rails.append(
                ScoreRail(
                    ports.indic_safety,
                    "indic_safety",
                    languages=INDIC_GUARD_LANGUAGES,
                    default_mode=RailMode.OFF,
                )
            )
        if ports.topic_judge:
            rails.append(TopicRail(self.topic_rails, ports.topic_judge))
        return rails

    async def check_input(self, request: InputRequest) -> Verdict:
        """Check a masked user message before it reaches the model."""
        prepared = prepare(request.text.value)
        identifier = self._ports.language
        language = (
            await identifier.identify(prepared.scan_text)
            if identifier
            else guess_language(prepared)
        )
        item = PreparedInput(request, prepared, language)
        verdict = await self._run(Stage.INPUT).run(request.context, self.input_rails(), item)
        return replace(verdict, language=language.code)

    def output_rails(self) -> list[Rail[PreparedOutput]]:
        """Rails run on every answer before it is shown."""
        rails: list[Rail[PreparedOutput]] = [
            PiiOutRail(),
            FormatRail(),
            GroundingRail(self._ports.claim_verifier),
            DisclaimerRail(),
        ]
        if self._ports.output_safety:
            rails.append(AnswerScoreRail(self._ports.output_safety))
        return rails

    async def check_output(self, request: OutputRequest) -> Verdict:
        """Check the model's answer. ``Verdict.text`` is the masked answer to show (I-6)."""
        masked = mask_text(request.answer)
        item = PreparedOutput(request, masked)
        verdict = await self._run(Stage.OUTPUT).run(request.context, self.output_rails(), item)
        text = verdict.text or masked.text.value  # a rail's rewrite starts from the masked text
        if notice := disclaimer(verdict, request.context.language):
            text = f"{text}\n\n{notice}"
        state, conversation = self._ports.conversation, request.context.conversation_id
        if state and conversation:
            await state.record(conversation, failed=failed(verdict))
        return replace(verdict, text=None if verdict.blocked else text)

    def passage_rails(self) -> list[Rail[PreparedPassage]]:
        """Rails run on each retrieved passage or tool result."""
        ports = self._ports
        rails: list[Rail[PreparedPassage]] = [AiDirectedTextRail()]
        if ports.indirect_injection:
            rails.append(
                IndirectInjectionRail(
                    ports.indirect_injection,
                    ports.indirect_second_opinion,
                    ports.passage_thresholds,
                )
            )
        return rails

    async def check_tool_output(self, request: ToolOutputRequest) -> PassageScan:
        """Scan passages before the model reads them; blocked passages are dropped."""
        run, rails = self._run(Stage.TOOL_OUTPUT), self.passage_rails()
        items = [prepare_passage(p) for p in request.passages]
        verdicts = await asyncio.gather(*(run.run(request.context, rails, i) for i in items))
        kept = tuple(
            replace(p, text=v.text if v.text is not None else visible(p.text))
            for p, v in zip(request.passages, verdicts, strict=True)
            if not v.blocked
        )
        return PassageScan(tuple(verdicts), kept)


__all__ = [
    "FileTarget",
    "SeedSet",
    "Shield",
    "ShieldPorts",
    "TargetReport",
    "Tier0Masker",
    "mask",
    "mask_with_report",
    "scan_for_identifiers",
]
