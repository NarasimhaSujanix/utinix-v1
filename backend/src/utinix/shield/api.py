"""Shield's public surface. Other layers call these; everything else in Shield is private.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from types import MappingProxyType

from utinix.contracts.text import MaskedText
from utinix.shield.internal.checks import (
    CHECKS,
    DECISION_LABEL,
    MATURITY_CRITERIA,
    MATURITY_LEVELS,
    CheckId,
    CheckInfo,
    DecisionSummary,
    check_of,
    explain,
    maturity_level,
    summarise,
)
from utinix.shield.internal.custom_patterns import (
    INDIA_PII_PACK,
    CustomPattern,
    CustomPatternRegistry,
    CustomPatternSet,
    DetectorInfo,
    MaskPreview,
    compile_set,
    mask_all,
    validate,
)
from utinix.shield.internal.decision_log import DecisionLogRow, ingress_rows, to_log_row
from utinix.shield.internal.dialog_rails import DisclaimerRail, HandoverRail, disclaimer, failed
from utinix.shield.internal.document_mask import mask_blocks
from utinix.shield.internal.engine import Rail, StageRun
from utinix.shield.internal.entities import apply_spans
from utinix.shield.internal.grounding import GroundingRail
from utinix.shield.internal.harm_rails import PromptHarmRail, ResponseHarmRail
from utinix.shield.internal.input_rails import (
    HiddenTextRail,
    InjectionRail,
    ScoreRail,
)
from utinix.shield.internal.output_rails import (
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
from utinix.shield.internal.pii_policy import (
    DEFAULT_POLICY,
    LOG,
    Audience,
    PiiAction,
    PiiRule,
    PiiView,
    validate_policy,
)
from utinix.shield.internal.prepare import PreparedInput, guess_language, prepare
from utinix.shield.internal.seeded_scan import FileTarget, SeedSet, TargetReport
from utinix.shield.internal.seeded_scan import scan as scan_for_identifiers
from utinix.shield.internal.tier0 import mask_text
from utinix.shield.internal.tool_rails import ToolPermissionRail
from utinix.shield.internal.topic_rails import TopicRail, TopicRailRegistry
from utinix.shield.internal.topic_seeds import TOPIC_RAIL_SEEDS, seed_topic_rails
from utinix.shield.ports import (
    ClaimVerifier,
    Clock,
    ConversationState,
    DecisionSink,
    DocumentBlock,
    DocumentMaskReport,
    EntityDetector,
    IdentifierKind,
    InputRequest,
    LanguageIdentifier,
    MaskReport,
    OutputRequest,
    PassageScan,
    RailMode,
    RailUnavailable,
    SafetyClassifier,
    Stage,
    TextScorer,
    ToolCall,
    ToolOutputRequest,
    TopicJudge,
    Verdict,
)


def mask(text: str, own_name: str | None = None) -> MaskedText:
    """Mask Aadhaar, phone, consumer, PAN and bank numbers in user text (CH-33).

    The only producer of ``MaskedText`` (I-6). Call it before the text is stored, embedded,
    logged or sent to a model. There is no unmask.

    ``own_name`` is the signed-in caller's own name from the verified Keystone session (I-2,
    never from the message). When given, a self-introduction cue ("my name is …", "myself …")
    leaves that one exact name as typed instead of masking it, so the assistant can use it
    (#CH-33). This is not an unmask path: it only skips masking the caller's own verified name
    and reverses no stored or masked value, so I-6 holds; any other name is still masked.
    """
    return mask_text(text, own_name=own_name).text


def mask_for_logs(text: str) -> MaskedText:
    """Mask every kind, IFSC and meter serials included, for a free-text field that must be
    logged (I-1). Logs normally carry no user text at all."""
    return mask_text(text, LOG).text


def mask_with_report(text: str) -> MaskReport:
    """Like ``mask``, plus per-kind counts for the decision log. Counts carry no content (I-1)."""
    return mask_text(text)


# A published document's names, addresses and emails are its content (an officer, an office,
# a helpdesk address, "Dr B R Ambedkar Jayanti"), not a user's personal data. Every identifier
# that the prompt policy locks to MASK is still masked (I-6).
_DOCUMENT_KEEPS = (IdentifierKind.NAME, IdentifierKind.ADDRESS, IdentifierKind.EMAIL)
_DOCUMENT = PiiView(
    "prompt",
    policy=MappingProxyType(
        {
            kind: replace(rule, prompt=PiiAction.ALLOW) if kind in _DOCUMENT_KEEPS else rule
            for kind, rule in DEFAULT_POLICY.items()
        }
    ),
)


def mask_document(text: str) -> MaskReport:
    """Mask identifiers in a document's text before Lens chunks, embeds and stores it (I-6).

    Aadhaar, phone, consumer, PAN, bank, voter-id and long numbers are masked as in ``mask``;
    names, addresses and emails are kept, because in a circular they are content.
    """
    return mask_text(text, _DOCUMENT)


def mask_document_blocks(blocks: Sequence[DocumentBlock]) -> DocumentMaskReport:
    """Mask a whole document's blocks together before Lens chunks, embeds and stores them (I-6).

    The blocks are read as one text, so a number split by a PDF line break or an HTML table cell
    is found; each block then masks the part it holds. Blocks, their order and breadcrumb depth
    are unchanged, and breadcrumbs are masked too. Names, addresses and emails are kept, as in
    ``mask_document``. There is no unmask.
    """
    return mask_blocks(blocks, _DOCUMENT)


class Tier0Masker:
    """Production ``Masker``: the Tier-0 rules, then the live custom patterns, if any."""

    def __init__(self, patterns: CustomPatternRegistry | None = None) -> None:
        self.patterns = patterns

    def mask(self, text: str) -> MaskedText:
        return mask_all(text, self.patterns.live if self.patterns else None).text


def india_pii_pack() -> tuple[DetectorInfo, ...]:
    """The built-in detectors, read-only (AD-SF-04)."""
    return INDIA_PII_PACK


def try_masking(text: str, draft: CustomPatternSet | None = None) -> MaskPreview:
    """Test masking (AD-SF-05): mask ``text`` with the built-in rules and a draft pattern set,
    without publishing it. An invalid draft returns its errors and only the built-in result."""
    errors = validate(draft) if draft else []
    preview = mask_all(text, compile_set(draft) if draft and not errors else None)
    return MaskPreview(preview.text, preview.counts, tuple(errors))


@dataclass(frozen=True, slots=True)
class ShieldPorts:
    """What Shield needs from other layers. A rail whose model port is missing is not run."""

    sink: DecisionSink
    clock: Clock
    language: LanguageIdentifier | None = None  # IndicLID: 22 languages, native and roman
    injection: TextScorer | None = None  # Prompt Guard 2 86M (multilingual mDeBERTa)
    abuse: TextScorer | None = None  # indic-abusive-allInOne-MuRIL: 10 Indic + code-mixed
    safety: SafetyClassifier | None = None  # Qwen3Guard-Gen-0.6B, 119 languages: question + answer
    topic_judge: TopicJudge | None = None  # AD-SF-07, a later-phase feature: OFF by default
    claim_verifier: ClaimVerifier | None = None  # multilingual NLI; without it numbers only
    indirect_injection: TextScorer | None = None  # PG2-86M on passages
    indirect_second_opinion: TextScorer | None = None  # a second classifier; disagreement flags
    passage_thresholds: Mapping[str, float] = field(default_factory=dict[str, float])
    conversation: ConversationState | None = None  # failed-turn counts, for handover
    entities: EntityDetector | None = None  # Presidio + IndicNER (11 languages) + spaCy en
    entity_threshold: float = 0.6
    internal_domains: frozenset[str] = frozenset()  # the utility's own email domains
    pii_policy: Mapping[IdentifierKind, PiiRule] = DEFAULT_POLICY  # edited only via I-9


class Shield:
    """Checks around the model (plan 03, section 4.4). ``modes`` (from policy) overrides each
    rail's default mode by name."""

    def __init__(self, ports: ShieldPorts, modes: Mapping[str, RailMode] | None = None) -> None:
        self._ports = ports
        self._modes = dict(modes or {})
        self.topic_rails = TopicRailRegistry()  # admins publish versions here (AD-SF-07)

    def _run(self, stage: Stage) -> StageRun:
        return StageRun(stage, self._ports.sink, self._ports.clock, self._modes)

    def _view(self, audience: Audience, *, permitted: bool = False) -> PiiView:
        ports = self._ports
        return PiiView(audience, ports.pii_policy, permitted, ports.internal_domains)

    async def mask_message(self, text: str) -> MaskReport:
        """Ingress masking with the Tier-0 rules, then the entity detector when wired in. Use
        this where the caller can await; ``mask()`` is the rules alone. If the detector is
        down, the rules' result is returned with ``complete=False`` (count it; do not block)."""
        report = mask_text(text, self._view("prompt"))
        detector = self._ports.entities
        if detector is None:
            return report
        try:
            spans = await detector.detect(report.text.value)
        except RailUnavailable:
            return replace(report, complete=False)
        return apply_spans(report, spans, self._ports.entity_threshold)

    def checks(self) -> list[tuple[CheckInfo, RailMode]]:
        """The console's checks with their current mode: ENFORCE if any of the check's rails
        enforces, SHADOW ("Monitor") if any records, OFF if none runs (e.g. no model wired)."""
        rails = [
            *self.input_rails(),
            *self.output_rails(),
            *self.passage_rails(),
            *self.tool_rails(),
        ]
        modes = {r.name: self._modes.get(r.name, r.default_mode) for r in rails}
        modes |= {"tier0": RailMode.ENFORCE, "pii_out": modes.get("pii_out", RailMode.ENFORCE)}
        out: list[tuple[CheckInfo, RailMode]] = []
        for check in CHECKS:
            present = {modes[r] for r in check.rails if r in modes}
            mode = max(present, key=list(RailMode).index, default=RailMode.OFF)
            out.append((check, mode))
        return out

    def input_rails(self) -> list[Rail[PreparedInput]]:
        """Rails run on every masked user message."""
        ports = self._ports
        rails: list[Rail[PreparedInput]] = [HiddenTextRail(), HandoverRail(ports.conversation)]
        if ports.injection:
            rails.append(InjectionRail(ports.injection))
        if ports.abuse:
            rails.append(ScoreRail(ports.abuse, "abuse"))
        if ports.safety:
            rails.append(PromptHarmRail(ports.safety))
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
        if self._ports.safety:
            rails.append(ResponseHarmRail(self._ports.safety))  # log-only in P0
        return rails

    async def check_output(self, request: OutputRequest) -> Verdict:
        """Check the model's answer. ``Verdict.text`` is the masked answer to show (I-6)."""
        view = self._view("answer", permitted=request.may_see_personal)
        masked = mask_text(request.answer, view)  # per the Personal data policy for answers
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

    def tool_rails(self) -> list[Rail[ToolCall]]:
        return [ToolPermissionRail()]

    async def check_tool_call(self, call: ToolCall) -> Verdict:
        """Check a tool call before it runs: ``REQUIRE_APPROVAL`` pauses it for approval."""
        return await self._run(Stage.TOOL_CALL).run(call.context, self.tool_rails(), call)


__all__ = [
    "CHECKS",
    "DECISION_LABEL",
    "DEFAULT_POLICY",
    "MATURITY_CRITERIA",
    "MATURITY_LEVELS",
    "TOPIC_RAIL_SEEDS",
    "CheckId",
    "CheckInfo",
    "CustomPattern",
    "CustomPatternRegistry",
    "CustomPatternSet",
    "DecisionLogRow",
    "DecisionSummary",
    "DetectorInfo",
    "FileTarget",
    "MaskPreview",
    "PiiAction",
    "PiiRule",
    "PiiView",
    "SeedSet",
    "Shield",
    "ShieldPorts",
    "TargetReport",
    "Tier0Masker",
    "check_of",
    "explain",
    "india_pii_pack",
    "ingress_rows",
    "mask",
    "mask_document",
    "mask_document_blocks",
    "mask_for_logs",
    "mask_with_report",
    "maturity_level",
    "scan_for_identifiers",
    "seed_topic_rails",
    "summarise",
    "to_log_row",
    "try_masking",
    "validate_policy",
]
