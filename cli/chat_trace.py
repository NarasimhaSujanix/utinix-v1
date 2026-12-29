"""One grounded answer, step by step, for the console's "Ask with documents" panel.

It runs the same code as POST /api/v1/chats/{id}/messages: Weave's state machine over the same
adapters (``utinix.api.wiring``), Conduit's real gateway, Vault's real retrieval and the Forge
models. Each port is wrapped in a recorder, so the page can show what every layer did, in order:

    Keystone (dev stub) -> Shield mask (I-6)
                        -> Weave rewrite a follow-up -> Conduit -> Cortex swift   (follow-ups)
                        -> Weave lane -> Conduit -> Cortex swift
                        -> Shield input rails -> Cortex guard        (when the guard is served)
                        -> Weave general reply -> Conduit -> Cortex reason  (small talk, off topic)
                        -> Weave retrieve -> Cortex embed -> Vault search -> Cortex rerank
                        -> Weave generate -> Conduit -> Cortex reason
                        -> Weave verify quotes -> Shield output rails -> SSE events

Local and dev only: it uses the dev identity and the dev database from ``dev_chat.py``. The
question and the model's raw output go to the console page only; nothing is logged (I-1).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
import uuid
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from datetime import datetime
from itertools import count
from typing import Any, Literal

import dev_chat

from utinix.api.dev_identity import Principal
from utinix.api.wiring import (
    GatewayGeneralResponder,
    GatewayGenerator,
    GatewayLaneClassifier,
    GatewayQueryRewriter,
    ManifestSources,
    Source,
    UtcClock,
    VaultRetriever,
    WeaveQuoteVerifier,
)
from utinix.conduit.api import Gateway
from utinix.conduit.config import GatewayConfig
from utinix.conduit.ports import Caller, GatewayRequestRecord
from utinix.contracts.text import MaskedText
from utinix.cortex import ChatAlias, Message, OutputSchema
from utinix.cortex.catalogue import Catalogue, load_catalogue
from utinix.cortex.client import VLLMCortex
from utinix.cortex.ports import ChatEvent, ChatResult, RerankHit, Vector
from utinix.shield.api import Shield, mask, mask_with_report
from utinix.shield.ports import InputRequest, OutputRequest, Verdict
from utinix.vault.api import create_engine, create_gateway_request_repository, create_retrieval
from utinix.vault.ports import RetrievalPort, RetrievalScope, RetrievedChunk
from utinix.weave import (
    ChatAnswerRequest,
    Citation,
    EvidenceChunk,
    GenToken,
    Lane,
    LaneDecision,
    ModelOutput,
    PriorTurn,
    UsageTracker,
    VerificationResult,
    WeavePorts,
    run_chat_answer,
)
from utinix.weave.fakes import NoopAuditSink
from utinix.weave.shield_gate import ShieldSafetyGate

# The server's own Shield builder, so the trace cannot drift from what the API wires.
from utinix_server.main import DevLimits, _build_shield

Emit = Callable[[dict[str, Any]], None]
Layer = Literal["keystone", "shield", "weave", "conduit", "cortex", "vault"]
SNIPPET = 160
HISTORY_LIMIT = 20  # as ChatServices.history_limit: earlier turns given to the model, newest kept
_CITE_MARK = re.compile(r"\s*\[\d+\]")  # as api.chat: an earlier answer's [N] markers go


class Recorder:
    """Sends ``begin``/``end`` pairs so the page can nest and time every step."""

    def __init__(self, emit: Emit) -> None:
        self.emit = emit
        self._ids = count(1)

    def begin(self, layer: Layer, title: str, detail: str = "") -> tuple[int, float]:
        step = next(self._ids)
        self.emit({"t": "begin", "id": step, "layer": layer, "title": title, "detail": detail})
        return step, time.perf_counter()

    def end(
        self,
        started: tuple[int, float],
        result: str,
        *,
        ok: bool = True,
        items: Sequence[Mapping[str, object]] = (),
        raw: str | None = None,
    ) -> None:
        step, t0 = started
        self.emit(
            {
                "t": "end",
                "id": step,
                "ms": round((time.perf_counter() - t0) * 1000),
                "ok": ok,
                "result": result,
                "items": list(items),
                "raw": raw,
            }
        )


def _snip(text: str) -> str:
    return text if len(text) <= SNIPPET else text[: SNIPPET - 1] + "…"


# ------------------------------------------------------------------------- Conduit and Cortex


class TracedPolicy:
    def __init__(self, inner: DevLimits) -> None:
        self.inner = inner
        self.last: Mapping[str, object] = {}

    async def get(self, key: str, scope: str) -> Mapping[str, object]:
        self.last = await self.inner.get(key, scope)
        return self.last


class TracedSink:
    """Catches the request-log row Conduit writes, then passes it on to Vault."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.last: GatewayRequestRecord | None = None

    async def write(self, record: GatewayRequestRecord) -> None:
        self.last = record
        await self.inner.write(record)


class TracedGateway:
    """Conduit, recorded: admission, limits, the Cortex call and the log row it wrote."""

    def __init__(self, inner: Gateway, rec: Recorder, policy: TracedPolicy, sink: TracedSink):
        self.inner, self.rec, self.policy, self.sink = inner, rec, policy, sink

    def _row(self) -> list[dict[str, object]]:
        row = self.sink.last
        limits = self.policy.last
        items: list[dict[str, object]] = []
        if limits:
            items.append(
                {
                    "label": "Limits applied",
                    "value": f"{limits.get('user_tokens_per_minute'):,} tokens/min per user, "
                    f"{limits.get('department_tokens_per_minute'):,} per department",
                }
            )
        if row is not None:
            items.append(
                {
                    "label": "Log row written to Vault (no text, ever)",
                    "value": f"outcome={row.outcome} · alias={row.alias} · model={row.model} · "
                    f"reserved={row.reserved_tokens} · in={row.prompt_tokens} · "
                    f"out={row.completion_tokens} · first token={row.first_token_ms} ms · "
                    f"user=HMAC {row.user_hmac[:12]}…",
                }
            )
        return items

    def _begin(self, alias: ChatAlias, output: OutputSchema | None) -> tuple[int, float]:
        shape = f", output forced to the '{output.name}' JSON schema" if output else ""
        return self.rec.begin(
            "conduit",
            f"Gateway → {'LiteLLM → ' if dev_chat.litellm_on() else ''}Cortex '{alias.value}'",
            f"check caller, limits and tokens, then call the model{shape}",
        )

    async def complete(
        self,
        caller: Caller,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
        new_question: bool = True,
        message_id: uuid.UUID | None = None,
    ) -> ChatResult:
        started = self._begin(alias, output)
        try:
            result = await self.inner.complete(
                caller,
                alias,
                messages,
                output=output,
                max_tokens=max_tokens,
                new_question=new_question,
                message_id=message_id,
            )
        except Exception as error:
            self.rec.end(started, f"denied or failed: {type(error).__name__}", ok=False,
                         items=self._row())  # fmt: skip
            raise
        self.rec.end(started, f"{result.usage.completion_tokens} tokens from {result.model}",
                     items=self._row())  # fmt: skip
        return result

    async def stream(
        self,
        caller: Caller,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
        new_question: bool = True,
        message_id: uuid.UUID | None = None,
    ) -> AsyncIterator[ChatEvent]:
        started = self._begin(alias, output)
        events = 0
        try:
            async for event in self.inner.stream(
                caller,
                alias,
                messages,
                output=output,
                max_tokens=max_tokens,
                new_question=new_question,
                message_id=message_id,
            ):
                events += 1
                yield event
        except Exception as error:
            self.rec.end(started, f"denied or failed: {type(error).__name__}", ok=False,
                         items=self._row())  # fmt: skip
            raise
        row = self.sink.last
        tokens = row.completion_tokens if row else events
        self.rec.end(started, f"streamed {tokens} tokens", items=self._row())


def traced_engine(catalogue: Catalogue, rec: Recorder) -> None:
    """Say which way generation goes (ADR 0027): via the LiteLLM proxy, or straight to vLLM.

    Only the ``reason`` server goes through the proxy; embed, rerank and guard stay direct.
    """
    started = rec.begin("conduit", "Gateway engine", "how Cortex reaches the answer model")
    reason = catalogue.base_url("reason")
    if dev_chat.litellm_on():
        rec.end(started, f"LiteLLM proxy at {reason} → vLLM 'reason' (embed, rerank, guard direct)")
    else:
        rec.end(started, f"direct to vLLM at {reason} (LiteLLM off)")


class TracedCortex:
    """Embed, rerank and Shield's guard call, recorded. Answer chat goes through the gateway
    above; the guard goes straight to Cortex, as in the API, so it is not charged to the caller."""

    def __init__(self, inner: VLLMCortex, rec: Recorder) -> None:
        self.inner, self.rec = inner, rec

    async def complete(
        self,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
    ) -> ChatResult:
        started = self.rec.begin(
            "cortex", f"Cortex '{alias.value}'", "the guard model reads the masked text"
        )
        try:
            result = await self.inner.complete(
                alias, messages, output=output, max_tokens=max_tokens
            )
        except Exception as error:
            self.rec.end(started, f"unavailable: {type(error).__name__}", ok=False)
            raise
        # The guard replies with labels only ("Safety: Unsafe / Categories: Violent").
        verdict = " · ".join(line.strip() for line in result.text.splitlines() if line.strip())
        self.rec.end(started, verdict or f"{result.usage.completion_tokens} tokens")
        return result

    async def embed(
        self, texts: Sequence[str], *, kind: Literal["query", "document"] = "document"
    ) -> list[Vector]:
        started = self.rec.begin("cortex", "Embed the question", "bge-m3 → a 1024-number vector")
        vectors = await self.inner.embed(texts, kind=kind)
        self.rec.end(started, f"{len(vectors[0])} dimensions")
        return vectors

    async def rerank(self, query: str, documents: Sequence[str], *, top_n: int) -> list[RerankHit]:
        started = self.rec.begin(
            "cortex",
            "Rerank the passages",
            f"reranker reads the question with each of {len(documents)} passages",
        )
        hits = await self.inner.rerank(query, documents, top_n=top_n)
        self.rec.end(
            started,
            f"best score {hits[0].score:.2f}" if hits else "nothing to rank",
            items=[{"label": f"{h.score:.3f}", "value": _snip(documents[h.index])} for h in hits],
        )
        return hits


class TracedRetrieval:
    def __init__(self, inner: RetrievalPort, rec: Recorder) -> None:
        self.inner, self.rec = inner, rec

    async def retrieve(
        self, scope: RetrievalScope, text: str, dense: Vector, as_of: datetime, k: int = 20
    ) -> list[RetrievedChunk]:
        started = self.rec.begin(
            "vault",
            "Search the documents",
            f"keyword + vector search, filtered in SQL to org and groups "
            f"{', '.join(sorted(scope.groups))}, in force on {as_of:%Y-%m-%d}",
        )
        hits = await self.inner.retrieve(scope, text, dense, as_of, k=k)
        self.rec.end(
            started,
            f"{len(hits)} passages this user may see",
            ok=bool(hits),
            items=[{"label": f"{h.score:.3f}", "value": _snip(h.content)} for h in hits],
        )
        return hits


class TracedSources:
    def __init__(self, inner: ManifestSources) -> None:
        self.inner = inner

    async def describe(self, version_ids: Collection[uuid.UUID]) -> Mapping[uuid.UUID, Source]:
        return await self.inner.describe(version_ids)


# ----------------------------------------------------------------------------------- Shield


def traced_mask(question: str, rec: Recorder) -> str:
    """Shield's ingress masking, as the API does before Weave sees the question (I-6).

    Shows per-kind counts only, never the values (I-1)."""
    started = rec.begin(
        "shield", "Mask personal numbers", "Aadhaar, phone, consumer, PAN and bank numbers (I-6)"
    )
    report = mask_with_report(question)
    found = {kind.value: n for kind, n in report.counts.items() if n}
    rec.end(
        started,
        ", ".join(f"{n} {kind}" for kind, n in sorted(found.items())) or "nothing to mask",
        items=[
            {"label": "Entity detector", "value": "ran" if report.complete else "down: rules only"}
        ],
    )
    return report.text.value


class TracedShield:
    """Shield's input and output rails, recorded: each rail's mode, outcome and reason code.

    Weave's ``ShieldSafetyGate`` wraps this exactly as it wraps the API's Shield, so the page
    shows what the gate decided from it. Reasons are constant codes, never user text (I-1)."""

    def __init__(self, inner: Shield, rec: Recorder) -> None:
        self.inner, self.rec = inner, rec

    def _end(self, started: tuple[int, float], verdict: Verdict) -> None:
        effect = {
            "block": "Weave refuses (not_permitted)",
            "handover": "Weave sends Shield's message instead of an answer",
        }.get(verdict.outcome.value, "Weave goes on")
        self.rec.end(
            started,
            f"{verdict.outcome.value}: {effect}",
            ok=verdict.outcome.value not in {"block", "handover"},
            items=[
                {
                    "label": f"{r.rail} · {r.mode.value}",
                    "value": f"{r.outcome.value} · {r.reason}"
                    + (f" · {r.latency_ms:.0f} ms" if r.latency_ms else ""),
                }
                for r in verdict.results
            ],
        )

    async def check_input(self, request: InputRequest) -> Verdict:
        started = self.rec.begin(
            "shield", "Check the question", "input rails; only enforced rails can stop the answer"
        )
        verdict = await self.inner.check_input(request)
        self._end(started, verdict)
        return verdict

    def mask_answer(self, text: str, *, permitted: bool = False) -> MaskedText:
        return self.inner.mask_answer(text, permitted=permitted)

    async def check_output(self, request: OutputRequest) -> Verdict:
        started = self.rec.begin(
            "shield", "Check the answer", "output rails; only enforced rails can stop the answer"
        )
        verdict = await self.inner.check_output(request)
        self._end(started, verdict)
        return verdict


def traced_safety(cortex: TracedCortex, catalogue: Any, rec: Recorder) -> ShieldSafetyGate | None:
    """The server's own Shield (``_build_shield``), recorded; ``None`` when no guard is served."""
    engine = _build_shield(cortex, catalogue)  # duck-typed: TracedCortex has VLLMCortex's complete
    started = rec.begin(
        "shield", "Safety rails", "wired by the server when the catalogue serves 'guard'"
    )
    if engine is None:
        rec.end(started, "not wired: no 'guard' alias in the catalogue, so no rails run", ok=False)
        return None
    rec.end(started, "wired: harm rail on the guard model")
    return ShieldSafetyGate(shield=TracedShield(engine, rec))  # TracedShield has Shield's checks


# ------------------------------------------------------------------------------------ Weave


class TracedClassifier:
    def __init__(self, inner: GatewayLaneClassifier, rec: Recorder) -> None:
        self.inner, self.rec = inner, rec

    async def classify(self, query: str) -> LaneDecision:
        started = self.rec.begin(
            "weave", "Decide the lane", "policy question, drafting, small talk or out of scope?"
        )
        decision = await self.inner.classify(query)
        note = {
            Lane.POLICY: "answer only from documents, with verified quotes",
            Lane.DRAFT: "draft from documents",
            Lane.CHIT_CHAT: "small talk: a plain reply, no documents",
            Lane.OUT_OF_SCOPE: "not a utility question: a plain reply, no documents",
        }[decision.lane]
        as_of = f" · as of {decision.as_of}" if decision.as_of else ""
        self.rec.end(started, f"{decision.lane.value}{as_of}: {note}")
        return decision


class TracedRewriter:
    """ADR 0022: a follow-up made to stand on its own before routing and search."""

    def __init__(self, inner: GatewayQueryRewriter, rec: Recorder) -> None:
        self.inner, self.rec = inner, rec

    async def standalone(self, *, query: str, history: Sequence[PriorTurn]) -> str:
        started = self.rec.begin(
            "weave",
            "Rewrite the follow-up",
            f"it may refer back, so make it stand alone from {len(history)} earlier turns",
        )
        rewritten = await self.inner.standalone(query=query, history=history)
        same = " ".join(rewritten.split()) == " ".join(query.split())
        self.rec.end(
            started,
            "kept as typed" if same else "rewritten, masked again (I-6)",
            items=[] if same else [{"label": "Searches for", "value": _snip(rewritten)}],
        )
        return rewritten

    async def reword(self, *, query: str) -> str:
        """#488: a weak first search is tried once more in the documents' own words."""
        started = self.rec.begin(
            "weave",
            "Reword a weak search",
            "nothing relevant was found, so search once more in the documents' words",
        )
        reworded = await self.inner.reword(query=query)
        same = " ".join(reworded.split()) == " ".join(query.split())
        self.rec.end(
            started,
            "kept as typed" if same else "reworded, masked again (I-6)",
            items=[] if same else [{"label": "Searches for", "value": _snip(reworded)}],
        )
        return reworded


class TracedGeneral:
    """ADR 0021: small talk and off-topic questions get a plain reply, with no documents."""

    def __init__(self, inner: GatewayGeneralResponder, rec: Recorder) -> None:
        self.inner, self.rec = inner, rec

    def stream(self, *, query: str, history: Sequence[PriorTurn] = ()) -> AsyncIterator[GenToken]:
        return self._recorded(self.inner.stream(query=query, history=history), len(history))

    async def _recorded(
        self, tokens: AsyncIterator[GenToken], turns: int
    ) -> AsyncIterator[GenToken]:
        earlier = f", with {turns} earlier turns" if turns else ""
        started = self.rec.begin(
            "weave",
            "Reply without documents",
            f"no sources and no citations, so nothing to verify{earlier}; "
            "held until Shield checks it",
        )
        parts: list[str] = []
        async for token in tokens:
            if token.kind == "text":
                parts.append(token.delta)
            else:  # "done": Weave stops reading here, so close the step first
                self.rec.end(started, f"{len(''.join(parts))} characters")
            yield token


class TracedRetriever:
    def __init__(self, inner: VaultRetriever, rec: Recorder, threshold: float) -> None:
        self.inner, self.rec, self.threshold = inner, rec, threshold

    async def retrieve(self, **kwargs: Any) -> Sequence[EvidenceChunk]:
        started = self.rec.begin(
            "weave", "Gather evidence", "embed → search Vault → rerank → keep the best 6"
        )
        evidence = await self.inner.retrieve(**kwargs)
        best = max((e.score or 0.0 for e in evidence), default=0.0)
        enough = best >= self.threshold
        self.rec.end(
            started,
            f"{len(evidence)} passages; best {best:.2f} "
            f"{'≥' if enough else '<'} {self.threshold} needed to answer",
            ok=enough,
            items=[
                {"label": f"S{i} · {e.score or 0:.2f}", "value": f"{e.title}: {_snip(e.text)}"}
                for i, e in enumerate(evidence, 1)
            ],
        )
        return evidence


class TracedGenerator:
    def __init__(self, inner: GatewayGenerator, rec: Recorder) -> None:
        self.inner, self.rec = inner, rec
        self.attempt = 0

    def stream(self, **kwargs: Any) -> AsyncIterator[GenToken]:
        self.attempt += 1
        hint = kwargs.get("regenerate_hint")
        detail = "the model may quote only sources S1..Sn, as JSON"
        if hint:
            detail = f"retry after '{hint}': {detail}"
        return self._recorded(self.inner.stream(**kwargs), detail)

    async def _recorded(
        self, tokens: AsyncIterator[GenToken], detail: str
    ) -> AsyncIterator[GenToken]:
        started = self.rec.begin("weave", f"Write the answer (attempt {self.attempt})", detail)
        raw: list[str] = []
        async for token in tokens:
            if token.kind == "text":
                raw.append(token.delta)
            else:  # "done": Weave stops reading here, so close the step first
                self._finish(started, "".join(raw))
            yield token

    def _finish(self, started: tuple[int, float], text: str) -> None:
        try:
            pretty = json.dumps(json.loads(text), indent=1, ensure_ascii=False)
        except ValueError:
            pretty = text
        self.rec.end(started, f"{len(text)} characters of JSON from the model", raw=pretty)

    async def parse(self, buffer: str) -> ModelOutput:
        started = self.rec.begin(
            "weave", "Check the reply's shape", "strict schema: answered or refused"
        )
        try:
            output = await self.inner.parse(buffer)
        except ValueError as error:
            self.rec.end(started, f"invalid: {type(error).__name__} → regenerate", ok=False)
            raise
        verdict = output.verdict
        self.rec.end(started, f"kind={verdict.kind}", ok=True)
        return output


class TracedVerifier:
    def __init__(self, inner: WeaveQuoteVerifier, rec: Recorder) -> None:
        self.inner, self.rec = inner, rec

    async def verify(
        self, citations: Sequence[Citation], evidence: Sequence[EvidenceChunk]
    ) -> VerificationResult:
        started = self.rec.begin(
            "weave",
            "Verify every quote",
            "each quote must appear word for word in its source (I-4)",
        )
        result = await self.inner.verify(citations, evidence)
        bad = set(result.invalid_refs)
        self.rec.end(
            started,
            "all quotes found in their sources" if result.ok else f"failed: {result.reason}",
            ok=result.ok,
            items=[
                {"label": f"[{c.ref}] {'✗' if c.ref in bad else '✓'}", "value": _snip(c.quote)}
                for c in citations
            ],
        )
        return result


# ------------------------------------------------------------------------------------- run


def prior(history: Sequence[Mapping[str, str]]) -> tuple[PriorTurn, ...]:
    """The chat so far as the API builds it: masked (I-6), answers without [N] markers, newest
    ``HISTORY_LIMIT`` kept, in user/assistant pairs. The console checks the shape."""
    turns = [
        PriorTurn(
            turn["role"],
            mask(
                _CITE_MARK.sub("", turn["text"]) if turn["role"] == "assistant" else turn["text"]
            ).value,
        )
        for turn in history
    ]
    keep = HISTORY_LIMIT // 2 * 2
    return tuple(turns[-keep:])


async def trace(question: str, emit: Emit, history: Sequence[Mapping[str, str]] = ()) -> None:
    """Answer one question as the dev user and emit every step. ``history`` is the chat so far,
    oldest first, for a follow-up; empty for a new chat."""
    dev_chat.local_cortex()
    rec = Recorder(emit)
    principal = Principal(
        user_id=dev_chat.USER, org_id=dev_chat.ORG_ID, groups=frozenset(dev_chat.GROUPS.split(","))
    )
    started = rec.begin("keystone", "Who is asking", "dev stand-in for Keystone's verified session")
    turns = prior(history)
    chat = f" · follow-up after {len(turns)} turns" if turns else " · new chat"
    rec.end(started, f"{principal.user_id} · groups {', '.join(sorted(principal.groups))}{chat}")

    engine = create_engine(dev_chat.db_url(dev_chat.API_LOGIN, dev_chat.secret("db-api-password")))
    catalogue = load_catalogue(dev_chat.ROOT / "deploy/cortex/catalogue.yaml")
    cortex = dev_chat.dev_cortex(catalogue)
    traced_engine(catalogue, rec)
    key = secrets.token_bytes(32)
    policy = TracedPolicy(DevLimits())
    sink = TracedSink(create_gateway_request_repository(engine, principal.org_id))
    gateway = TracedGateway(
        Gateway(GatewayConfig(hmac_key=key), model=cortex, policy=policy, sink=sink),
        rec,
        policy,
        sink,
    )
    traced = TracedCortex(cortex, rec)
    query = traced_mask(question, rec)  # the API masks before Weave sees anything (I-6)
    safety = traced_safety(traced, catalogue, rec)
    request = ChatAnswerRequest(
        message_id=uuid.uuid4(),
        chat_id=uuid.uuid4(),
        thread_id=uuid.uuid4(),
        query=query,
        user_hash=hmac.new(key, principal.user_id.encode(), hashlib.sha256).digest(),
        groups=principal.groups,
        history=turns,
    )
    usage = UsageTracker()  # one tracker for the whole request, as ChatServices.ports_for
    ports = WeavePorts(
        classifier=TracedClassifier(GatewayLaneClassifier(gateway, principal, usage=usage), rec),
        retriever=TracedRetriever(
            VaultRetriever(
                TracedRetrieval(create_retrieval(engine), rec),
                traced,
                traced,
                TracedSources(ManifestSources(dev_chat.RUNTIME / "sources.json")),
                org_id=principal.org_id,
            ),
            rec,
            request.sufficiency_threshold,
        ),
        generator=TracedGenerator(GatewayGenerator(gateway, principal, usage=usage), rec),
        verifier=TracedVerifier(WeaveQuoteVerifier(), rec),
        clock=UtcClock(),
        # The trace is a dev panel with no audit database behind it: answers are not recorded.
        audit=NoopAuditSink(),
        safety=safety,
        general=TracedGeneral(GatewayGeneralResponder(gateway, principal, usage=usage), rec),
        rewriter=TracedRewriter(GatewayQueryRewriter(gateway, principal, usage=usage), rec),
        usage=usage,
    )
    try:
        async for event in run_chat_answer(request=request, ports=ports):
            emit({"t": "event", "event": json.loads(event.model_dump_json(exclude_none=True))})
    finally:
        await cortex.aclose()
        await engine.dispose()
