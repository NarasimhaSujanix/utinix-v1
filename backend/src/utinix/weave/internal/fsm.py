"""Async orchestrator FSM for CH-32 grounded answers.

One top-level ``run_chat_answer`` async generator emits a stream of
``WeaveEvent``s. Text and citations are **buffered** during generation
and only emitted after ``QuoteVerifier.verify`` passes (invariant I-4:
unverified text never reaches the wire, no "render then retract").

State flow:

    START → CLASSIFY → (out_of_scope? REFUSE out_of_scope)
         → RETRIEVE  → (empty?        REFUSE not_found)
         → SUFFICIENCY → (no score or below? REFUSE not_found)
         → GENERATE (buffer tokens) → PARSE
             ↳ Refused                 → FINAL refused with its type
             ↳ Answered + verify.ok    → emit text + citations → FINAL answered
             ↳ Answered + verify.fail  → discard buffer → one REGENERATE
                                           second fail → FINAL refused not_found
         on a port exception (`PortFailure`) at any point → `error` event,
             then FINAL refused (not_found for retrieval, not_permitted
             elsewhere).
         on `CancelledError` → re-raise at once. `api.chat` emits
             `message.stopped{user}` to its client; the FSM does not,
             because yielding here would swallow the cancel.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator, Sequence

from pydantic import ValidationError

from utinix.weave.api import (
    Answered,
    ChatAnswerRequest,
    Citation,
    EvidenceChunk,
    GateVerdict,
    Lane,
    LaneDecision,
    RefusalType,
    Refused,
    WeavePorts,
)
from utinix.weave.internal.events import EventEmitter, WeaveEvent
from utinix.weave.internal.followup import refers_back
from utinix.weave.internal.language import detect_language
from utinix.weave.internal.verification import fold_char, normalize_for_verify
from utinix.weave.ports import GatewayFailure, PortFailure

# POL-KN-04: top rerank score below this → not_found, no generation.
DEFAULT_SUFFICIENCY_THRESHOLD = 0.45

OUT_OF_SCOPE_LANES: frozenset[Lane] = frozenset({Lane.OUT_OF_SCOPE, Lane.CHIT_CHAT})

_MAX_ATTEMPTS = 2


async def run_chat_answer(  # noqa: PLR0911, PLR0912, PLR0915 - state transitions are the module
    *, request: ChatAnswerRequest, ports: WeavePorts
) -> AsyncIterator[WeaveEvent]:
    """Run one CH-32 answer and stream its events.

    The generator contract: the first yielded event is always
    ``message.started``; the last is always one of ``message.completed``
    (answered or refused). ``text.delta`` and ``citation`` events sit
    **after** verify; they never appear on a failed attempt. The FSM
    never emits ``message.stopped`` itself: on ``CancelledError`` it
    re-raises at once so the caller's cancellation semantics stand.
    """
    emitter = EventEmitter(message_id=request.message_id, clock=ports.clock)
    try:
        await ports.audit.record_started(
            chat_id=request.chat_id,
            message_id=request.message_id,
            actor_hmac=request.actor_hmac,
        )
        yield emitter.started(model_alias=request.model_alias, assistant_id=request.assistant_id)

        try:
            # A follow-up is made standalone first, so routing and retrieval see what it asks
            # about (ADR 0022); the general reply and the Generator also get the chat so far.
            query = await _standalone_query(request=request, ports=ports)
            lane, as_of = await _resolve_lane(request=request, ports=ports, query=query)

            # Shield's input rails (ADR 0020): hidden text, injection, abuse, harm. The gate
            # resolves SHADOW vs ENFORCE from policy; a block here never calls the model.
            prompt_gate = await _check_prompt(request=request, ports=ports)
            if prompt_gate.outcome != "allow":
                async for event in _stopped_by_shield(request, ports, emitter, prompt_gate):
                    yield event
                return

            if lane in OUT_OF_SCOPE_LANES and ports.general is not None:
                # General chat (ADR 0021): a plain reply, no sources, so nothing to verify.
                # The reply is buffered until Shield's output rails pass (I-4: unverified text
                # never reaches the wire; here "verified" means the harm rail is content).
                reply: list[str] = []
                async for tok in ports.general.stream(query=request.query, history=request.history):
                    if tok.kind == "done":
                        break
                    if tok.kind == "text" and tok.delta:
                        reply.append(tok.delta)
                if reply:
                    response_gate = await _check_response(
                        request=request, ports=ports, answer="".join(reply)
                    )
                    if response_gate.outcome != "allow":
                        async for event in _stopped_by_shield(
                            request, ports, emitter, response_gate
                        ):
                            yield event
                        return
                    if response_gate.text is not None:  # Shield's masked text (REDACT)
                        yield emitter.text_delta(response_gate.text)
                    else:
                        for part in reply:
                            yield emitter.text_delta(part)
                    await ports.audit.record_answered(
                        chat_id=request.chat_id,
                        message_id=request.message_id,
                        actor_hmac=request.actor_hmac,
                        quote_count=0,
                        output_tokens=ports.usage.output_tokens,
                    )
                    yield emitter.message_completed(
                        outcome="answered",
                        refusal_type=None,
                        usage=ports.usage.totals,
                    )
                    return

            if lane in OUT_OF_SCOPE_LANES:
                await _record_refused(request, ports, RefusalType.OUT_OF_SCOPE)
                yield emitter.message_completed(
                    outcome="refused",
                    refusal_type=RefusalType.OUT_OF_SCOPE,
                    usage=ports.usage.totals,
                )
                return

            evidence = tuple(
                await ports.retriever.retrieve(
                    query=query,
                    lane=lane,
                    as_of=as_of,
                    user_hash=request.user_hash,
                    groups=request.groups,
                    collections=request.collections,
                )
            )
            if not evidence:
                await _record_refused(request, ports, RefusalType.NOT_FOUND)
                yield emitter.message_completed(
                    outcome="refused",
                    refusal_type=RefusalType.NOT_FOUND,
                    usage=ports.usage.totals,
                )
                return

            if not _retrieval_is_sufficient(evidence, request.sufficiency_threshold):
                await _record_refused(request, ports, RefusalType.NOT_FOUND)
                yield emitter.message_completed(
                    outcome="refused",
                    refusal_type=RefusalType.NOT_FOUND,
                    usage=ports.usage.totals,
                )
                return

            regenerate_hint: str | None = None
            for _attempt in range(_MAX_ATTEMPTS):
                text_buf: list[str] = []
                async for tok in ports.generator.stream(
                    query=query,
                    evidence=evidence,
                    lane=lane,
                    as_of=as_of,
                    mode="chat",
                    regenerate_hint=regenerate_hint,
                    history=request.history,
                ):
                    if tok.kind == "text":
                        text_buf.append(tok.delta)
                    elif tok.kind == "done":
                        break
                    # citation_hint tokens are ignored: citations come
                    # from the verified Answered.quotes after parse.

                try:
                    output = await ports.generator.parse("".join(text_buf))
                except ValidationError:
                    regenerate_hint = "parse_failed"
                    continue

                verdict = output.verdict

                if isinstance(verdict, Refused):
                    refusal = RefusalType(verdict.refusal_type)
                    await _record_refused(request, ports, refusal)
                    yield emitter.message_completed(
                        outcome="refused",
                        refusal_type=refusal,
                        usage=None,
                    )
                    return

                # #76: the schema's ``language`` const already rejects a mismatching code.
                # This guards the answer body's script: a model that declared "en" and wrote
                # the body in Hindi (or vice versa) regenerates once with a specific hint.
                question_language = detect_language(request.query)
                if detect_language(verdict.answer) != question_language:
                    regenerate_hint = "language_body_mismatch"
                    continue

                resolved = _citations_from(verdict)
                if resolved is None:
                    # A body marker with no quote behind it, or duplicate refs: a failed
                    # verify, never a footnote without a source (I-4).
                    regenerate_hint = "refs_quotes_mismatch"
                    continue
                citations, answer_text = resolved

                verify_result = await ports.verifier.verify(citations, evidence)
                if not verify_result.ok:
                    # #77: a quote that failed verification but is not cited in the answer
                    # body is a dangling extra the model attached. Drop it and keep going,
                    # instead of refusing the whole answer. Only quotes the body cites with
                    # ``[n]`` affect whether the answer is grounded.
                    body_refs = {int(m) for m in _MARKER_RE.findall(answer_text)}
                    invalid_refs = frozenset(verify_result.invalid_refs or ())
                    bad_cited = body_refs & invalid_refs
                    if bad_cited:
                        regenerate_hint = f"verify_failed:{sorted(bad_cited)}"
                        continue
                    kept = tuple(c for c in citations if c.ref not in invalid_refs)
                    if not kept:
                        regenerate_hint = "verify_failed"
                        continue
                    citations = kept

                # verify.ok: resolve every cited chunk first, so nothing reaches the wire
                # unless all of it can (text, then one citation each, then completed).
                evidence_by_id = {c.chunk_id: c for c in evidence}
                cited = [(c, evidence_by_id.get(c.chunk_id)) for c in citations]
                if any(chunk is None for _, chunk in cited):
                    # verify.ok promised each chunk_id exists; a verifier bug lands here.
                    regenerate_hint = "verifier_bug"
                    continue

                # Shield's output rails (ADR 0020): harm, format, grounding. Called after
                # citation verify so the answer is already grounded; a block here replaces
                # the completed event with a typed refusal (I-4: no text has been emitted).
                # ``answer_text`` is the renumbered body (#369) — what the user will see, so
                # that is what the gate judges, not the model's original ``verdict.answer``.
                response_gate = await _check_response(
                    request=request, ports=ports, answer=answer_text
                )
                if response_gate.outcome != "allow":
                    async for event in _stopped_by_shield(request, ports, emitter, response_gate):
                        yield event
                    return

                # Shield's text when it changed the answer (masked numbers, a notice: REDACT).
                shown = response_gate.text if response_gate.text is not None else answer_text
                if shown:
                    yield emitter.text_delta(shown)
                for citation, chunk in cited:
                    if chunk is None:  # narrowed above; keeps the type checker honest
                        continue
                    yield emitter.citation(
                        ref=citation.ref,
                        document_version_id=chunk.document_version_id,
                        clause_id=chunk.clause_id,
                        title=chunk.title,
                        page=chunk.page,
                        quote=_shown_quote(ports, original_span(chunk.text, citation.quote)),
                        chunk_id=chunk.chunk_id,
                    )
                await ports.audit.record_answered(
                    chat_id=request.chat_id,
                    message_id=request.message_id,
                    actor_hmac=request.actor_hmac,
                    quote_count=len(citations),
                    output_tokens=ports.usage.output_tokens,
                )
                yield emitter.message_completed(
                    outcome="answered",
                    refusal_type=None,
                    usage=ports.usage.totals,
                )
                return

            # Both attempts failed verify / parse.
            await _record_refused(request, ports, RefusalType.NOT_FOUND)
            yield emitter.message_completed(
                outcome="refused",
                refusal_type=RefusalType.NOT_FOUND,
                usage=ports.usage.totals,
            )
        except Exception as exc:
            # A Weave PortFailure, or a Conduit error recognised by shape (ADR 0012):
            # one error event, then completed{refused}. Anything else is a bug: re-raise.
            if isinstance(exc, PortFailure):
                refusal: RefusalType | None = exc.refusal_type
            elif isinstance(exc, GatewayFailure):
                refusal = None  # the gateway was busy or down; the error code says which
            else:
                raise
            if refusal is not None:
                await _record_refused(request, ports, refusal)
            yield emitter.error(code=exc.code, retry_after_s=exc.retry_after_s)
            yield emitter.message_completed(
                outcome="refused", refusal_type=refusal, usage=ports.usage.totals
            )
    except asyncio.CancelledError:
        # Do NOT yield here: a yield turns the cancel into a value and the
        # caller may never send another __anext__. api.chat is responsible
        # for emitting message.stopped{user} to the SSE client.
        raise


async def _record_refused(
    request: ChatAnswerRequest, ports: WeavePorts, refusal_type: RefusalType
) -> None:
    """Ship one ``refused`` audit row.

    Factored out because every refusal path (out-of-scope, no evidence,
    sufficiency fail, model refusal, two verify fails, port failure) ends
    with this call followed by a ``message.completed`` yield.
    """
    await ports.audit.record_refused(
        chat_id=request.chat_id,
        message_id=request.message_id,
        actor_hmac=request.actor_hmac,
        refusal_type=refusal_type,
    )


async def _stopped_by_shield(
    request: ChatAnswerRequest, ports: WeavePorts, emitter: EventEmitter, gate: GateVerdict
) -> AsyncIterator[WeaveEvent]:
    """End the message on a Shield verdict that is not ``allow``; no answer text is sent.

    ``handover`` (self-harm, ADR 0020; #419): Shield's own message, the Tele-MANAS helpline,
    goes as a ``guard`` notice and the message completes without a refusal label, so a person
    in distress is not told "refused". Weave owns no helpline text, so a handover without a
    message fails closed like a ``block``: refused, ``not_permitted``.
    """
    if gate.outcome == "handover" and gate.refusal:
        yield emitter.notice(kind="guard", text=gate.refusal)
        await ports.audit.record_answered(
            chat_id=request.chat_id,
            message_id=request.message_id,
            actor_hmac=request.actor_hmac,
            quote_count=0,
            output_tokens=ports.usage.output_tokens,
        )
        yield emitter.message_completed(
            outcome="answered", refusal_type=None, usage=ports.usage.totals
        )
        return
    await _record_refused(request, ports, RefusalType.NOT_PERMITTED)
    yield emitter.message_completed(
        outcome="refused", refusal_type=RefusalType.NOT_PERMITTED, usage=ports.usage.totals
    )


def _shown_quote(ports: WeavePorts, quote: str) -> str:
    """A quote as the user may see it: masked like the answer when Shield is wired."""
    return ports.safety.mask_quote(quote) if ports.safety is not None else quote


async def _check_prompt(*, request: ChatAnswerRequest, ports: WeavePorts) -> GateVerdict:
    """Run Shield's input rails on the question; ``allow`` when no gate is wired."""
    if ports.safety is None:
        return GateVerdict(outcome="allow")
    return await ports.safety.check_prompt(
        query=request.query,
        request_id=str(request.message_id),
        assistant_id=request.assistant_id or "",
    )


async def _check_response(
    *, request: ChatAnswerRequest, ports: WeavePorts, answer: str
) -> GateVerdict:
    """Run Shield's output rails on the answer; ``allow`` when no gate is wired."""
    if ports.safety is None:
        return GateVerdict(outcome="allow")
    return await ports.safety.check_response(
        question=request.query,
        answer=answer,
        request_id=str(request.message_id),
        assistant_id=request.assistant_id or "",
    )


async def _standalone_query(*, request: ChatAnswerRequest, ports: WeavePorts) -> str:
    """The question as it stands alone: rewritten only when the chat has earlier turns and the
    message may refer back to them (#308). A question that names its own subject goes as typed:
    unrelated history must never reshape what is searched."""
    if not request.history or ports.rewriter is None or not refers_back(request.query):
        return request.query
    rewritten = " ".join(
        (await ports.rewriter.standalone(query=request.query, history=request.history)).split()
    )
    earlier = {" ".join(t.text.split()).casefold() for t in request.history if t.role == "user"}
    if not rewritten or rewritten.casefold() in earlier:
        # "What was my first question?" rewritten into that question: it asks about the chat,
        # which the general reply answers from the history, so it goes as typed.
        return request.query
    return rewritten


async def _resolve_lane(
    *, request: ChatAnswerRequest, ports: WeavePorts, query: str
) -> tuple[Lane, str | None]:
    """Return (lane, as_of). ``lane_override`` wins; else the classifier decides."""
    if request.lane_override is not None:
        return request.lane_override, request.as_of_override
    decision: LaneDecision = await ports.classifier.classify(query)
    as_of = request.as_of_override if request.as_of_override is not None else decision.as_of
    return decision.lane, as_of


def _retrieval_is_sufficient(evidence: Sequence[EvidenceChunk], threshold: float) -> bool:
    """Fail-closed POL-KN-04 gate.

    Insufficient (returns ``False``) when any chunk's rerank ``score`` is
    missing or every present score is below the threshold. Lens is
    required to attach a score in production; a missing score is a
    retrieval bug that must not slip past the gate.
    """
    if not evidence:
        return False
    scores = [chunk.score for chunk in evidence]
    if any(s is None for s in scores):
        return False
    return max(s for s in scores if s is not None) >= threshold


_MARKER_RE = re.compile(r"\[(\d+)\]")


def _citations_from(verdict: Answered) -> tuple[tuple[Citation, ...], str] | None:
    """Build Citations and the answer with its ``[n]`` markers renumbered to ``1..n``.

    Returns ``(citations, answer)`` or ``None`` when the verdict would ship a footnote with no
    source behind it (#78, I-4); the FSM treats ``None`` as a failed verify and regenerates.

    ``refs[i]`` is the citation number of ``quotes[i]`` (the prompt says so). The rules:

    - refs are unique: ``[1, 1]`` would collapse two different quotes under one footnote.
    - every ``[n]`` marker in ``verdict.answer`` is a ref that has a quote. A ref with no quote
      (more refs than quotes) is dropped when the body never cites it, and forces a regenerate
      when it does: that footnote would have no source.
    - a quote the model left without a ref is kept as a further source, numbered after the
      paired ones. The model often lists every supporting quote but cites only the first; on
      Spark A that refused EX-01 as not_found twice over, since the retry repeats the reply.
      Every quote is still verified before anything reaches the wire.

    The model also numbers refs by source label (``[2], [3]``) rather than ``1..n``, so the
    paired refs are renumbered to ``1..n`` in quote order and the body's markers rewritten.
    """
    refs, quotes = verdict.refs, verdict.quotes
    if len(set(refs)) != len(refs):
        return None
    paired = refs[: len(quotes)]
    markers_in_text = {int(m) for m in _MARKER_RE.findall(verdict.answer)}
    if not markers_in_text.issubset(set(paired)):
        return None
    remap = {old: new for new, old in enumerate(paired, start=1)}
    answer = _MARKER_RE.sub(lambda m: f"[{remap[int(m.group(1))]}]", verdict.answer)
    citations = tuple(
        Citation(ref=new, chunk_id=quote.chunk_id, quote=quote.text)
        for new, quote in enumerate(quotes, start=1)
    )
    return citations, answer


def original_span(chunk_text: str, quote: str) -> str:
    """Return the span of ``chunk_text`` whose normalisation contains the normalised ``quote``.

    The contract says ``citation.quote`` is the exact span of the cited chunk, so a viewer
    can highlight it by direct match. One linear pass maps each character of the normalised
    chunk back to its index in ``chunk_text``: a character that `normalize_for_verify`
    strips (markdown, ZWJ/ZWNJ, soft hyphen) is skipped; a character that decomposes under
    NFKC (``ﬁ`` → ``fi``) counts as several, all pointing at the original. The model's
    quote is returned when no span matches, so a verifier-approved citation whose span
    this function cannot locate still ships a visible footnote (#77).
    """
    target = normalize_for_verify(quote)
    if not target:
        return quote
    chars: list[str] = []
    index: list[int] = []
    for i, ch in enumerate(chunk_text):
        if ch.isspace():
            if chars and chars[-1] != " ":
                chars.append(" ")
                index.append(i)
            continue
        folded = fold_char(ch)
        if not folded:  # ZWJ, soft hyphen, markdown emphasis character
            continue
        for sub in folded.casefold():
            chars.append(sub)
            index.append(i)
    normalised = "".join(chars)
    start = normalised.find(target)
    end = start + len(target) - 1
    if start < 0 or end >= len(index):
        return quote
    return chunk_text[index[start] : index[end] + 1]
