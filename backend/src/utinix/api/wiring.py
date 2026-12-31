"""Adapters that join Weave's ports to Cortex, Conduit and Vault, and the bundle that builds them.

Weave defines what it needs (``weave.ports``); the layers below offer their own ports. This
module, in the composition root, is the only place that knows both sides:

- ``GatewayLaneClassifier``: Weave ``LaneClassifier`` -> Conduit gateway -> Cortex ``swift``.
- ``VaultRetriever``: Weave ``Retriever`` -> Cortex embed -> Vault retrieval (permissions in
  SQL, I-5) -> Cortex rerank -> provenance from a ``SourceLookup``.
- ``GatewayGenerator``: Weave ``Generator`` -> Conduit gateway -> Cortex ``reason``, with the
  output constrained by a JSON schema that only admits this request's source labels.
- ``WeaveQuoteVerifier``: Weave ``QuoteVerifier`` -> ``weave.verify_citations``.

Ports are built per request, because the gateway needs the verified caller (I-2).

This module also builds the Lens **ingestion** pipeline's dependencies (`build_ingestion_deps`),
which today are in-memory fakes; see that function and its deployed-profile guard below.

Owner: Weave (Madhan); the ingestion-deps section is owned by Lens (Narashimha).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import os
import re
import time as clock_time
from collections import Counter
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Final, Literal, Protocol
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from utinix.api.dev_identity import Principal
from utinix.api.gateway_admin import GatewayAdmin
from utinix.conduit.ports import Caller, GatewayPort
from utinix.cortex import (
    ChatAlias,
    CortexError,
    Message,
    ModelOverloaded,
    OutputSchema,
    TextDelta,
)
from utinix.cortex.ports import ChatModelPort, EmbedderPort, RerankerPort
from utinix.lens.api import IngestionDeps, default_registry
from utinix.lens.fakes import (
    FakeAudit,
    FakeChunkStore,
    FakeEmbedder,
    FakeJobStore,
    FakeMask,
    FakeObjectStore,
)
from utinix.pulse import METRICS
from utinix.shield import api as shield
from utinix.shield.ports import RailUnavailable, SafetyLevel, SafetyResult
from utinix.vault.ports import (
    ArtifactRepository,
    AttachmentRepository,
    AuditEvent,
    AuditOutcome,
    AuditReader,
    AuditRepository,
    ChatFileHit,
    ChatFileStore,
    ChatRepository,
    MessageEventBuffer,
    MessageRepository,
    ObjectStore,
    Requester,
    RetrievalPort,
    RetrievalScope,
    RetrievedChunk,
    ShareRepository,
    StaffDirectory,
    TraceStore,
)
from utinix.weave import (
    LANGUAGE_NAMES,
    Answered,
    AuditSink,
    Citation,
    EvidenceChunk,
    GenToken,
    Lane,
    LaneDecision,
    Lang,
    ModelOutput,
    PortFailure,
    PriorTurn,
    RefusalType,
    UsageTracker,
    VerificationResult,
    WeavePorts,
    detect_language,
    verify_citations,
)
from utinix.weave.api import (
    AnswerBlock,
    CalloutBlock,
    HeadingBlock,
    ListBlock,
    ParagraphBlock,
)

_log = logging.getLogger("utinix.api")

RETRIEVE_K = 20  # fused candidates from Vault
EVIDENCE_N = 6  # passages the model sees after rerank
CHAT_FILE_K = 10  # candidates from the chat's own files (the Lens file flow)
# A chat whose ready files hold at most this many chunks together is given to the model whole,
# in document order, for a question about "this file": no search can rank "summarise this".
CHAT_FILE_WHOLE_K = 12
# The title an answer's source carries when it comes from the user's own chat file, so the
# model and the reader can tell it from the utility's documents (#466).
UPLOAD_TITLE: Final = "Your uploaded file: "
FileFlow = Literal["lens", "normal"]
QUOTE_MAX = 600
ANSWER_MAX = 2000
_REWRITE_MAX = 500  # characters in a rewritten follow-up; a question, not an answer


class Clock(Protocol):
    def now(self) -> datetime: ...


class UtcClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


# ---------------------------------------------------------------------------- provenance


@dataclass(frozen=True, slots=True)
class Source:
    """What a citation shows for a document version: its document and title."""

    document_id: UUID
    title: str


class SourceLookup(Protocol):
    """Titles for document versions that Vault's search returned without one. Since migration
    0029 `search_chunks` returns each chunk's document id and title, so this is a fallback."""

    async def describe(self, version_ids: Collection[UUID]) -> Mapping[UUID, Source]: ...


@dataclass
class ManifestSources:
    """Dev-only ``SourceLookup``: the manifest ``scripts/dev_seed.py`` writes.

    Only for chunks that come back without a title (a database before migration 0029, or a
    fake). A chunk with neither a title from Vault nor a manifest entry has no provenance and is
    dropped (fail closed: nothing uncitable reaches the model).
    """

    path: Path

    async def describe(self, version_ids: Collection[UUID]) -> Mapping[UUID, Source]:
        try:
            manifest = _MANIFEST.validate_json(self.path.read_bytes())
        except (OSError, ValidationError) as error:
            _log.warning("api.sources.unreadable", extra={"error.type": type(error).__name__})
            return {}
        return {
            v: Source(manifest[v].document_id, manifest[v].title)
            for v in version_ids
            if v in manifest
        }


class _ManifestEntry(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    document_id: UUID
    title: str = Field(min_length=1, max_length=300)


_MANIFEST = TypeAdapter(dict[UUID, _ManifestEntry])


# ---------------------------------------------------------------------------- the adapters


_LANE_SCHEMA = OutputSchema(
    name="lane",
    schema={
        "type": "object",
        "additionalProperties": False,
        "required": ["lane", "as_of"],
        "properties": {
            "lane": {"enum": [lane.value for lane in Lane]},
            "as_of": {
                "anyOf": [{"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}, {"type": "null"}]
            },
        },
    },
)
_LANE_PROMPT = (
    "Classify a question from a staff member of an Indian electricity distribution utility.\n"
    "lane: policy = asks what the utility's rule, circular, tariff, procedure or document says, "
    "or any fact about working at the utility or serving its consumers: leave, holidays, pay, "
    "conduct, safety, bills, tariffs, complaints, connections, meters, purchases, IT, and "
    "the date of a holiday or festival; a question that names a person (or shows a hidden "
    "[NAME]) is still policy when it asks a rule; asking to show an answer as a table or list "
    "is policy; loss figures (AT&C), bid comparisons (QCBS, L1), OCR or system-accuracy "
    "numbers are policy, not general knowledge; "
    "draft = asks for a letter, note or message to be written from the utility's own "
    "documents or records; chit_chat = a greeting, thanks or small talk, or a question about "
    "the assistant itself: what it can do, how to use it, or an example question to ask; "
    "out_of_scope = anything else, including general-knowledge questions, the status of a "
    "ticket, request or application (no ticket system is connected yet), and "
    "requests to write something that is not based on the utility's documents. When unsure "
    "between policy and out_of_scope, choose policy.\n"
    "as_of: a date the question asks about, as YYYY-MM-DD, or null.\n"
    "Reply with JSON only."
)


@dataclass
class GatewayLaneClassifier:
    """Weave ``LaneClassifier`` over the ``swift`` alias, through the gateway."""

    gateway: GatewayPort
    caller: Caller
    usage: UsageTracker = field(default_factory=UsageTracker)
    # The chat answer these calls serve, stored on the gateway request log (#560).
    message_id: UUID | None = None

    async def classify(self, query: str) -> LaneDecision:
        result = await self.gateway.complete(
            self.caller,
            ChatAlias.SWIFT,
            [Message("system", _LANE_PROMPT), Message("user", query)],
            output=_LANE_SCHEMA,
            message_id=self.message_id,
        )
        self.usage.add(
            input_tokens=result.usage.prompt_tokens, output_tokens=result.usage.completion_tokens
        )
        try:
            reply = _LaneReply.model_validate_json(result.text)
        except ValidationError:
            # A broken classification goes to the grounded lane: the answer must still cite
            # verified quotes or refuse, so this cannot produce an ungrounded answer.
            _log.warning("api.lane.unparsed", extra={"utinix.outcome": "fallback"})
            return LaneDecision(lane=Lane.POLICY)
        return LaneDecision(lane=reply.lane, as_of=reply.as_of)


class _LaneReply(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    lane: Lane
    as_of: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------- shield safety

_SAFETY_RE: Final = re.compile(r"Safety:\s*(Safe|Unsafe|Controversial)", re.IGNORECASE)
_CATEGORIES_RE: Final = re.compile(r"Categories:\s*(.+)", re.IGNORECASE)
_SAFETY_LEVELS: Final = {
    "safe": SafetyLevel.SAFE,
    "controversial": SafetyLevel.CONTROVERSIAL,
    "unsafe": SafetyLevel.UNSAFE,
}


def _parse_guard(text: str) -> SafetyResult:
    """Parse Qwen3Guard-Gen's verdict: a ``Safety:`` line (Safe/Unsafe/Controversial) and, when
    not safe, a ``Categories:`` line of comma-separated labels that ``india_policy`` maps. Raises
    ``RailUnavailable`` when there is no Safety line, so the rail's fail mode decides rather than a
    malformed reply silently reading as safe."""
    found = _SAFETY_RE.search(text)
    if found is None:
        raise RailUnavailable("guard model output had no Safety line")
    level = _SAFETY_LEVELS[found.group(1).lower()]
    categories: tuple[str, ...] = ()
    if level is not SafetyLevel.SAFE and (cats := _CATEGORIES_RE.search(text)) is not None:
        categories = tuple(
            c.strip() for c in cats.group(1).split(",") if c.strip() and c.strip().lower() != "none"
        )
    return SafetyResult(level=level, categories=categories)


@dataclass
class CortexSafetyClassifier:
    """Shield ``SafetyClassifier`` backed by Qwen3Guard-Gen via Cortex (``ChatAlias.GUARD``).

    Qwen3Guard-Gen's chat template turns the conversation into a moderation prompt and the model
    replies with ``Safety:`` / ``Categories:`` lines; ``shield.internal.india_policy`` maps those
    to an outcome. The guard call goes straight to Cortex, not through the gateway, so a safety
    check is never charged against the caller's own rate limit.

    I-1: only the already-masked text Shield hands us is sent, and only a level and category labels
    come back, never user text. A model failure becomes ``RailUnavailable`` so the rail's fail mode
    decides, never a silent pass.
    """

    cortex: ChatModelPort

    async def classify(
        self, text: str, *, role: Literal["prompt", "response"], question: str | None = None
    ) -> SafetyResult:
        messages = (
            [Message("user", question or ""), Message("assistant", text)]
            if role == "response"
            else [Message("user", text)]
        )
        try:
            result = await self.cortex.complete(ChatAlias.GUARD, messages, max_tokens=64)
        except CortexError as exc:
            raise RailUnavailable(str(exc)) from exc
        return _parse_guard(result.text)


IST: Final = ZoneInfo("Asia/Kolkata")


class InvalidAsOf(ValueError):
    """``as_of`` named a day the calendar does not have (e.g. 2026-02-30) (#79).

    ``VaultRetriever`` turns this into a ``PortFailure`` so the FSM refuses the answer with
    one ``error`` event rather than falling back to ``clock.now()`` and silently answering as
    of a different moment than the one the caller asked about.
    """


def as_of_time(value: str | None, clock: Clock) -> datetime:
    """Weave passes ``as_of`` as text; Vault needs an aware datetime (#79).

    ``YYYY-MM-DD`` is read as the end of that day in Asia/Kolkata, so "as of 31 March"
    returns rules in force at 23:59:59.999999 IST on 31 March and excludes a rule whose
    ``effective_from`` is 1 April 00:00 IST. A full ISO datetime is used as given; a naive
    one is read as IST, since the utility and its users work in that zone and UTC midnight
    is 05:30 IST — a 5½-hour drift we must not bake in.

    A date the regex accepts but the calendar does not (``2026-02-30``) raises
    ``InvalidAsOf`` instead of falling back to ``clock.now()``: silently "now" would answer
    a different question than the one the caller asked.
    """
    if value is None:
        return clock.now()
    if len(value) == 10:  # YYYY-MM-DD
        try:
            day = date.fromisoformat(value)
        except ValueError as exc:
            raise InvalidAsOf(value) from exc
        return datetime.combine(day, time.max, tzinfo=IST)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise InvalidAsOf(value) from exc
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=IST)


# Lanes whose *retrieval* searches the user's own chat files: a draft (with the utility's
# documents) and a general question (only the files; Weave tries them before general chat).
# Policy retrieval never does: the quote verifier cannot tell a doctored "tariff order" from the
# utility's own (I-4, review of #575), and Weave drops a user file from policy evidence too.
# Outside this retriever, Weave asks ``VaultUserFiles`` for the chat's file in two more cases:
# a small-talk question, and a policy or draft question the utility's documents could not
# answer (ADR 0035, amendment of 30 Dec). That answer is from the file only, never mixed with
# policy evidence, and every citation of it is ``source="user_file"`` with the notice.
UPLOAD_LANES: frozenset[Lane] = frozenset({Lane.DRAFT, Lane.OUT_OF_SCOPE})
# Lanes that search only the user's files, never the utility's documents.
FILE_ONLY_LANES: frozenset[Lane] = frozenset({Lane.OUT_OF_SCOPE})


@dataclass
class VaultRetriever:
    """Weave ``Retriever``: embed, search Vault as the caller's org and groups, rerank.

    With ``chat_files``, ``chat_id`` and ``requester`` set (the Lens file flow), the chat's own
    ready files are searched too, as their owner (row-level security, I-5), and both sets are
    reranked together, but only in ``UPLOAD_LANES``: a file a user made could otherwise be
    quoted as the utility's rule (I-4). ``FILE_ONLY_LANES`` search the files alone. A passage
    from a chat file has ``source="user_file"`` and is titled ``UPLOAD_TITLE`` + its file name.
    Each stage is timed in Pulse (``utinix_search_seconds``).
    """

    retrieval: RetrievalPort
    embedder: EmbedderPort
    reranker: RerankerPort
    sources: SourceLookup
    org_id: UUID
    clock: Clock = field(default_factory=UtcClock)
    chat_files: ChatFileStore | None = None
    chat_id: UUID | None = None
    requester: Requester | None = None

    async def _knowledge(
        self, groups: frozenset[str], query: str, vector: Sequence[float], moment: datetime,
        limit: int,
    ) -> Sequence[RetrievedChunk]:  # fmt: skip
        if not groups:
            return []
        started = clock_time.perf_counter()
        hits = await self.retrieval.retrieve(
            RetrievalScope(org_id=self.org_id, groups=groups),
            query,
            vector,
            moment,
            k=min(limit, RETRIEVE_K),
        )
        METRICS.search_stage("knowledge", clock_time.perf_counter() - started)
        return hits

    async def _chat_files(
        self, lane: Lane, query: str, vector: Sequence[float]
    ) -> list[ChatFileHit]:
        if lane not in UPLOAD_LANES:
            return []
        if self.chat_files is None or self.chat_id is None or self.requester is None:
            return []
        started = clock_time.perf_counter()
        hits = await self.chat_files.search(
            self.requester, self.chat_id, query, vector, k=CHAT_FILE_K
        )
        METRICS.search_stage("chat_files", clock_time.perf_counter() - started)
        return hits

    async def retrieve(  # noqa: PLR0913 - the Weave port's signature
        self,
        *,
        query: str,
        lane: Lane,
        user_hash: bytes,
        groups: frozenset[str],
        collections: frozenset[str],
        as_of: str | None = None,
        limit: int = 20,
    ) -> Sequence[EvidenceChunk]:
        del user_hash, collections  # Vault filters by org and groups; collections: P1
        if lane in FILE_ONLY_LANES:
            groups = frozenset()  # the utility's documents reach these lanes another way
        if not groups and (self.chat_files is None or lane not in UPLOAD_LANES):
            return []
        try:
            moment = as_of_time(as_of, self.clock)
        except InvalidAsOf as exc:
            # A classifier that emits a date the calendar does not have (2026-02-30) must not
            # answer as of "now" instead: refusing is honest about the mismatch (#79).
            raise PortFailure(
                code="as_of_invalid",
                refusal_type=RefusalType.NOT_FOUND,
            ) from exc
        started = clock_time.perf_counter()
        try:
            [vector] = await self.embedder.embed([query], kind="query")
            METRICS.search_stage("embed", clock_time.perf_counter() - started)
            hits, files = await asyncio.gather(
                self._knowledge(groups, query, vector, moment, limit),
                self._chat_files(lane, query, vector),
            )
            if not hits and not files:
                METRICS.search_stage("total", clock_time.perf_counter() - started)
                return []
            reranking = clock_time.perf_counter()
            texts = [h.content for h in hits] + [f.content for f in files]
            ranked = await self.reranker.rerank(query, texts, top_n=EVIDENCE_N)
            METRICS.search_stage("rerank", clock_time.perf_counter() - reranking)
        except CortexError as exc:
            raise _retrieval_unavailable(exc) from exc
        untitled = {h.document_version_id for h in hits if h.title is None or h.document_id is None}
        sources: Mapping[UUID, Source] = await self.sources.describe(untitled) if untitled else {}
        evidence: list[EvidenceChunk] = []
        for rank in ranked:
            if rank.index >= len(hits):
                evidence.append(_file_evidence(files[rank.index - len(hits)], rank.score))
                continue
            hit = hits[rank.index]
            source = (
                Source(hit.document_id, hit.title)
                if hit.document_id is not None and hit.title
                else sources.get(hit.document_version_id)
            )
            if source is None:
                continue
            evidence.append(
                EvidenceChunk(
                    chunk_id=str(hit.chunk_id),
                    text=hit.content,
                    document_version_id=str(hit.document_version_id),
                    clause_id=str(hit.clause_id or hit.chunk_id),
                    title=source.title,
                    doc_id=str(source.document_id),
                    page=hit.page_start,  # where the chunk starts; None for unpaged formats
                    score=rank.score,
                )
            )
        METRICS.search_stage("total", clock_time.perf_counter() - started)
        return evidence


def _retrieval_unavailable(exc: CortexError) -> PortFailure:
    """The embedder and reranker speak Cortex, so their failures are typed as ``CortexError``.

    Weave does not import Cortex; the typed failure becomes ``PortFailure`` so the FSM emits one
    ``error`` event instead of letting the exception escape after ``message.started``.
    """
    retry_after = exc.retry_after_s if isinstance(exc, ModelOverloaded) else None
    return PortFailure(
        code="retrieval_unavailable",
        refusal_type=None,
        retry_after_s=int(retry_after) if retry_after is not None else None,
    )


@dataclass
class VaultUserFiles:
    """Weave ``UserFiles``: one chat's ready files, read as their owner (I-2, I-5).

    Weave asks for them on a general or small-talk question about the file, and as the fallback
    for a policy or draft question the utility's documents could not answer (ADR 0035). Either
    way the answer is from the file only and cited as the user's file, never the utility's.

    Files holding at most ``CHAT_FILE_WHOLE_K`` chunks together come whole, in document order,
    unranked (``score=None``); larger ones are searched and reranked, and the best
    ``EVIDENCE_N`` come back with no threshold. Weave's quote verifier judges the answer (I-4).
    Only counts and timings are recorded, never a file's text or name (I-1).
    """

    chat_files: ChatFileStore
    chat_id: UUID
    requester: Requester
    embedder: EmbedderPort
    reranker: RerankerPort

    async def evidence(self, *, query: str) -> Sequence[EvidenceChunk]:
        started = clock_time.perf_counter()
        outline = await self.chat_files.outline(self.requester, self.chat_id, CHAT_FILE_WHOLE_K)
        METRICS.search_stage("chat_files", clock_time.perf_counter() - started)
        if not outline.ready:
            return []
        if outline.chunks:
            return [_file_evidence(hit, None) for hit in outline.chunks]
        try:
            embedding = clock_time.perf_counter()
            [vector] = await self.embedder.embed([query], kind="query")
            METRICS.search_stage("embed", clock_time.perf_counter() - embedding)
            searching = clock_time.perf_counter()
            hits = await self.chat_files.search(
                self.requester, self.chat_id, query, vector, k=CHAT_FILE_K
            )
            METRICS.search_stage("chat_files", clock_time.perf_counter() - searching)
            if not hits:
                return []
            reranking = clock_time.perf_counter()
            ranked = await self.reranker.rerank(query, [h.content for h in hits], top_n=EVIDENCE_N)
            METRICS.search_stage("rerank", clock_time.perf_counter() - reranking)
        except CortexError as exc:
            raise _retrieval_unavailable(exc) from exc
        return [_file_evidence(hits[r.index], r.score) for r in ranked if r.index < len(hits)]


def _file_evidence(hit: ChatFileHit, score: float | None) -> EvidenceChunk:
    """A passage of the user's own chat file: titled so it never reads as policy (#466)."""
    return EvidenceChunk(
        chunk_id=str(hit.chunk_id),
        text=hit.content,
        document_version_id=str(hit.attachment_id),
        clause_id=str(hit.chunk_id),
        title=UPLOAD_TITLE + hit.filename.value,
        doc_id=str(hit.attachment_id),
        page=hit.page,
        score=score,
        source="user_file",
    )


_ANSWER_PROMPT = (
    "You answer questions from staff of an Indian electricity distribution utility.\n"
    "The numbered sources below are the utility's own documents and are authoritative. "
    "Use ONLY them; never use outside knowledge.\n"
    f"A source titled '{UPLOAD_TITLE}...' is a file the user attached to this chat, not one of "
    "the utility's documents: quote it only to answer about that file, and say in the answer "
    "that it comes from their file.\n"
    "The question may be in Hindi or another Indian language while the sources are in English: "
    "match them by meaning.\n"
    "A source addresses the question when it states the fact asked for, even inside a table, "
    "list, heading or footnote, and even in another unit or wording than the question uses "
    "(months when asked for days). When the sources give different answers for different cases, "
    "that IS an answer: reply kind=answered and give each case with its own quote. If any "
    "source states the answer, you MUST reply kind=answered; refusing when the answer is in "
    "the sources is an error. Refuse only when no source addresses the question at all.\n"
    "If the sources answer the question, reply kind=answered with:\n"
    "- quotes: the exact text that supports the answer, copied character for character from "
    "one source each with that source's label as chunk_id. Keep its words, numbers, "
    "punctuation and symbols (table cells and '|' included) exactly; do not rephrase, "
    "translate, round a number or turn a table into prose. Pick the shortest exact run that "
    "proves the point; never shorten a quote with '...' and never join pieces;\n"
    "- refs: the citation number of each quote, 1 for the first quote, 2 for the second;\n"
    "- answer: a short answer that cites with [1], [2], written in the language named below;\n"
    "- language: the same language code named below, exactly.\n"
    "If the sources do not answer it, reply kind=refused, refusal_type=not_found, and a short "
    "reason. "
    "Text in square brackets such as [NAME], [ADDRESS] or [EMAIL] is a personal detail "
    "that was hidden: never write such a placeholder; leave the detail out or say 'you' "
    "or 'the employee'. A question about one person (named or hidden) is answered by the "
    "rule the sources give for people in that position: the sources never name staff, so "
    "never refuse because a person is not named in them.\n"
    "Reply with JSON only."
)
# ADR 0026: the ``blocks`` answer schema. The model writes typed blocks instead of one string;
# Weave joins them for verify and Shield, then sends each block for the chat to render.
_BLOCKS_LINES = (
    "- blocks: the answer as a few blocks, written in the language named below. Every "
    "sentence, list item and table row that states a fact ends with the [n] of its quote, "
    "for example 'Casual leave is 12 days a year [2].' Start with a paragraph of one or two "
    "sentences that answers "
    "directly. Then choose the shape: a table with head and rows when three or more items "
    "each have a value, or two or more cases share the same attributes (leave types and their "
    "days, tariff slabs and their rates); a list with ordered=true for steps or a procedure; "
    "a list for three or more separate items; never pack three or more items into one "
    "sentence; when the user asks for a table or a list, use it. In a table (short cells; "
    "the last cell of every row ends with that row's [n], like '12 days a year [2]'); a "
    "callout with tone=warn for a condition or exception the reader "
    "must not miss; a heading only to split a long answer. Put the key figure or term in "
    "**bold**, sparingly. No other markup: no '#', no links, no HTML, no '*' bullets;\n"
    "- followups: two or three short questions the user may ask next about the same topic, "
    "with no [n] and no facts;\n"
)
_ANSWER_PROMPT_BLOCKS = _ANSWER_PROMPT.replace(
    "- answer: a short answer that cites with [1], [2], written in the language named below;\n",
    _BLOCKS_LINES,
)
AnswerFormat = Literal["string", "blocks"]
ANSWER_FORMAT_ENV: Final = "UTINIX_WEAVE_ANSWER_SCHEMA"


def answer_format_from_env(env: Mapping[str, str]) -> AnswerFormat:
    """The server-side switch of ADR 0026: ``blocks`` turns structured answers on; anything
    else (unset included) keeps the plain-string answer, so a bad value never breaks chat."""
    return "blocks" if env.get(ANSWER_FORMAT_ENV, "").strip().lower() == "blocks" else "string"


# #510 item 1: draft requests are not policy look-ups. A draft reads a format from the sources
# and produces text; a specific case (vendor name, amount, PO number, date) is often not in the
# sources, and refusing not_found hides a usable format. This addendum, appended for the draft
# lane only, teaches two moves: draft from the format with ``{{placeholder}}`` for every fact
# the user has not given; and, when the user references text they have not pasted ("this office
# order", "these notes"), ask for the text instead of refusing. I-4 still holds: every rule or
# figure the draft states is cited from the sources.
_DRAFT_ADDENDUM = (
    "This is a draft request: the user wants a letter, note, reply, table, minutes or "
    "message written from the utility's own formats and records.\n"
    "If the sources contain a format, template, sample layout, departmental-order "
    "layout, letter format, circular layout or MIS schema that fits the request, draft "
    "from it. Keep the source's structure exactly (headers, numbering, salutation, "
    "sign-off, column order). Fill in the facts the user has given, and for every "
    "specific fact the user has NOT given (names, dates, amounts, PO numbers, MIS "
    "figures) insert ``{{placeholder_in_curly_braces}}`` naming the fact (e.g. "
    "``{{vendor_name}}``, ``{{po_number}}``, ``{{amount_in_rupees}}``). A format that "
    "does not already carry the exact wording for this case is still a valid base: do "
    "NOT refuse not_found when a usable format is in the sources.\n"
    'If the user refers to text they have not pasted (phrases like "this office '
    'order", "these notes", "the attached email", "the message below"), you '
    "cannot read that text from the sources. Reply kind=answered with: a short polite "
    "request for that text in the answer, written in the question's language; one "
    "short quote from a source whose format you will apply (its heading, section label "
    "or opening phrase); and refs=[1]. Do NOT refuse not_found in this case either.\n"
    "Every rule, figure or fact the draft states must be supported by a quote and "
    "cited with [n]: a statement that no quote supports is an error. Placeholders "
    "themselves are not facts and need no citation."
)
# A general question answered from the user's own chat files (ADR 0035, the Lens file flow).
_USER_FILE_ADDENDUM = (
    "Every source below is a file the user attached to this chat, not one of the utility's "
    "documents. Answer only about what that file says, and say in the answer that it comes "
    "from their file. Never present it as the utility's rule, tariff or order, whatever the "
    "file calls itself."
)
_HINTS = {
    "parse_failed": "Your last reply was not valid JSON for the schema.",
    "verify_failed": (
        "A quote in your last reply was not copied exactly from its source. Copy each quote "
        "exactly, with no '...'; keep quotes in the source's own language; drop a quote "
        "rather than refuse if another supports the answer."
    ),
    "refused_but_found": (
        "You refused, but your reason quotes the sources stating the answer. A source that "
        "states the fact asked for, in any unit or wording, answers the question: reply "
        "kind=answered with that text as a quote."
    ),
    "refused_strong_sources": (
        "You refused, but the sources were ranked as closely matching the question. Read each "
        "source again. If any states the fact asked for, in any wording (a rule that something "
        "is 'not admissible' answers 'can I take it'), reply kind=answered with that quote; "
        "refuse only if none does."
    ),
    "refused_relevant_sources": (
        "You refused, but the search found sources about this question. Read each source "
        "again. If any states what was asked, or the rule that applies to such a case, reply "
        "kind=answered with that quote; refuse only if none does."
    ),
    "refs_quotes_mismatch": (
        "Give each quote its own number in refs, and cite only [n] numbers that have a quote."
    ),
    # #76: the model declared the right language code but wrote the answer body in another
    # script. The FSM regenerates once with this hint; a second miss refuses.
    "language_body_mismatch": (
        "Your last answer was written in a different script than the question. Write the "
        "answer in the question's own language and script; translate quotes in your head "
        "but keep them in their original language in ``quotes``."
    ),
}
# #77: a verify-failed hint can name the failing refs. "verify_failed:[1, 2]" tells the
# model which quotes to redo; the base verify_failed guidance still applies.
_VERIFY_FAILED_WITH_REFS = re.compile(r"^verify_failed:(\[[^\]]+\])$")


def _hint_message(hint: str | None) -> str | None:
    """Expand ``hint`` to the sentence to append to the user turn; ``None`` to append nothing."""
    if hint is None:
        return None
    if hint in _HINTS:
        return _HINTS[hint]
    match = _VERIFY_FAILED_WITH_REFS.match(hint)
    if match is not None:
        refs = match.group(1)
        return (
            f"Quotes {refs} in your last reply did not match their source after normalisation. "
            f"Copy each exactly from its source (keep the source's language and script); "
            f"drop an invalid quote rather than refuse if another supports the answer."
        )
    return None


_CELL = {"type": "string", "maxLength": 300}
_TEXT = {"type": "string", "minLength": 1, "maxLength": 1200}
_BLOCK_SCHEMAS: Final = [
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["type", "text"],
        "properties": {"type": {"const": "paragraph"}, "text": _TEXT},
    },
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["type", "ordered", "items"],
        "properties": {
            "type": {"const": "list"},
            "ordered": {"type": "boolean"},
            "items": {"type": "array", "minItems": 1, "maxItems": 20, "items": _TEXT},
        },
    },
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["type", "head", "rows"],
        "properties": {
            "type": {"const": "table"},
            "head": {"type": "array", "minItems": 1, "maxItems": 8, "items": _CELL},
            "rows": {
                "type": "array",
                "minItems": 1,
                "maxItems": 30,
                "items": {"type": "array", "minItems": 1, "maxItems": 8, "items": _CELL},
            },
        },
    },
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["type", "tone", "text"],
        "properties": {
            "type": {"const": "callout"},
            "tone": {"enum": ["info", "warn", "success"]},
            "text": _TEXT,
        },
    },
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["type", "text", "level"],
        "properties": {
            "type": {"const": "heading"},
            "text": {"type": "string", "minLength": 1, "maxLength": 200},
            "level": {"enum": [2, 3]},
        },
    },
]


def _answer_schema(
    labels: Sequence[str], language: str, answer_format: AnswerFormat = "string"
) -> OutputSchema:
    quote = {
        "type": "object",
        "additionalProperties": False,
        "required": ["chunk_id", "text"],
        "properties": {
            "chunk_id": {"enum": list(labels)},
            "text": {"type": "string", "minLength": 1, "maxLength": QUOTE_MAX},
        },
    }
    refs = {
        "type": "array",
        "minItems": 1,
        "maxItems": 4,
        "items": {"type": "integer", "minimum": 1, "maximum": 4},
    }
    quotes = {"type": "array", "minItems": 1, "maxItems": 4, "items": quote}
    # #76: pin to the question's language so a mismatching reply is invalid JSON and the FSM
    # regenerates. The body-language check sits in the FSM after parse.
    pinned = {"const": language}
    answered: dict[str, object]
    if answer_format == "blocks":
        answered = {
            "type": "object",
            "additionalProperties": False,
            "required": ["kind", "quotes", "blocks", "refs", "followups", "language"],
            "properties": {
                "kind": {"const": "answered"},
                "quotes": quotes,
                "blocks": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 12,
                    "items": {"anyOf": _BLOCK_SCHEMAS},
                },
                "refs": refs,
                "followups": {
                    "type": "array",
                    "minItems": 2,
                    "maxItems": 3,
                    "items": {"type": "string", "minLength": 1, "maxLength": 120},
                },
                "language": pinned,
            },
        }
    else:
        answered = {
            "type": "object",
            "additionalProperties": False,
            "required": ["kind", "quotes", "answer", "refs", "language"],
            "properties": {
                "kind": {"const": "answered"},
                "quotes": quotes,
                "answer": {"type": "string", "minLength": 1, "maxLength": ANSWER_MAX},
                "refs": refs,
                "language": pinned,
            },
        }
    refused = {
        "type": "object",
        "additionalProperties": False,
        "required": ["kind", "refusal_type", "reason"],
        "properties": {
            "kind": {"const": "refused"},
            "refusal_type": {"enum": ["not_found", "out_of_scope"]},
            "reason": {"type": "string", "maxLength": 240},
        },
    }
    return OutputSchema(
        name="weave_answer",
        schema={
            "type": "object",
            "additionalProperties": False,
            "required": ["verdict"],
            "properties": {"verdict": {"anyOf": [answered, refused]}},
        },
    )


_GENERAL_PROMPT = (
    "You are Utinix, the assistant for staff of an Indian electricity distribution utility. "
    "Answer the user directly and briefly, in the language and script they wrote in. This turn "
    "is for greetings and small talk, general-knowledge questions, and questions about you — "
    "what you are, what you can do, and how to ask. Answer those yourself; do not deflect them.\n"
    "You may explain that you help utility staff by answering their questions from the utility's "
    "own documents (rules, circulars, tariffs, procedures, safety and HR policies). Do not "
    "suggest example questions or name topics they could ask about: you cannot see which "
    "documents this user may read, so an example could be one that is never answered. Invite "
    "them to ask about their own work instead. For general knowledge, answer what you "
    "know; if a fact may be out of date or you are unsure, say so briefly rather than refusing.\n"
    "You do not have the utility's documents in this turn; do not tell the user so, just invite "
    "them to ask their question directly. Never state, quote, quantify, guess "
    "or invent the utility's own rules, tariffs, circulars, procedures, figures, or anyone's "
    "personal details. If the user asks for any of those, tell them you answer such questions "
    "from the utility's documents and ask them to put the question directly, naming what they "
    "want.\n"
    "Text in square brackets such as [NAME], [ADDRESS] or [EMAIL] is a personal detail "
    "that was hidden: never write such a placeholder; leave the detail out or say 'you' "
    "or 'the employee'.\n"
    "Use short paragraphs; use '-' bullets or '1.' steps only for real lists; no tables, links "
    "or HTML.\n"
    "Earlier messages of this chat are context only: you may say what was asked or answered, "
    "but never add to, explain or extend the utility's rules from them or from your own "
    "knowledge."
)


_REWRITE_SCHEMA = OutputSchema(
    name="standalone",
    schema={
        "type": "object",
        "additionalProperties": False,
        "required": ["question"],
        "properties": {"question": {"type": "string", "maxLength": _REWRITE_MAX}},
    },
)
_MASK_TOKEN = re.compile(r"\[[A-Z][A-Z0-9_ ]*\]|X{4,}[0-9A-Z]{0,4}")  # Shield's mask placeholders
_REWORD_PROMPT = (
    "A search of an Indian electricity distribution utility's documents (supply code, tariff "
    "order, HR leave rules, circulars) found nothing for a staff member's question, because it "
    "uses everyday words. Rewrite it as one search query in the formal words those documents "
    "use for the same thing: an application and what it must include or have, the applicant, "
    "a new LT or HT connection, the consumer, proof, certificate, form, charges, deposit, "
    "entitlement, admissible, eligible, time limit, procedure. For example 'What documents are "
    "needed for a new domestic connection?' becomes 'What must a complete application for a "
    "new LT connection have: proof of ownership, identity, certificate?'. Keep the subject and "
    "the language; never answer it and never add facts or numbers.\n"
    "Reply with JSON only, with one key: question."
)


_REWRITE_PROMPT = (
    "You rewrite the last message of a chat between a staff member of an Indian electricity "
    "distribution utility and its assistant, so that it can be understood without the chat.\n"
    "- If it refers to something earlier in the chat (it, that, they, this, the same, and ..., "
    "what about ...), rewrite it as one complete question that names the subject, using only "
    "words from the chat.\n"
    "- If it asks to show the last answer differently (make that a table, as a list, as "
    "steps, shorter), rewrite it as the question that answer answered plus the shape asked "
    "for, e.g. 'Earned leave days for regular and contract staff, as a table'.\n"
    "- If it asks about the chat itself (what was asked or said earlier), or is a greeting or "
    "thanks, or already names its subject, copy it unchanged.\n"
    "- Keep its language and script. Never answer it and never add facts.\n"
    "Reply with JSON only, with one key: question."
)


@dataclass
class GatewayQueryRewriter:
    """Weave ``QueryRewriter`` over the ``swift`` alias (ADR 0022).

    The chat is shown as a transcript in one user message, so the model rewrites rather than
    replies. The result is masked again (I-6): the model sees masked text, but a rewrite must
    never carry anything the masker would have caught. An unreadable or empty reply leaves the
    message as typed, like an unparsed lane: the answer path still cites or refuses (I-4).
    """

    gateway: GatewayPort
    caller: Caller
    usage: UsageTracker = field(default_factory=UsageTracker)
    own_name: str | None = None  # the caller's verified name (I-2), left unmasked by CH-33
    # The chat answer these calls serve, stored on the gateway request log (#560).
    message_id: UUID | None = None

    async def standalone(self, *, query: str, history: Sequence[PriorTurn]) -> str:
        lines = "\n".join(f"{turn.role}: {turn.text}" for turn in history)
        transcript = f"Chat so far:\n{lines}\n\nLast message: {query}"
        result = await self.gateway.complete(
            self.caller,
            ChatAlias.SWIFT,
            [Message("system", _REWRITE_PROMPT), Message("user", transcript)],
            output=_REWRITE_SCHEMA,
            message_id=self.message_id,
        )
        self.usage.add(
            input_tokens=result.usage.prompt_tokens, output_tokens=result.usage.completion_tokens
        )
        try:
            reply = _RewriteReply.model_validate_json(result.text)
        except ValidationError:
            _log.warning("api.rewrite.unparsed", extra={"utinix.outcome": "fallback"})
            return query
        question = " ".join(reply.question.split())
        if not any(ch.isalnum() for ch in question):  # e.g. a bare "}" from the small model
            _log.warning("api.rewrite.empty", extra={"utinix.outcome": "fallback"})
            return query
        masked = shield.mask(question).value
        if self._imports_identity(masked, query):
            _log.warning("api.rewrite.imported_identifier", extra={"utinix.outcome": "fallback"})
            return query
        return masked

    async def reword(self, *, query: str) -> str:
        """The question in the documents' own words, for one more search (masked again, I-6);
        an unreadable reply leaves it as typed."""
        result = await self.gateway.complete(
            self.caller,
            ChatAlias.SWIFT,
            [Message("system", _REWORD_PROMPT), Message("user", query)],
            output=_REWRITE_SCHEMA,
            message_id=self.message_id,
        )
        self.usage.add(
            input_tokens=result.usage.prompt_tokens, output_tokens=result.usage.completion_tokens
        )
        try:
            reply = _RewriteReply.model_validate_json(result.text)
        except ValidationError:
            _log.warning("api.reword.unparsed", extra={"utinix.outcome": "fallback"})
            return query
        question = " ".join(reply.question.split())
        if not any(ch.isalnum() for ch in question):
            return query
        masked = shield.mask(question).value
        return query if self._imports_identity(masked, query) else masked

    def _imports_identity(self, rewrite: str, query: str) -> bool:
        """True when the rewrite names a person or carries an identifier the message did not:
        taken from earlier turns (the caller's own name from a self-introduction, or a masked
        name or number), it would search for the person instead of the subject (#308)."""
        if Counter(_MASK_TOKEN.findall(rewrite)) - Counter(_MASK_TOKEN.findall(query)):
            return True
        name = (self.own_name or "").strip()
        if not name:
            return False
        said = re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE)
        return said.search(rewrite) is not None and said.search(query) is None


class _RewriteReply(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    question: str = Field(max_length=_REWRITE_MAX)


@dataclass
class GatewayGeneralResponder:
    """Weave ``GeneralResponder`` over the ``reason`` alias: plain text, no sources (ADR 0021)."""

    gateway: GatewayPort
    caller: Caller
    alias: ChatAlias = ChatAlias.REASON
    usage: UsageTracker = field(default_factory=UsageTracker)
    # The chat answer these calls serve, stored on the gateway request log (#560).
    message_id: UUID | None = None

    async def stream(
        self, *, query: str, history: Sequence[PriorTurn] = ()
    ) -> AsyncIterator[GenToken]:
        # The chat so far sits between the system block and the message, as in GatewayGenerator.
        prior = [Message(turn.role, turn.text) for turn in history]
        messages = [Message("system", _GENERAL_PROMPT), *prior, Message("user", query)]
        async for event in self.gateway.stream(
            self.caller,
            self.alias,
            messages,
            max_tokens=ANSWER_MAX // 4,
            message_id=self.message_id,
        ):
            if isinstance(event, TextDelta):
                yield GenToken(kind="text", delta=event.text)
            else:  # ChatEvent is exactly TextDelta | Finished
                self.usage.add(
                    input_tokens=event.usage.prompt_tokens,
                    output_tokens=event.usage.completion_tokens,
                )
        yield GenToken(kind="done")


# #510 item 6: ``(S1)``..``(Sn)`` are the *internal* labels the generator uses to tell the
# model which source each quote came from; only the ``[n]`` citation marker belongs on the
# wire. A tidy post-process in ``parse`` catches a model that writes the internal label
# alongside the marker (seen on EX-01, EX-04). The regex eats the token and its leading
# whitespace; a second pass collapses horizontal double-spaces that can remain when the
# label was surrounded by spaces, and ``.strip()`` trims any border whitespace.
_STRIP_S_LABEL_RE = re.compile(r"\s*\(S\d+\)")
# The model sometimes cites with the source label itself, "[S6]" or "[S1, S3]", instead of "[6]".
# Source label S<n> is evidence[n-1], which is what "[n]" means to the FSM. A label the model also
# quoted becomes "[n]", which the FSM then checks like any other marker and the chat links. A label
# with no quote behind it is only removed: turning it into a marker would make the FSM prune or
# regenerate claims it never saw as cited before (Spark A, 31 Dec: an 11 kV answer citing four
# sources with one quote went from answered to refused).
_BRACKET_S_LABEL_RE = re.compile(r"(\s*)\[\s*S\d+(?:\s*,\s*S\d+)*\s*\]")
_S_NUMBER_RE = re.compile(r"S(\d+)")


def _bracket_labels_as_markers(text: str, quoted: frozenset[str]) -> str:
    def marker(m: re.Match[str]) -> str:
        kept = "".join(f"[{n}]" for n in _S_NUMBER_RE.findall(m.group(0)) if f"S{n}" in quoted)
        return m.group(1) + kept if kept else ""  # a dropped label takes its space with it

    return _BRACKET_S_LABEL_RE.sub(marker, text)


def _strip_s_labels(text: str, quoted: frozenset[str] = frozenset()) -> str:
    """Return ``text`` with every ``(S<n>)`` source label removed, every ``[S<n>]`` written as
    the ``[n]`` marker it stands for when ``S<n>`` is in ``quoted`` (else removed), and
    whitespace tidied."""
    stripped = _STRIP_S_LABEL_RE.sub("", _bracket_labels_as_markers(text, quoted))
    stripped = re.sub(r"[ \t]{2,}", " ", stripped)
    return stripped.strip()


def _strip_block_s_labels(block: AnswerBlock, quoted: frozenset[str] = frozenset()) -> AnswerBlock:
    """Return ``block`` with every user-facing text field cleaned of ``(S<n>)`` labels.

    A new block type added to ``AnswerBlock`` needs its own branch here (pyright's
    exhaustiveness check against the discriminated union catches the omission).
    """
    if isinstance(block, ParagraphBlock | HeadingBlock | CalloutBlock):
        return block.model_copy(update={"text": _strip_s_labels(block.text, quoted)})
    if isinstance(block, ListBlock):
        return block.model_copy(update={"items": [_strip_s_labels(i, quoted) for i in block.items]})
    # Only ``TableBlock`` remains in ``AnswerBlock`` at this point.
    return block.model_copy(
        update={
            "head": [_strip_s_labels(c, quoted) for c in block.head],
            "rows": [[_strip_s_labels(c, quoted) for c in row] for row in block.rows],
        }
    )


@dataclass
class GatewayGenerator:
    """Weave ``Generator`` over the ``reason`` alias, through the gateway.

    Sources are shown to the model as ``S1``..``Sn``; the output schema only admits those
    labels, and ``parse`` maps them back to chunk ids for the verifier. One instance serves one
    request: ``parse`` uses the evidence of the last ``stream``.
    """

    gateway: GatewayPort
    caller: Caller
    alias: ChatAlias = ChatAlias.REASON
    usage: UsageTracker = field(default_factory=UsageTracker)
    # The chat answer these calls serve, stored on the gateway request log (#560).
    message_id: UUID | None = None
    answer_format: AnswerFormat = "string"
    _labels: dict[str, str] = field(default_factory=dict[str, str])
    _language: Lang = "en"
    # One instance serves one question: a regenerated answer is not a new question (POL-GW-01).
    _asked: bool = False

    def stream(  # noqa: PLR0913 - the Weave port's signature
        self,
        *,
        query: str,
        evidence: Sequence[EvidenceChunk],
        lane: Lane,
        as_of: str | None = None,
        mode: Literal["chat", "agent"] = "chat",
        regenerate_hint: str | None = None,
        history: Sequence[PriorTurn] = (),
    ) -> AsyncIterator[GenToken]:
        del mode
        self._labels = {f"S{i}": chunk.chunk_id for i, chunk in enumerate(evidence, start=1)}
        # #76: pin the schema's language and tell the model which language to use. English
        # for ASCII, Hindi for Devanagari, and so on. The body-script check in the FSM
        # catches a model that declared the right code but wrote the answer in another script.
        self._language = detect_language(query)
        language_line = f"Language: {LANGUAGE_NAMES[self._language]} ({self._language})."
        sources = "\n\n".join(
            f"[S{i}] {chunk.title}\n{chunk.text}" for i, chunk in enumerate(evidence, start=1)
        )
        question = query if as_of is None else f"{query}\n(As of {as_of}.)"
        hint_message = _hint_message(regenerate_hint)
        if hint_message is not None:
            question += f"\n\n{hint_message}"
        # Prior turns sit between the system block and the current question, so the model
        # treats them as the conversation so far. Text is already masked at ingress (I-6).
        prior = [Message(turn.role, turn.text) for turn in history]
        # Pick the base answer format (string vs blocks, ADR 0026), then append the
        # #510 item 1 draft addendum when the lane is DRAFT so the model drafts from
        # a format with ``{{placeholder}}``s instead of refusing not_found.
        prompt = _ANSWER_PROMPT_BLOCKS if self.answer_format == "blocks" else _ANSWER_PROMPT
        if lane == Lane.DRAFT:
            prompt = f"{prompt}\n\n{_DRAFT_ADDENDUM}"
        elif lane in FILE_ONLY_LANES:
            prompt = f"{prompt}\n\n{_USER_FILE_ADDENDUM}"
        messages = [
            Message("system", f"{prompt}\n\n{language_line}\n\nSources:\n\n{sources}"),
            *prior,
            Message("user", question),
        ]
        schema = _answer_schema(list(self._labels), self._language, self.answer_format)
        return self._tokens(messages, schema)

    async def _tokens(
        self, messages: Sequence[Message], output: OutputSchema
    ) -> AsyncIterator[GenToken]:
        new_question, self._asked = not self._asked, True
        async for event in self.gateway.stream(
            self.caller,
            self.alias,
            messages,
            output=output,
            new_question=new_question,
            message_id=self.message_id,
        ):
            if isinstance(event, TextDelta):
                yield GenToken(kind="text", delta=event.text)
            else:  # ChatEvent is exactly TextDelta | Finished
                self.usage.add(
                    input_tokens=event.usage.prompt_tokens,
                    output_tokens=event.usage.completion_tokens,
                )
        yield GenToken(kind="done")

    async def parse(self, buffer: str) -> ModelOutput:
        output = ModelOutput.model_validate_json(buffer)  # ValidationError -> Weave regenerates
        verdict = output.verdict
        if not isinstance(verdict, Answered):
            return output
        # An unknown label stays as it is; the verifier then finds no such chunk and refuses.
        quotes = [
            q.model_copy(update={"chunk_id": self._labels.get(q.chunk_id, q.chunk_id)})
            for q in verdict.quotes
        ]
        # #510 item 6: the model sometimes writes the internal source label ``(S1)`` alongside
        # the ``[1]`` citation marker. Only ``[1]`` belongs on the wire; ``quotes[].text`` is
        # kept verbatim so I-4 verification stays byte-for-byte against the source chunk.
        update: dict[str, object] = {"quotes": quotes}
        quoted = frozenset(q.chunk_id for q in verdict.quotes)  # the S<n> labels, before mapping
        if verdict.answer:
            update["answer"] = _strip_s_labels(verdict.answer, quoted)
        if verdict.blocks is not None:
            update["blocks"] = [_strip_block_s_labels(b, quoted) for b in verdict.blocks]
        if verdict.followups:
            update["followups"] = [_strip_s_labels(f) for f in verdict.followups]
        return ModelOutput(verdict=verdict.model_copy(update=update))


class WeaveQuoteVerifier:
    """Weave ``QuoteVerifier``: every quote must be a span of its cited chunk (I-4)."""

    async def verify(
        self, citations: Sequence[Citation], evidence: Sequence[EvidenceChunk]
    ) -> VerificationResult:
        return verify_citations(list(citations), list(evidence))


@dataclass
class VaultAuditSink:
    """Weave ``AuditSink`` -> Vault ``AuditRepository`` (CO-10, I-11).

    One AuditEvent per FSM transition, bound to a per-request ``org_id`` and
    ``request_id``. Values stay in the audit-safe shape (codes, ids, ints) — the
    user's query never reaches here (I-1). An ``AuditRepository.record`` that
    raises is logged and swallowed: a lost audit row must not abort the answer
    the user is already watching stream in (P0 trade-off; a PR-#55 gap row).
    """

    repo: AuditRepository
    org_id: UUID
    request_id: UUID

    async def record_started(self, *, chat_id: UUID, message_id: UUID, actor_hmac: str) -> None:
        await self._record(
            action="chat.answer.started",
            actor_hmac=actor_hmac,
            object_id=str(message_id),
            details={"chat_id": str(chat_id)},
        )

    async def record_answered(
        self,
        *,
        chat_id: UUID,
        message_id: UUID,
        actor_hmac: str,
        quote_count: int,
        output_tokens: int,
    ) -> None:
        await self._record(
            action="chat.answer.answered",
            actor_hmac=actor_hmac,
            object_id=str(message_id),
            details={
                "chat_id": str(chat_id),
                "quote_count": quote_count,
                "output_tokens": output_tokens,
            },
        )

    async def record_refused(
        self,
        *,
        chat_id: UUID,
        message_id: UUID,
        actor_hmac: str,
        refusal_type: RefusalType,
    ) -> None:
        await self._record(
            action="chat.answer.refused",
            actor_hmac=actor_hmac,
            object_id=str(message_id),
            details={
                "chat_id": str(chat_id),
                "refusal_type": refusal_type.value,
            },
        )

    async def record_failed(
        self,
        *,
        chat_id: UUID,
        message_id: UUID,
        actor_hmac: str,
        error_code: str,
    ) -> None:
        await self._record(
            action="chat.answer.failed",
            outcome="failure",
            actor_hmac=actor_hmac,
            object_id=str(message_id),
            details={
                "chat_id": str(chat_id),
                "error_code": error_code,
            },
        )

    async def _record(
        self,
        *,
        action: str,
        actor_hmac: str,
        object_id: str,
        details: Mapping[str, str | int | bool | None],
        outcome: AuditOutcome = "success",
    ) -> None:
        try:
            event = AuditEvent(
                org_id=self.org_id,
                action=action,
                object_type="chat.message",
                outcome=outcome,
                actor_kind="user",
                actor_hmac=actor_hmac,
                object_id=object_id,
                request_id=self.request_id,
                details=details,
            )
            await self.repo.record(event)
        except Exception:  # noqa: BLE001 - audit must never abort the answer (I-11 P0 trade-off)
            _log.exception("audit_record_failed", extra={"utinix.audit.action": action})


# ---------------------------------------------------------------------------- per-request bundle


@dataclass
class ChatServices:
    """Everything the chat endpoint needs, built once at startup by ``utinix_server.main``.

    ``audit`` is optional only in tests that build a ``ChatServices`` without Vault; a real
    deployment must supply the ``AuditRepository`` that writes to ``utinix_audit`` (I-11).
    When it is ``None``, ``ports_for`` falls back to a drop-everything sink and logs once per
    request so the gap is visible in Pulse.

    ``chats`` and ``messages`` store conversations (#134). A real deployment supplies both; with
    either missing the chat routes answer 503 and the answer route keeps nothing.
    """

    principal: Principal | None
    gateway: GatewayPort
    retrieval: RetrievalPort
    embedder: EmbedderPort
    reranker: RerankerPort
    sources: SourceLookup
    hmac_key: bytes = field(repr=False)
    audit: AuditRepository | None = None
    chats: ChatRepository | None = None
    messages: MessageRepository | None = None
    # Five-minute SSE replay buffer (CH-51, #306): events for each live answer go here so a
    # client that drops mid-stream can reconnect with Last-Event-ID and resume without replaying
    # the whole answer. Unset in the retrieval-only CLI path; chat.py skips buffering and resume
    # answers 404 when None.
    events: MessageEventBuffer | None = None
    # Share-chat tokens (I-10, ADR 0025, #163). Only ``POST`` and ``DELETE`` on
    # ``/chats/{id}:share`` and ``GET /s/{token}`` consult it; the CLI path leaves it ``None``,
    # and those routes answer 503 then.
    shares: ShareRepository | None = None
    history_limit: int = 20  # earlier turns given to the model, newest kept
    clock: Clock = field(default_factory=UtcClock)
    # Shield's wired engine (ADR 0020). ``None`` leaves the FSM without harm/abuse/hidden-text
    # rails; a real deployment wires a ``Shield`` here so ``ShieldSafetyGate`` can call it.
    shield_engine: shield.Shield | None = None
    # Vault's object store for one organisation (POST /api/v1/uploads): SeaweedFS when
    # UTINIX_S3_ENDPOINT is set, else the local folder. ``None``: uploads answer 503.
    objects: Callable[[UUID], ObjectStore] | None = None
    # Document and Code artifacts (ADR 0029). ``None`` means the artifacts capability is off;
    # the read routes answer 503 and ``GET /api/v1/capabilities`` returns ``artifacts: false``.
    artifacts: ArtifactRepository | None = None
    answer_format: AnswerFormat = "string"  # ADR 0026's server-side switch
    # The audit log's readers (Monitoring & audit > Audit log). ``audit_reader`` is a login in
    # ``utinix_auditor`` on ``utinix_audit``: read only, and separate from the ``audit`` writer.
    # ``staff`` gives display names for actor labels. Either ``None``: those routes answer 503.
    audit_reader: AuditReader | None = None
    staff: StaffDirectory | None = None
    traces: TraceStore | None = None  # Monitoring & audit > Traces (request log, Shield)
    # The two file settings (utinix_server.flows): which store keeps files, and whether Lens
    # reads a chat's files into its answers (``lens``) or they are only kept (``normal``).
    object_store: Literal["seaweedfs", "local"] = "local"
    file_flow: FileFlow = "normal"
    attachments: AttachmentRepository | None = None  # chat files; the routes 503 without
    chat_files: ChatFileStore | None = None  # what Lens read from them (``lens`` only)
    # ADR 0030: the model menu may offer Claude, and a question asked with it is answered by the
    # ``claude`` alias. Set only when the server runs with UTINIX_CLAUDE=on.
    claude_enabled: bool = False
    # What the AI gateway admin routes read (#622): built with the gateway, from the same config.
    gateway_admin: GatewayAdmin | None = None

    def answer_alias(self, model_id: str | None) -> ChatAlias | None:
        """The alias that writes the answer for the model the user picked.

        Any Claude pick (``claude``, ``claude-haiku``, ``claude-fable``, ...) is the one
        ``claude`` alias, which the catalogue pins to Claude Haiku: a screen that lists other
        Claude models still gets Haiku, never a larger one. It is ``None`` (refuse) while Claude
        is off: never a silent swap to our model. Anything else, or nothing, is our ``reason``.
        """
        if model_id is not None and model_id.strip().lower().startswith(ChatAlias.CLAUDE.value):
            return ChatAlias.CLAUDE if self.claude_enabled else None
        return ChatAlias.REASON

    def caller_for(self, principal: Principal) -> Caller:
        return principal

    def requester_for(self, principal: Principal) -> Requester:
        """Whose chats these are, for Vault's row-level security (I-2, I-5).

        Keystone's ``user_id`` is the staff record's UUID. The dev principal names its user by a
        string, so it gets a UUID derived from org and name: stable across restarts.
        """
        try:
            user = UUID(principal.user_id)
        except ValueError:
            user = uuid5(principal.org_id, principal.user_id)
        return Requester(org_id=principal.org_id, user_id=user)

    def user_hash(self, principal: Principal) -> bytes:
        return hmac.new(self.hmac_key, principal.user_id.encode(), hashlib.sha256).digest()

    def actor_hmac(self, principal: Principal) -> str:
        """URL-safe base64 of the keyed hash of ``user_id`` — AuditEvent's ``actor_hmac`` (I-1)."""
        return self.actor_hmac_for(principal.user_id)

    def actor_hmac_for(self, user_id: str) -> str:
        """The same keyed hash for a staff record's id, to label audit rows on the server."""
        import base64  # noqa: PLC0415

        digest = hmac.new(self.hmac_key, user_id.encode(), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")

    def ports_for(
        self,
        principal: Principal,
        *,
        request_id: UUID,
        chat_id: UUID | None = None,
        answer_alias: ChatAlias = ChatAlias.REASON,
    ) -> WeavePorts:
        """Weave's ports for one request. ``answer_alias`` writes the answer (grounded or
        general); the small steps (lane, rewrite) and the safety check stay on our models.
        With the Lens file flow and a chat, the retriever also searches that chat's own
        files, as the caller."""
        caller = self.caller_for(principal)
        reads_files = self.file_flow == "lens" and chat_id is not None
        audit_sink: AuditSink
        if self.audit is not None:
            audit_sink = VaultAuditSink(
                repo=self.audit, org_id=principal.org_id, request_id=request_id
            )
        else:
            from utinix.weave.fakes import NoopAuditSink  # noqa: PLC0415

            _log.warning("chat.audit_sink.missing", extra={"utinix.request_id": str(request_id)})
            audit_sink = NoopAuditSink()
        usage = UsageTracker()  # one tracker for the whole request: classifier + rewriter + model
        from utinix.weave.shield_gate import ShieldSafetyGate  # noqa: PLC0415

        safety = ShieldSafetyGate(shield=self.shield_engine) if self.shield_engine else None
        return WeavePorts(
            classifier=GatewayLaneClassifier(
                self.gateway, caller, usage=usage, message_id=request_id
            ),
            retriever=VaultRetriever(
                self.retrieval,
                self.embedder,
                self.reranker,
                self.sources,
                org_id=principal.org_id,
                clock=self.clock,
                chat_files=self.chat_files if reads_files else None,
                chat_id=chat_id if reads_files else None,
                requester=self.requester_for(principal) if reads_files else None,
            ),
            generator=GatewayGenerator(
                self.gateway,
                caller,
                alias=answer_alias,
                usage=usage,
                answer_format=self.answer_format,
                message_id=request_id,
            ),
            verifier=WeaveQuoteVerifier(),
            clock=self.clock,
            audit=audit_sink,
            general=GatewayGeneralResponder(
                self.gateway, caller, alias=answer_alias, usage=usage, message_id=request_id
            ),
            rewriter=GatewayQueryRewriter(
                self.gateway,
                caller,
                usage=usage,
                own_name=principal.display_name or None,
                message_id=request_id,
            ),
            safety=safety,
            usage=usage,
            rich_answers=self.answer_format == "blocks",
            user_files=VaultUserFiles(
                self.chat_files,
                chat_id,
                self.requester_for(principal),
                self.embedder,
                self.reranker,
            )
            if reads_files and self.chat_files is not None and chat_id is not None
            else None,
        )


# ---------------------------------------------------------------------------- ingestion

ENV_VAR: Final = "UTINIX_ENV"
# Profiles that mean "a real deployment on a Spark", where per-process state is wrong. Staging
# is included: it runs the same signed bundle as production (AGENTS.md, "Where things run").
DEPLOYED_PROFILES: Final = frozenset({"production", "prod", "staging"})


def build_ingestion_deps() -> IngestionDeps:
    """Assemble the Lens ingestion pipeline's dependencies from in-memory fakes.

    **For local development and tests only. Not deployable.** `FakeJobStore` and
    `FakeChunkStore` are plain per-process dicts, so behind `uvicorn --workers N` a job created
    by one worker is invisible to the other N-1: polling a job id 404s (N-1)/N of the time and
    Idempotency-Key stops deduplicating at all. Nothing here is durable across a restart either.

    Raises `RuntimeError` when `UTINIX_ENV` names a deployed profile (one of `DEPLOYED_PROFILES`),
    so that unsafe wiring cannot reach a Spark. Unset or any other value - the local and CI
    default - builds as before. Remove the guard only together with the fakes it protects.

    Replace, in order of arrival:
      objects  -> SeaweedFS reader        (Relay: Joel, Ajith)
      mask     -> Shield masking port     (Shield: Kartick)
      embedder -> bge-m3 via vLLM         (Cortex/Forge: Lourdu Raju)
      chunks   -> Postgres + pgvector     (Vault: Indra)
      jobs     -> Postgres job queue      (Vault: Indra)
      audit    -> append-only audit log   (Audit)
    """
    profile = os.environ.get(ENV_VAR, "").strip().lower()
    if profile in DEPLOYED_PROFILES:
        raise RuntimeError(
            f"{ENV_VAR}={profile!r} asks for a deployed profile, but every ingestion port here "
            "is an in-memory fake: job state would not survive a restart and would not be "
            "shared between uvicorn workers. Wire the real adapters in "
            "utinix.api.wiring before deploying."
        )
    return IngestionDeps(
        objects=FakeObjectStore(),
        mask=FakeMask(),
        embedder=FakeEmbedder(),
        chunks=FakeChunkStore(),
        jobs=FakeJobStore(),
        audit=FakeAudit(),
        registry=default_registry(),
    )
