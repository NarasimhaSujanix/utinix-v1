"""Ports and types Shield offers: ``Masker`` at ingress (CH-33, I-6), checks that return a
``Verdict``, and a ``DecisionSink`` for the decision log (AD-SF-11, no user text: I-1).

Every port has a fake in ``fakes.py`` with production semantics.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol, runtime_checkable

from utinix.contracts.text import MaskedText


class IdentifierKind(StrEnum):
    """Identifiers Tier-0 masks at ingress (plan 03, section 4.4 step 2)."""

    AADHAAR = "aadhaar"
    PHONE = "phone"
    CONSUMER_NUMBER = "consumer_number"
    PAN = "pan"
    BANK_ACCOUNT = "bank_account"
    LONG_NUMBER = "long_number"  # 19+ digits, masked so no identifier can hide inside
    EMAIL = "email"
    NAME = "name"  # after a cue ("my name is", "Shri"); other names need EntityDetector
    ADDRESS = "address"
    IFSC = "ifsc"
    METER_SERIAL = "meter_serial"
    VOTER_ID = "voter_id"


@dataclass(frozen=True, slots=True)
class MaskReport:
    """Masked text plus how many identifiers of each kind were masked.

    Counts carry no content, so they may go to the decision log and traces (I-1). No original
    value or reverse map is kept, so nothing can be unmasked (I-6).
    """

    text: MaskedText
    counts: Mapping[IdentifierKind, int]
    complete: bool = True  # False when the entity detector was down and only rules ran
    blocked: tuple[IdentifierKind, ...] = ()  # kinds whose action here is BLOCK (answers)

    @property
    def total(self) -> int:
        return sum(self.counts.values())


@dataclass(frozen=True, slots=True)
class DocumentBlock:
    """One block of a document: its text and its breadcrumb (headings above it). Lens keeps a
    block's page and boxes itself and pairs them with the masked block by position."""

    text: str = field(repr=False)
    path: tuple[str, ...] = field(default=(), repr=False)


@dataclass(frozen=True, slots=True)
class DocumentMaskReport:
    """A document's blocks, masked together: same blocks, same order, same breadcrumb depth.

    Counts carry no content (I-1). No original value or reverse map is kept (I-6).
    """

    blocks: tuple[DocumentBlock, ...]
    counts: Mapping[IdentifierKind, int]

    @property
    def total(self) -> int:
        return sum(self.counts.values())


@runtime_checkable
class Masker(Protocol):
    """Masks every Tier-0 identifier before the text is stored, embedded, logged or sent on."""

    def mask(self, text: str) -> MaskedText: ...


class Stage(StrEnum):
    """Where a check runs on the request path (plan 03, section 4.4)."""

    INPUT = "input"
    OUTPUT = "output"
    TOOL_OUTPUT = "tool_output"
    TOOL_CALL = "tool_call"


class Outcome(StrEnum):
    """What a rail asks for, mildest first. A verdict takes the strongest enforced outcome."""

    PASS = "pass"  # noqa: S105 - an outcome name, not a password
    REDACT = "redact"
    FLAG = "flag"
    RETRY = "retry"
    APPROVAL = "require_approval"  # pause until the user (or an approver) approves
    HANDOVER = "handover"
    BLOCK = "block"

    @property
    def rank(self) -> int:
        return list(Outcome).index(self)


class RailMode(StrEnum):
    """OFF skips a rail; SHADOW records it without effect; ENFORCE applies it. Rails start in
    SHADOW and enforce only after a week at <= 1% benign false flags (plan 03, section 10.4)."""

    OFF = "off"
    SHADOW = "shadow"
    ENFORCE = "enforce"


@dataclass(frozen=True, slots=True)
class CheckContext:
    """What a check is for. Identity stays with Keystone (I-2); only ids travel here."""

    request_id: str
    assistant_id: str
    language: str | None = None
    conversation_id: str | None = None


@dataclass(frozen=True, slots=True)
class RailResult:
    """One rail's finding. ``reason`` is a constant code, never user text (I-1)."""

    rail: str
    rule_version: str
    outcome: Outcome
    reason: str
    score: float | None = None
    mode: RailMode = RailMode.SHADOW
    latency_ms: float = 0.0
    text: str | None = field(default=None, repr=False)  # rewritten text for REDACT
    refusal: str | None = field(default=None, repr=False)  # message to show for BLOCK


# Rails and reasons that mark a message as abusive for ``Verdict.flagged`` (#534). Harm codes are
# ``india_policy.Harm`` values (a test keeps them in step); "illegal_acts" and "self_harm" are
# left out, so a power-theft question or a cry for help keeps its title and history.
ABUSIVE_HARMS = frozenset({"threats_violence", "sexual_obscene", "hate_enmity"})


def _abusive(result: RailResult) -> bool:
    if result.outcome not in (Outcome.FLAG, Outcome.BLOCK):
        return False
    if result.rail in ("abuse", "abuse_words"):
        return result.reason != "domain_override"  # a sensitive utility topic, not abuse
    if result.rail == "harm":
        return bool(ABUSIVE_HARMS & set(result.reason.removeprefix("harm:").split(",")))
    return False


@dataclass(frozen=True, slots=True)
class Verdict:
    """The result of one check. ``outcome`` counts enforced rails only."""

    stage: Stage
    outcome: Outcome
    results: tuple[RailResult, ...]
    text: str | None = field(default=None, repr=False)
    refusal: str | None = field(default=None, repr=False)
    language: str | None = None

    @property
    def blocked(self) -> bool:
        return self.outcome is Outcome.BLOCK

    @property
    def flagged(self) -> bool:
        """True when an abuse rail (the score model or the word list) or the harm rail found
        threats, sexual content or hate, in shadow or enforced (#534). Callers keep such a
        message out of the chat title and the model's history; it is still answered unless
        ``blocked``. Topic flags (power theft, accidents), self-harm and injection don't count."""
        return any(_abusive(r) for r in self.results)


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    """One row of the decision log (AD-SF-11): ids, codes and numbers only (I-1)."""

    at: datetime
    request_id: str
    assistant_id: str
    stage: Stage
    rail: str
    rule_version: str
    mode: RailMode
    outcome: Outcome
    reason: str
    score: float | None
    latency_ms: float


@dataclass(frozen=True, slots=True)
class InputRequest:
    """An input check runs on the masked user message only (I-6)."""

    context: CheckContext
    text: MaskedText


@dataclass(frozen=True, slots=True)
class LanguageGuess:
    """BCP 47 code ("bn", "hi-Latn"), confidence 0-1 and which identifier said so."""

    code: str
    confidence: float
    source: str


class LanguageIdentifier(Protocol):
    """Names the language and script of a message (IndicLID, served outside Shield)."""

    async def identify(self, text: str) -> LanguageGuess: ...


class TextScorer(Protocol):
    """Scores text 0-1 for one risk (Prompt Guard 2, Indic abusive MuRIL), served by Cortex.

    Raises ``RailUnavailable`` when the model cannot answer.
    """

    async def score(self, text: str) -> float: ...


@dataclass(frozen=True, slots=True)
class TopicJudgement:
    """A topic judge's answer: ``topic_id`` is one of the ids it was given, or None."""

    verdict: Literal["allowed", "blocked", "off_topic", "unclear"]
    topic_id: str | None = None


class TopicJudge(Protocol):
    """Classifies a question against an assistant's topic list (a small LLM served by Cortex)."""

    async def judge(
        self, instructions: str, question: str, topic_ids: Sequence[str]
    ) -> TopicJudgement: ...


@dataclass(frozen=True, slots=True)
class Source:
    """A retrieved passage the answer may rely on. ``current`` is False for a superseded version."""

    doc_id: str
    text: str = field(repr=False)
    current: bool = True


@dataclass(frozen=True, slots=True)
class OutputRequest:
    """An output check: the model's answer to a masked question, before it is shown."""

    context: CheckContext
    question: MaskedText
    answer: str = field(repr=False)
    output_format: Literal["text", "json", "sms"] = "text"
    required_keys: tuple[str, ...] = ()
    attempt: int = 1
    max_attempts: int = 2
    sources: tuple[Source, ...] | None = None  # None: no retrieval was used for this answer
    may_see_personal: bool = False  # the user's role allows "show to permitted" data (Keystone)

    @property
    def final_attempt(self) -> bool:
        return self.attempt >= self.max_attempts


class ClaimVerifier(Protocol):
    """How well ``evidence`` supports ``claim``, 0 to 1 (multilingual NLI, mDeBERTa-v3 XNLI)."""

    async def support(self, claim: str, evidence: Sequence[str]) -> float: ...


@dataclass(frozen=True, slots=True)
class Passage:
    """A retrieved passage or tool result, before the model sees it."""

    doc_id: str
    collection: str
    text: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class ToolOutputRequest:
    context: CheckContext
    passages: tuple[Passage, ...]


@dataclass(frozen=True, slots=True)
class PassageScan:
    """One verdict per passage, in order, and the passages to give the model: blocked ones are
    dropped and the rest carry their cleaned text."""

    verdicts: tuple[Verdict, ...]
    kept: tuple[Passage, ...] = field(repr=False)


class ConversationState(Protocol):
    """Failed turns per conversation, kept by the conversation store, not by Shield."""

    async def failures(self, conversation_id: str) -> int: ...

    async def record(self, conversation_id: str, *, failed: bool) -> None:
        """Count a failed turn, or reset the count after a good one."""
        ...


class ScanTarget(Protocol):
    """One store for the seeded-identifier scan. Adapters live with the store's owner."""

    @property
    def name(self) -> str: ...

    def chunks(self) -> AsyncIterator[str]: ...


@dataclass(frozen=True, slots=True)
class EntitySpan:
    """A name, address or email the detector found: character offsets into the text it got."""

    kind: IdentifierKind
    start: int
    end: int
    score: float


class EntityDetector(Protocol):
    """Finds names and addresses that have no cue (Presidio analyzer with an NER model, served by
    Cortex). It only ever receives text already masked by the Tier-0 rules."""

    async def detect(self, text: str) -> Sequence[EntitySpan]: ...


@dataclass(frozen=True, slots=True)
class ToolCall:
    """A tool call the model wants to make. ``granted_tools`` comes from the verified session
    (Keystone, I-2); ``approval_id`` names an approved ActionRequest (I-8), checked by its owner."""

    context: CheckContext
    tool: str
    writes: bool
    granted_tools: frozenset[str]
    items: int = 1  # records the call touches; more than 1 is a bulk action
    approval_id: str | None = None
    approved_items: int = 0


class SafetyLevel(StrEnum):
    SAFE = "safe"
    CONTROVERSIAL = "controversial"
    UNSAFE = "unsafe"


@dataclass(frozen=True, slots=True)
class SafetyResult:
    """A safety model's judgement: level and the model's own category names."""

    level: SafetyLevel
    categories: tuple[str, ...] = ()


class SafetyClassifier(Protocol):
    """Judges a user prompt or a model response for harm, in any language (Qwen3Guard-Gen-0.6B,
    served by Cortex). ``question`` is the user's masked question when judging a response."""

    async def classify(
        self, text: str, *, role: Literal["prompt", "response"], question: str | None = None
    ) -> SafetyResult: ...


class RailUnavailable(Exception):
    """Raised by a scorer adapter when its model cannot answer. The rail's fail mode decides."""


class DecisionSink(Protocol):
    """Stores decision records (AD-SF-11). Vault implements it."""

    async def record(self, records: Sequence[DecisionRecord]) -> None: ...


class Clock(Protocol):
    def now(self) -> datetime: ...


# Chat-attached upload scanning (ADR 0023). An upload reaches Shield after the port layer
# has size-capped it and the Lens MIME sniffer has confirmed the declared type; Shield
# refuses the file when a known signature or policy rule fires.

UploadBlockReason = Literal[
    "malware_eicar",  # the universal AV test string; a real scanner would catch it too
    "malware_signature",  # a signature from the plug-in MalwareScanner
    "macro_enabled",  # DOCX with a VBA project (by part name, content type or relationship)
    "pdf_javascript",  # PDF with a /JavaScript action
    "pdf_embedded_file",  # PDF with an /EmbeddedFile; carrier for a payload the scan misses
    "pdf_encrypted",  # encrypted PDF: cannot scan; cannot ingest
    "pdf_unscannable",  # an object stream we cannot decode, or that expands past the cap
    "docx_bad_zip",  # a DOCX that does not open as a ZIP
    "upload_too_large",  # defence in depth; the port layer also caps this
    "unsupported_mime",  # scan_upload was called with a MIME outside the whitelist
]


@dataclass(frozen=True, slots=True)
class UploadVerdict:
    """What ``scan_upload`` decided. ``PASS`` means hand off to Lens; ``BLOCK`` means refuse.

    ``reason`` is a stable code (never user content, I-1); the API maps it to a 415/422/451.
    """

    outcome: Outcome
    reason: UploadBlockReason | None = None
    rail: str | None = None

    def blocked(self) -> bool:
        return self.outcome is Outcome.BLOCK


class MalwareScanner(Protocol):
    """Optional plug-in for a real signature engine (clamd, YARA, cloud API). The default
    scanner in Shield only catches the EICAR test string and the format-aware policy rules;
    production wires this to the engine the deployment runs."""

    async def scan(self, payload: bytes, mime: str) -> UploadVerdict: ...
