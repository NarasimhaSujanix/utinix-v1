"""Public surface for the Weave answer engine.

This module exposes the CH-32 grounding primitives: citation verification,
sufficiency checks, typed refusals, and the top-level
``ChatAnswerRequest`` / ``WeavePorts`` the FSM consumes.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

if TYPE_CHECKING:
    from utinix.weave.internal.events import WeaveEvent
    from utinix.weave.ports import (
        AuditSink,
        Clock,
        GeneralResponder,
        Generator,
        LaneClassifier,
        QueryRewriter,
        QuoteVerifier,
        Retriever,
        SafetyGate,
        UserFiles,
    )


class RefusalType(StrEnum):
    """Typed refusal reasons (contracts/sse refusal_type)."""

    NOT_FOUND = "not_found"
    NOT_PERMITTED = "not_permitted"
    OUT_OF_SCOPE = "out_of_scope"


EvidenceSource = Literal["document", "user_file"]


class Lane(StrEnum):
    """Query lanes assigned by Swift before retrieval (plan §4.4 step 4)."""

    POLICY = "policy"
    DRAFT = "draft"
    CHIT_CHAT = "chit_chat"
    OUT_OF_SCOPE = "out_of_scope"


@dataclass(frozen=True, slots=True)
class LaneDecision:
    """Output of pre-retrieval classification: lane plus any as-of cue."""

    lane: Lane
    as_of: str | None = None


@dataclass(frozen=True, slots=True)
class EvidenceChunk:
    """A retrieved chunk the model may cite.

    ``score`` is the post-rerank score from Lens; the sufficiency gate
    (POL-KN-04, default threshold 0.45) refuses before generation when
    the top retrieved score is below the threshold. A chunk with no score
    counts as insufficient (fail-closed).

    The provenance fields (``document_version_id``, ``clause_id``,
    ``title``, ``doc_id``, ``page``) are required; they are what the SSE
    ``citation`` event ships to the viewer (see
    ``contracts/sse/events.schema.json``). Vault's retriever sets all of
    them. Non-empty for the three string fields is enforced at emit time.
    ``page`` and ``score`` are allowed to be ``None`` (circulars have no
    page; dev fixtures may skip rerank).
    """

    chunk_id: str
    text: str
    document_version_id: str
    clause_id: str
    title: str
    doc_id: str
    page: int | None = None
    score: float | None = None
    # Where the passage comes from (I-4, ADR 0035): ``document`` is one of the utility's own
    # documents; ``user_file`` is a file the user attached to this chat. The FSM never lets a
    # user file back a policy answer, and its citation tells the reader it is their own file.
    source: EvidenceSource = "document"


@dataclass(frozen=True, slots=True)
class Citation:
    """A model-proposed citation to a retrieved chunk."""

    ref: int
    chunk_id: str
    quote: str


@dataclass(frozen=True, slots=True)
class GenToken:
    """One slice yielded by ``Generator.stream`` during generation.

    ``text`` carries a span of the raw model output (still in the
    quote-then-answer JSON shape at this stage). ``done`` closes the
    stream; the FSM then calls ``Generator.parse`` on the accumulated
    buffer. Citations never ride a ``GenToken`` — they come from the
    verified ``Answered.quotes`` after parse (I-4; no mid-stream
    footnote the verifier hasn't seen).
    """

    kind: Literal["text", "done"]
    delta: str = ""


# ---- quote-then-answer structured output contract (design §5.4) ----

_StrictModel = ConfigDict(extra="forbid", strict=True, frozen=True)


class Quote(BaseModel):
    """One supporting quote inside an ``Answered`` verdict."""

    model_config = _StrictModel

    chunk_id: Annotated[str, StringConstraints(max_length=128)]
    text: Annotated[str, StringConstraints(min_length=1, max_length=1200)]
    char_offset: int | None = Field(default=None, ge=0)


_BlockText = Annotated[str, StringConstraints(min_length=1, max_length=1200)]
_CellText = Annotated[str, StringConstraints(max_length=300)]


class ParagraphBlock(BaseModel):
    """contracts/blocks/paragraph.schema.json: prose; may carry ``**bold**`` and ``[n]``."""

    model_config = _StrictModel

    type: Literal["paragraph"]
    text: _BlockText


class HeadingBlock(BaseModel):
    """contracts/blocks/heading.schema.json: a section marker inside one answer."""

    model_config = _StrictModel

    type: Literal["heading"]
    text: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    level: Literal[2, 3]


class ListBlock(BaseModel):
    """contracts/blocks/list.schema.json: bullets, or numbered steps when ``ordered``."""

    model_config = _StrictModel

    type: Literal["list"]
    ordered: bool = False
    items: Annotated[list[_BlockText], Field(min_length=1, max_length=20)]


class TableBlock(BaseModel):
    """contracts/blocks/table.schema.json: ``head`` and ``rows`` of short cells."""

    model_config = _StrictModel

    type: Literal["table"]
    head: Annotated[list[_CellText], Field(min_length=1, max_length=8)]
    rows: Annotated[
        list[Annotated[list[_CellText], Field(min_length=1, max_length=8)]],
        Field(min_length=1, max_length=30),
    ]


class CalloutBlock(BaseModel):
    """contracts/blocks/callout.schema.json: one boxed fact or exception."""

    model_config = _StrictModel

    type: Literal["callout"]
    tone: Literal["info", "warn", "success"]
    text: _BlockText


AnswerBlock = Annotated[
    ParagraphBlock | HeadingBlock | ListBlock | TableBlock | CalloutBlock,
    Field(discriminator="type"),
]


def blocks_text(blocks: Sequence[AnswerBlock]) -> str:
    """The blocks as one plain body, in reading order (ADR 0026 section 4).

    The FSM verifies citations, checks the language and runs Shield's output rails on this
    text, so every ``[n]`` in any block is held to I-4 exactly as a string answer is. It is
    also the ``text.delta`` fallback that the chat store keeps.
    """
    parts: list[str] = []
    for block in blocks:
        if isinstance(block, ListBlock):
            parts.append(
                "\n".join(
                    f"{i}. {item}" if block.ordered else f"- {item}"
                    for i, item in enumerate(block.items, start=1)
                )
            )
        elif isinstance(block, TableBlock):
            parts.append("\n".join(" | ".join(row) for row in [block.head, *block.rows]))
        else:
            parts.append(block.text)
    return "\n\n".join(parts)


class Answered(BaseModel):
    """Positive verdict from the generator: answer + supporting quotes.

    ``answer`` is the plain body. With ``blocks`` (ADR 0026, the ``blocks`` answer schema) the
    model writes blocks instead, and ``answer`` is left empty for the FSM to fill with
    ``blocks_text``; one of the two is always present.
    """

    model_config = _StrictModel

    kind: Literal["answered"]
    quotes: Annotated[list[Quote], Field(min_length=1, max_length=8)]
    answer: Annotated[str, StringConstraints(max_length=4000)] = ""
    refs: Annotated[list[int], Field(min_length=1)]
    blocks: Annotated[list[AnswerBlock], Field(min_length=1, max_length=12)] | None = None
    # Chips the user may click to ask next: prompts only, never verified facts (ADR 0026 s2).
    followups: Annotated[
        list[Annotated[str, StringConstraints(min_length=1, max_length=120)]],
        Field(max_length=3),
    ] = Field(default_factory=list)
    # The language the model declares the answer is in (#76). The adapter pins this to the
    # question's language via a JSON-schema ``const``, so a mismatching value is a parse
    # fail that the FSM regenerates. ``"en"`` is the default for the few existing fakes
    # that build an ``Answered`` directly in tests.
    language: Literal["hi", "ta", "te", "kn", "ml", "bn", "gu", "or", "pa", "en"] = "en"

    @model_validator(mode="after")
    def _has_a_body(self) -> Answered:
        if not self.answer and not self.blocks:
            raise ValueError("an answered verdict needs an answer or blocks")
        return self


class Refused(BaseModel):
    """Negative verdict from the generator: typed refusal."""

    model_config = _StrictModel

    kind: Literal["refused"]
    refusal_type: Literal["not_found", "not_permitted", "out_of_scope"]
    reason: Annotated[str, StringConstraints(max_length=240)]


Verdict = Annotated[Answered | Refused, Field(discriminator="kind")]


class ModelOutput(BaseModel):
    """Strict-parsed structured output from the generator."""

    model_config = _StrictModel

    verdict: Verdict


Outcome = Literal["answered", "refused"]


@dataclass(frozen=True, slots=True)
class GateVerdict:
    """What a ``SafetyGate`` returns to the FSM.

    ``outcome`` is the effective verdict after the gate has consulted its rails and their
    policy modes: ``block`` means the FSM must refuse (``not_permitted``); ``handover`` means
    the FSM must stop and send Shield's ``refusal`` message instead of an answer (self-harm:
    the Tele-MANAS helpline, ADR 0020; #419); ``allow`` means proceed. The gate itself
    resolves SHADOW vs ENFORCE from Shield policy, so the FSM sees only the effective
    decision — a shadow BLOCK is recorded in the decision log by the gate and returned here
    as ``allow`` (I-1: the gate never passes user text back to the FSM).

    ``refusal`` is a short localized message the gate may hand back for the SSE ``error`` or
    the completed event's ``refusal_type`` — the FSM uses it only when ``outcome`` is
    ``block`` or ``handover``. ``reason`` is a stable rail-level code (``harm``,
    ``hidden_text``, ``abuse``), never user text, suitable for logs and telemetry.

    ``text`` is set by ``check_response`` on ``allow``: the answer as Shield says to show it
    (personal numbers masked, a required notice appended). The FSM sends it instead of the
    model's text; ``None`` means show the answer as given.
    """

    outcome: Literal["allow", "block", "handover"]
    reason: str = ""
    refusal: str | None = None
    text: str | None = None


@dataclass(frozen=True, slots=True)
class VerificationResult:
    """Result of deterministic citation verification."""

    ok: bool
    reason: str | None = None
    invalid_refs: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class GroundedAnswer:
    """A structured answer candidate produced by generation."""

    answer: str
    citations: tuple[Citation, ...]
    outcome: Outcome = "answered"
    refusal_type: RefusalType | None = None


@dataclass(frozen=True, slots=True)
class Decision:
    """Final Weave decision after verification/sufficiency checks."""

    outcome: Outcome
    refusal_type: RefusalType | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class RunResult:
    """Result of one grounded-answer orchestration run."""

    decision: Decision
    answer: GroundedAnswer | None = None


# ---- top-level request + port bundle (design §5.1, §5.6) ------------


def _empty_groups() -> frozenset[str]:
    return frozenset()


def _empty_collections() -> frozenset[str]:
    return frozenset()


@dataclass(frozen=True, slots=True)
class PriorTurn:
    """One earlier message in the same chat, for the Generator's prompt.

    Text is the question or answer as it was stored in Vault: masked
    (I-6), so PII has already been removed. The Generator adapter
    prepends these turns to the chat prompt as alternating ``user`` /
    ``assistant`` messages, before the sources block and the current
    question. Refused and error-status exchanges do not become ``PriorTurn``
    rows (``utinix.api.chat.prior_turns``).
    """

    role: Literal["user", "assistant"]
    text: str


def _empty_history() -> tuple[PriorTurn, ...]:
    return ()


@dataclass(frozen=True, slots=True)
class ChatAnswerRequest:
    """One answer run's inputs (design §5.1).

    ``message_id`` is the SSE envelope's ``message_id`` and, when the agent
    loop is on, doubles as the agent ``run_id`` (design C7). Identity
    fields come from the verified session (I-2); ``collections`` is the
    workspace scope the retrieval SQL filters on (I-5).

    ``actor_hmac`` is Keystone's URL-safe HMAC over the user id — the only
    identifier the audit sink ever sees (I-1). The FSM passes it opaque;
    the sink turns it into the ``utinix_audit`` row's ``actor_hmac``.

    ``history`` is the prior turns of this chat, oldest first, already
    masked. The Generator uses them for conversational continuity. The
    Retriever never sees them: it searches the current question, which the
    rewriter makes standalone only when it refers back to the chat (it,
    that, "and ...", ADR 0022). A question that names its own subject is
    searched as typed, so unrelated turns cannot reshape it (#308).
    """

    message_id: UUID
    chat_id: UUID
    thread_id: UUID
    query: str
    assistant_id: str | None = None
    lane_override: Lane | None = None
    as_of_override: str | None = None
    sufficiency_threshold: float = 0.45
    deadline_s: float | None = None
    stream_thinking: bool = False
    user_hash: bytes = b""
    actor_hmac: str = ""
    groups: frozenset[str] = field(default_factory=_empty_groups)
    collections: frozenset[str] = field(default_factory=_empty_collections)
    model_alias: str = "reason"
    history: tuple[PriorTurn, ...] = field(default_factory=_empty_history)


@dataclass
class UsageTracker:
    """Per-request model-usage totals (#80).

    Every gateway adapter adds what the model reported (``Finished.usage``); the FSM reports
    the totals on ``message.completed`` and the audit row. Before this, ``input_tokens`` was
    hard-coded to 0 and ``output_tokens`` counted the characters of the final answer.
    """

    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, *, input_tokens: int = 0, output_tokens: int = 0) -> None:
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens

    @property
    def totals(self) -> dict[str, int] | None:
        """The wire shape for ``message.completed``; None until a model has reported."""
        if not (self.input_tokens or self.output_tokens):
            return None
        return {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens}


@dataclass(frozen=True, slots=True)
class WeavePorts:
    """Bundle of the dependencies the FSM needs (design §5.6).

    Instances are built by the composition root (``api.chat``) and passed
    down; the FSM never constructs its own ports. ``audit`` writes one row
    per FSM transition to ``utinix_audit`` (I-11); the fakes use a
    ``FakeAuditSink`` that records calls in-memory.
    """

    classifier: LaneClassifier
    retriever: Retriever
    generator: Generator
    verifier: QuoteVerifier
    clock: Clock
    audit: AuditSink
    # Greetings and general questions (ADR 0021). ``None``: those lanes are refused out_of_scope.
    general: GeneralResponder | None = None
    # Follow-ups made standalone before routing and retrieval (ADR 0022). ``None``: as typed.
    rewriter: QueryRewriter | None = None
    # Shield's harm, hidden-text and abuse rails (ADR 0020). ``None``: no guardrail checks run
    # (dev/test paths only). In production the composition root wires ``ShieldSafetyGate``.
    safety: SafetyGate | None = None
    # What the models consumed for this request (#80); the adapters share the one tracker.
    usage: UsageTracker = field(default_factory=UsageTracker)
    # ADR 0026's server switch: free-text replies (general chat) go out as blocks too.
    rich_answers: bool = False
    # The Lens file flow (ADR 0035): this chat's own attached files. A general or small-talk
    # question in a chat with a ready file is answered from that file, only with verified
    # quotes cited as the user's file. ``None``: never tried (the ``normal`` flow).
    user_files: UserFiles | None = None


def verify_citations(
    citations: tuple[Citation, ...] | list[Citation],
    evidence: tuple[EvidenceChunk, ...] | list[EvidenceChunk],
) -> VerificationResult:
    """Verify that every citation quote is an exact substring of its cited chunk."""
    from utinix.weave.internal.verification import verify_citations as _verify  # noqa: PLC0415

    return _verify(tuple(citations), tuple(evidence))


def run_chat_answer(*, request: ChatAnswerRequest, ports: object) -> AsyncIterator[WeaveEvent]:
    """Run one chat answer and stream its events.

    Thin public wrapper over ``utinix.weave.internal.fsm.run_chat_answer``:
    validates that ``ports`` is a ``WeavePorts`` (prevents a mis-wired
    composition root from reaching the FSM) and delegates. Returning the
    async generator (rather than ``yield from``-ing inside this function)
    keeps the wrapper synchronous-returning — the generator still runs
    lazily on first ``__anext__``.
    """
    if not isinstance(ports, WeavePorts):
        msg = "ports must be a WeavePorts instance"
        raise TypeError(msg)
    from utinix.weave.internal.fsm import run_chat_answer as _run  # noqa: PLC0415

    return _run(request=request, ports=ports)


def decide_answer(
    *,
    answer: GroundedAnswer,
    evidence: tuple[EvidenceChunk, ...] | list[EvidenceChunk],
    lane: str,
    has_permitted_evidence: bool,
) -> Decision:
    """Apply CH-32 grounding rules: verified citation or typed refusal.

    Kept as a public helper for the eval harness and for unit tests of the
    pre-FSM decision rule; the async FSM does this inline inside
    ``run_chat_answer``.
    """
    from utinix.weave.internal.verification import decide_answer as _decide  # noqa: PLC0415

    return _decide(
        answer=answer,
        evidence=tuple(evidence),
        lane=lane,
        has_permitted_evidence=has_permitted_evidence,
    )
