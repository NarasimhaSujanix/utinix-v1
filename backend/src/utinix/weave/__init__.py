"""Answer engine.

Lane routing, as-of detection, retrieve, rerank, quote-then-answer, verify, typed refusal.

Owner: Weave (Madhan). See README.md "Layers and owners".
"""

from __future__ import annotations

from utinix.weave.api import (
    Answered,
    ChatAnswerRequest,
    Citation,
    Decision,
    EvidenceChunk,
    GenToken,
    GroundedAnswer,
    Lane,
    LaneDecision,
    ModelOutput,
    Outcome,
    PriorTurn,
    Quote,
    RefusalType,
    Refused,
    RunResult,
    UsageTracker,
    Verdict,
    VerificationResult,
    WeavePorts,
    decide_answer,
    run_chat_answer,
    verify_citations,
)
from utinix.weave.internal.events import (
    BlockEvent,
    CitationEvent,
    ErrorEvent,
    EventEmitter,
    Heartbeat,
    MessageCompleted,
    MessageStarted,
    MessageStopped,
    ResearchStep,
    TextDelta,
    ThinkingDelta,
    ToolFinished,
    ToolStarted,
    WeaveEvent,
)

# CitationBuffer was removed with the FSM rewrite (see ADR 0018): the FSM
# now emits citations directly from the verified Answered.quotes, so a
# separate hint buffer is no longer needed.
from utinix.weave.ports import (
    AuditSink,
    Clock,
    GeneralResponder,
    Generator,
    LaneClassifier,
    PortFailure,
    QueryRewriter,
    QuoteVerifier,
    Retriever,
)

__all__ = [
    "Answered",
    "AuditSink",
    "BlockEvent",
    "ChatAnswerRequest",
    "Citation",
    "CitationEvent",
    "Clock",
    "Decision",
    "ErrorEvent",
    "EventEmitter",
    "EvidenceChunk",
    "GenToken",
    "GeneralResponder",
    "Generator",
    "GroundedAnswer",
    "Heartbeat",
    "Lane",
    "LaneClassifier",
    "LaneDecision",
    "MessageCompleted",
    "MessageStarted",
    "MessageStopped",
    "ModelOutput",
    "Outcome",
    "PortFailure",
    "PriorTurn",
    "QueryRewriter",
    "Quote",
    "QuoteVerifier",
    "RefusalType",
    "Refused",
    "ResearchStep",
    "Retriever",
    "RunResult",
    "TextDelta",
    "ThinkingDelta",
    "ToolFinished",
    "ToolStarted",
    "UsageTracker",
    "Verdict",
    "VerificationResult",
    "WeaveEvent",
    "WeavePorts",
    "decide_answer",
    "run_chat_answer",
    "verify_citations",
]
