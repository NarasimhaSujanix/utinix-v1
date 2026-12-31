"""Async orchestrator FSM for CH-32 grounded answers.

One top-level ``run_chat_answer`` async generator emits a stream of
``WeaveEvent``s. Text and citations are **buffered** during generation
and only emitted after ``QuoteVerifier.verify`` passes (invariant I-4:
unverified text never reaches the wire, no "render then retract").

State flow:

    START → CLASSIFY → (out_of_scope? policy guard; then, for out_of_scope
                         or chit_chat, the chat's ready files if
                         ``ports.user_files`` has any; else general chat
                         or REFUSE out_of_scope. chit_chat the file does
                         not answer goes to general chat, never a refusal)
         → RETRIEVE  → SUFFICIENCY (no score or below? one reworded search)
             ↳ still empty or below: policy or draft in a chat with a ready
               file answers from that file only (cited as the user's file,
               with the notice, ADR 0035 amendment of 30 Dec); else REFUSE
               not_found. Skipped for the user's files, which the verifier
               alone judges.
         → GENERATE (buffer tokens) → PARSE
             ↳ Refused                 → FINAL refused with its type
             ↳ Answered + verify.ok    → emit text + citations → FINAL answered
             ↳ Answered + verify.fail  → discard buffer → one REGENERATE
                                           second fail → FINAL refused not_found
         Evidence is kept per lane (``_search``): a file the user attached
             never backs a policy answer (I-4, ADR 0035); a question answered
             from one cites it as the user's file, with a notice.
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
from collections.abc import AsyncIterator, Iterable, Sequence

from pydantic import ValidationError

from utinix.pulse import METRICS
from utinix.weave.api import (
    AnswerBlock,
    Answered,
    ChatAnswerRequest,
    Citation,
    EvidenceChunk,
    GateVerdict,
    Lane,
    LaneDecision,
    ListBlock,
    PriorTurn,
    RefusalType,
    Refused,
    TableBlock,
    WeavePorts,
    blocks_text,
)
from utinix.weave.internal.blocks import blocks_markdown, text_blocks, without_placeholders
from utinix.weave.internal.events import EventEmitter, WeaveEvent
from utinix.weave.internal.followup import refers_back
from utinix.weave.internal.language import detect_language
from utinix.weave.internal.verification import (
    fold_char,
    normalize_for_verify,
    repair_elided_citations,
)
from utinix.weave.ports import GatewayFailure, PortFailure

# POL-KN-04: top rerank score below this → not_found, no generation.
DEFAULT_SUFFICIENCY_THRESHOLD = 0.45

OUT_OF_SCOPE_LANES: frozenset[Lane] = frozenset({Lane.OUT_OF_SCOPE, Lane.CHIT_CHAT})
# Lanes whose question, when the utility's documents have nothing sufficient, is answered from
# the chat's ready file instead of refused (ADR 0035, amendment of 30 Dec). The file is never
# policy evidence: the answer cites it only as the user's file, with the notice.
FILE_FALLBACK_LANES: frozenset[Lane] = frozenset({Lane.POLICY, Lane.DRAFT})

# Shown before an answer that quotes a file the user attached (ADR 0035): it is their file,
# not the utility's document, whatever the file claims to be.
USER_FILE_ONLY_NOTICE = (
    "This answer comes only from a file you attached to this chat, not from the utility's "
    "documents."
)
USER_FILE_PART_NOTICE = (
    "Part of this answer comes from a file you attached to this chat, not from the utility's "
    "documents."
)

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

            # I-4 fail-closed guard (#510 item 4): a utility question the classifier
            # mis-routed to OUT_OF_SCOPE would be answered by general chat with no
            # citations, which can leak a utility rule or formula (EX-14, EX-24, EX-33).
            # If a policy retrieval finds evidence above the sufficiency threshold, take
            # over as the grounded lane — verify-or-refuse keeps I-4 safe. CHIT_CHAT is
            # excluded: greetings do not retrieve.
            evidence_from_guard: tuple[EvidenceChunk, ...] | None = None
            if lane == Lane.OUT_OF_SCOPE:
                trial = await _search(
                    request=request, ports=ports, query=query, lane=Lane.POLICY, as_of=as_of
                )
                if _retrieval_is_sufficient(trial, request.sufficiency_threshold):
                    # #512 / #657: pin how often the guard actually promotes, so a classifier
                    # regression or a prompt change that pushes questions into OUT_OF_SCOPE is
                    # visible without reading content — labels are lane enums only (I-1).
                    METRICS.lane_promoted_hit(Lane.OUT_OF_SCOPE.value, Lane.POLICY.value)
                    lane = Lane.POLICY
                    evidence_from_guard = trial
            # The Lens file flow (ADR 0035): in a chat with a ready file, a general or
            # small-talk question ("summarise this", "explain") is about that file. It is
            # answered from the file only, with verified quotes cited as the user's file, never
            # as the utility's rule (I-4). No score threshold: "explain this" ranks low against
            # any passage, and the quote verifier still decides. Policy never gets here.
            if (
                lane in OUT_OF_SCOPE_LANES
                and evidence_from_guard is None
                and ports.user_files is not None
            ):
                found = await ports.user_files.evidence(query=query)
                mine = tuple(chunk for chunk in found if chunk.source == "user_file")
                if mine:
                    evidence_from_guard = mine
            from_user_files = lane in OUT_OF_SCOPE_LANES and evidence_from_guard is not None

            if lane in OUT_OF_SCOPE_LANES and not from_user_files and ports.general is not None:
                replied = False
                async for event in _general_chat(request, ports, emitter):
                    replied = True
                    yield event
                if replied:
                    return

            # Small talk ("thanks") in a chat with a ready file is tried against the file first;
            # if that ends in a refusal, general chat replies as it would without the file.
            small_talk_fallback = (
                lane == Lane.CHIT_CHAT and from_user_files and ports.general is not None
            )

            if lane in OUT_OF_SCOPE_LANES and not from_user_files:
                await _record_refused(request, ports, RefusalType.OUT_OF_SCOPE)
                yield emitter.message_completed(
                    outcome="refused",
                    refusal_type=RefusalType.OUT_OF_SCOPE,
                    usage=ports.usage.totals,
                )
                return

            evidence = evidence_from_guard or await _search(
                request=request, ports=ports, query=query, lane=lane, as_of=as_of
            )
            if (
                evidence
                and not from_user_files
                and not _retrieval_is_sufficient(evidence, request.sufficiency_threshold)
            ):
                # The question may use other words than the documents ("documents needed" for
                # "a complete application has"): search once more in their words. The gate and
                # verify are unchanged; the answer is still to the question as asked.
                evidence = await _reworded_search(
                    request=request, ports=ports, query=query, lane=lane, as_of=as_of,
                    first=evidence,
                )  # fmt: skip
            # Generated with the file-only prompt when the answer comes from the chat's file
            # after the utility's documents had nothing (a POLICY or DRAFT follow-up).
            answer_lane = lane
            if not from_user_files and not _retrieval_is_sufficient(
                evidence, request.sufficiency_threshold
            ):
                # ADR 0035, amendment of 30 Dec: a follow-up about the chat's file ("what rating
                # does it ask for?") reads like a utility rule, and the utility's documents have
                # nothing on it. Before refusing, answer from the chat's ready file only: cited
                # as the user's file with the notice, never as the utility's rule; the quote
                # verifier still decides (I-4). Without a ready file this refuses as before.
                mine = await _user_file_fallback(ports=ports, query=query, lane=lane)
                if mine:
                    evidence, from_user_files, answer_lane = mine, True, Lane.OUT_OF_SCOPE
            if not from_user_files and not _retrieval_is_sufficient(
                evidence, request.sufficiency_threshold
            ):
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
                    lane=answer_lane,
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
                if isinstance(verdict, Answered) and verdict.blocks:
                    # ADR 0026: every check below reads one body, so the blocks are joined
                    # in reading order and held to I-4 exactly like a string answer. The
                    # schema makes the model send ``answer`` too, but the user is shown the
                    # blocks: checking the string let a table cell's [2] through with its
                    # quote dropped as an unused extra (Spark A, 24 Dec, e2).
                    verdict = verdict.model_copy(update={"answer": blocks_text(verdict.blocks)})

                if isinstance(verdict, Refused):
                    retry = _second_look(verdict.reason, evidence)
                    if retry is not None and regenerate_hint not in _SECOND_LOOK_HINTS:
                        # The model refused while quoting the answer ("they only state it
                        # must be taken 'Within 6 months of the birth'"), or with sources the
                        # reranker found plainly relevant. One more attempt, told so; a second
                        # refusal stands.
                        regenerate_hint = retry
                        continue
                    if small_talk_fallback:
                        break  # general chat replies below, as without the file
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

                verdict = _without_unbacked_claims(verdict, evidence)
                resolved = _citations_from(verdict, evidence)
                if resolved is None:
                    # A body marker with no quote behind it, or duplicate refs: a failed
                    # verify, never a footnote without a source (I-4).
                    regenerate_hint = "refs_quotes_mismatch"
                    continue
                citations, answer_text, remap = resolved
                # #418: repair quotes the model shortened with ``...`` by splicing them back
                # to the chunk's own span. The replacement is word for word from the source,
                # so I-4 still holds; a quote whose fragments are out of order or missing is
                # passed through unchanged for the verifier to refuse.
                citations = repair_elided_citations(citations, evidence)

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
                # Blocks go out only when Shield changed nothing beyond masking, which each
                # block field gets on its own below; a notice or redaction ships as plain text.
                rich = verdict.blocks is not None and (
                    response_gate.text is None
                    or response_gate.text == _shown_quote(ports, answer_text)
                )
                if rich:
                    # The steps trace under the answer (#488 step 3): what Weave did, as the
                    # two tool calls the chat's "Worked" disclosure lists. Labels carry counts
                    # only, never content (I-1).
                    for call_id, tool, label in (
                        ("search", "search_documents", f"Searched {len(evidence)} passages"),
                        ("verify", "verify_quotes", f"Checked {len(citations)} quotes"),
                    ):
                        yield emitter.tool_started(call_id=call_id, tool=tool, label=label)
                        yield emitter.tool_finished(call_id=call_id, status="ok")
                notice = _user_file_notice(chunk for _, chunk in cited)
                if notice is not None:
                    # Said before the answer, in every format: a quote from the user's own
                    # file must never read as the utility's document (I-4, ADR 0035).
                    yield emitter.notice(kind="info", text=notice)
                if rich and verdict.blocks is not None:
                    # Blocks first, so the chat never shows the text before them; the text is
                    # their markdown, which the store keeps and reads back for a reopened chat.
                    body = _shown_blocks(verdict.blocks, remap, citations, ports)
                    for block in body:
                        yield emitter.block(block)
                    yield emitter.text_delta(blocks_markdown(body))
                elif shown:
                    yield emitter.text_delta(without_placeholders(shown))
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
                        source="user_file" if chunk.source == "user_file" else None,
                    )
                followups = _shown_followups(verdict.followups, ports) if rich else []
                if followups:
                    yield emitter.block({"type": "followups", "items": followups})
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

            # Both attempts failed verify / parse, or small talk the file did not answer.
            if small_talk_fallback:
                replied = False
                async for event in _general_chat(request, ports, emitter):
                    replied = True
                    yield event
                if replied:
                    return
            await _record_refused(request, ports, RefusalType.NOT_FOUND)
            yield emitter.message_completed(
                outcome="refused",
                refusal_type=RefusalType.NOT_FOUND,
                usage=ports.usage.totals,
            )
        except Exception as exc:
            # A Weave PortFailure, or a Conduit error recognised by shape (ADR 0012):
            # one error event, then completed{refused}. Anything else is a bug: re-raise.
            # #561: every path that ends without answered or refused writes one
            # ``chat.answer.failed`` row so Pulse's trace lookup (#539) can tell a
            # failure from a run still in flight.
            if isinstance(exc, PortFailure):
                refusal: RefusalType | None = exc.refusal_type
                error_code: str = exc.code
            elif isinstance(exc, GatewayFailure):
                refusal = None  # the gateway was busy or down; the error code says which
                error_code = exc.code
            else:
                await _record_failed(request, ports, error_code="internal")
                raise
            if refusal is not None:
                await _record_refused(request, ports, refusal)
            else:
                await _record_failed(request, ports, error_code=error_code)
            yield emitter.error(code=exc.code, retry_after_s=exc.retry_after_s)
            yield emitter.message_completed(
                outcome="refused", refusal_type=refusal, usage=ports.usage.totals
            )
    except asyncio.CancelledError:
        # Do NOT yield here: a yield turns the cancel into a value and the
        # caller may never send another __anext__. api.chat is responsible
        # for emitting message.stopped{user} to the SSE client.
        raise


async def _general_chat(
    request: ChatAnswerRequest, ports: WeavePorts, emitter: EventEmitter
) -> AsyncIterator[WeaveEvent]:
    """General chat (ADR 0021): a plain reply, no sources, so nothing to verify.

    The reply is buffered until Shield's output rails pass (I-4: unverified text never reaches
    the wire; here "verified" means the harm rail is content). Yields nothing when the model
    said nothing, so the caller refuses instead.
    """
    if ports.general is None:
        return
    reply: list[str] = []
    async for tok in ports.general.stream(query=request.query, history=request.history):
        if tok.kind == "done":
            break
        if tok.kind == "text" and tok.delta:
            reply.append(tok.delta)
    if not reply:
        return
    response_gate = await _check_response(request=request, ports=ports, answer="".join(reply))
    if response_gate.outcome != "allow":
        async for event in _stopped_by_shield(request, ports, emitter, response_gate):
            yield event
        return
    # Shield's masked text (REDACT) when it changed the reply; never a placeholder.
    said = without_placeholders(
        response_gate.text if response_gate.text is not None else "".join(reply)
    )
    general_blocks = text_blocks(said) if ports.rich_answers else []
    if general_blocks:
        # ADR 0026: the chat renders blocks, so the model's markdown ("*"
        # bullets, "1." steps) becomes list and paragraph blocks; the stored
        # text keeps no marks.
        for block in general_blocks:
            yield emitter.block(block)
        yield emitter.text_delta(blocks_markdown(general_blocks))
    elif said:
        yield emitter.text_delta(said)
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


async def _record_failed(request: ChatAnswerRequest, ports: WeavePorts, *, error_code: str) -> None:
    """Ship one ``failed`` audit row when a run ends without answered or refused.

    Called from the error-handling branches that emit ``error`` + ``completed``
    but have no typed refusal to pin the outcome on (#561; GatewayFailure, an
    untyped PortFailure, or an unexpected exception). ``error_code`` is a
    constant code string, never exception text (I-1).
    """
    await ports.audit.record_failed(
        chat_id=request.chat_id,
        message_id=request.message_id,
        actor_hmac=request.actor_hmac,
        error_code=error_code,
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
    if detect_language(rewritten) != detect_language(request.query):
        # #76: the rewriter is told to keep the language but sometimes translates (Spark A,
        # 31 Dec: a Hindi follow-up after English turns came back in English). The answer is
        # then pinned to English while the body check compares it with the Hindi question, so
        # every attempt failed and the user got not_found. The question as typed goes instead:
        # search is multilingual (bge-m3), and the answer stays in the user's language.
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


async def _reworded_search(  # noqa: PLR0913 - the retrieve call's own arguments
    *,
    request: ChatAnswerRequest,
    ports: WeavePorts,
    query: str,
    lane: Lane,
    as_of: str | None,
    first: tuple[EvidenceChunk, ...],
) -> tuple[EvidenceChunk, ...]:
    """One more search when the first found nothing relevant; the best evidence wins.

    - The question in the documents' words (the rewriter's ``reword``).
    - For a follow-up ("Make that a table."), the previous question and answer: the answer
      holds the facts being asked about again, so the search finds the clauses it cited.
    """
    tries: list[str] = []
    if ports.rewriter is not None:
        reworded = " ".join((await ports.rewriter.reword(query=query)).split())
        if reworded and reworded.casefold() != query.casefold():
            tries.append(reworded)
    if request.history and refers_back(request.query):
        tries.append(_previous_exchange(request.history))
    best = first
    for attempt in tries:
        found = await _search(request=request, ports=ports, query=attempt, lane=lane, as_of=as_of)
        if _top_score(found) > _top_score(best):
            best = found
    return best


async def _search(
    *, request: ChatAnswerRequest, ports: WeavePorts, query: str, lane: Lane, as_of: str | None
) -> tuple[EvidenceChunk, ...]:
    """Retrieve for ``lane``, keeping only the evidence that lane may cite (I-4, ADR 0035).

    - ``policy``: the utility's documents only. A file the user attached can say anything (a
      doctored "tariff order"), so it never backs a policy answer, whatever the retriever
      returned.
    - general (``out_of_scope``): the user's own files only; the utility's documents reach a
      general question through the policy guard above.
    - ``draft``: both; each citation says which it is.
    """
    found = await ports.retriever.retrieve(
        query=query,
        lane=lane,
        as_of=as_of,
        user_hash=request.user_hash,
        groups=request.groups,
        collections=request.collections,
    )
    if lane == Lane.DRAFT:
        return tuple(found)
    if lane in OUT_OF_SCOPE_LANES:
        return tuple(chunk for chunk in found if chunk.source == "user_file")
    return tuple(chunk for chunk in found if chunk.source != "user_file")


async def _user_file_fallback(
    *, ports: WeavePorts, query: str, lane: Lane
) -> tuple[EvidenceChunk, ...]:
    """The chat's ready file for a POLICY or DRAFT question the utility's documents could not
    answer; empty when the lane has no fallback or the chat has no ready file.

    ``query`` is the standalone question (rewritten for a follow-up). Small files come whole,
    larger ones as the best matches with no threshold (``UserFiles``). Only passages marked
    ``source="user_file"`` are kept, so the answer can only cite them as the user's file. Each
    fallback taken is counted in Pulse by lane, never with content (I-1).
    """
    if lane not in FILE_FALLBACK_LANES or ports.user_files is None:
        return ()
    found = await ports.user_files.evidence(query=query)
    mine = tuple(chunk for chunk in found if chunk.source == "user_file")
    if mine:
        METRICS.user_file_fallback(lane.value)
    return mine


def _user_file_notice(chunks: Iterable[EvidenceChunk | None]) -> str | None:
    """What the reader is told when an answer quotes a file they attached; None if none."""
    sources = {chunk.source for chunk in chunks if chunk is not None}
    if "user_file" not in sources:
        return None
    if sources == {"user_file"}:
        return USER_FILE_ONLY_NOTICE
    return USER_FILE_PART_NOTICE


def _top_score(evidence: Sequence[EvidenceChunk]) -> float:
    return max((chunk.score or 0.0 for chunk in evidence), default=0.0)


_PREVIOUS_ANSWER_CHARS = 400


def _previous_exchange(history: Sequence[PriorTurn]) -> str:
    """The last question and the start of its answer, as one search query."""
    question = next((t.text for t in reversed(history) if t.role == "user"), "")
    answer = next((t.text for t in reversed(history) if t.role == "assistant"), "")
    return " ".join(f"{question} {answer[:_PREVIOUS_ANSWER_CHARS]}".split())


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


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\u0900-\u0DFF])")


def _backed_markers(verdict: Answered, evidence: Sequence[EvidenceChunk]) -> set[int]:
    """The ``[n]`` a quote stands behind: a paired ref, or a source label (``evidence[n-1]``)
    that one of the quotes was copied from (see ``_citations_from``)."""
    quoted = {quote.chunk_id for quote in verdict.quotes}
    backed = set(verdict.refs[: len(verdict.quotes)])
    backed |= {n for n, chunk in enumerate(evidence, start=1) if chunk.chunk_id in quoted}
    return backed


# Markers side by side at one spot ("[2][6]", "[2], [6]") cite one claim together.
_MARKER_RUN = re.compile(r"\[\d+\](?:[\s,]*\[\d+\])*")


class _CannotPrune(Exception):
    """A claim only an unquoted source backs sits inside a cited sentence or row."""


def _kept_markers(text: str, backed: set[int]) -> str:
    return _MARKER_RE.sub(lambda m: m.group(0) if int(m.group(1)) in backed else "", text)


def _pruned(text: str, backed: set[int]) -> str:
    """``text`` without the claims no quote backs.

    A sentence that cites only unquoted sources goes. An unquoted marker standing next to a
    quoted one ("...qualify [2][6].") goes, since the quoted source backs that claim. An
    unquoted marker on its own spot inside a cited sentence ("maternity [1] and sabbatical
    [3]") backs a claim nothing else does: ``_CannotPrune``, and the answer regenerates.
    """
    kept: list[str] = []
    for sentence in _SENTENCE_END.split(text):
        markers = {int(m) for m in _MARKER_RE.findall(sentence)}
        if markers and not markers & backed:
            continue
        for run in _MARKER_RUN.findall(sentence):
            if not {int(m) for m in _MARKER_RE.findall(run)} & backed:
                raise _CannotPrune
        kept.append(_kept_markers(sentence, backed))
    return " ".join(kept).strip()


def _pruned_block(block: AnswerBlock, backed: set[int]) -> AnswerBlock | None:
    """``block`` with ``_pruned`` applied to each sentence, list item and table row, or
    ``None`` when nothing is left."""
    if isinstance(block, ListBlock):
        items = [kept for item in block.items if (kept := _pruned(item, backed))]
        return block.model_copy(update={"items": items}) if items else None
    if isinstance(block, TableBlock):
        rows: list[list[str]] = []
        for row in block.rows:
            markers = {int(m) for cell in row for m in _MARKER_RE.findall(cell)}
            if markers and not markers & backed:
                continue  # a row only an unquoted source stands behind
            if markers - backed:
                raise _CannotPrune  # a quoted and an unquoted source in one row
            rows.append(list(row))
        return block.model_copy(update={"rows": rows}) if rows else None
    text = _pruned(block.text, backed)
    return block.model_copy(update={"text": text}) if text else None


def _without_unbacked_claims(verdict: Answered, evidence: Sequence[EvidenceChunk]) -> Answered:
    """The verdict without claims that cite a source the model never quoted.

    On Spark A (24 Dec) the model quoted sources 1, 2, 3 and 5 and then cited [6] as well, for
    a fact it had not quoted; that footnote has no source, so every attempt regenerated and the
    question was refused. Here a sentence (list item, table row) that only unquoted sources
    back is dropped, and an unquoted marker beside a quoted one is dropped. What ships is only
    what verified quotes stand behind (I-4). When that cannot be done safely, or nothing would
    be left, the verdict comes back as it was and the usual checks regenerate or refuse.
    Duplicate refs are left alone: ``_citations_from`` regenerates on those.
    """
    if len(set(verdict.refs)) != len(verdict.refs):
        return verdict
    backed = _backed_markers(verdict, evidence)
    if {int(m) for m in _MARKER_RE.findall(verdict.answer)} <= backed:
        return verdict
    try:
        if verdict.blocks is None:
            pruned = verdict.model_copy(update={"answer": _pruned(verdict.answer, backed)})
        else:
            blocks = [kept for b in verdict.blocks if (kept := _pruned_block(b, backed))]
            pruned = verdict.model_copy(update={"blocks": blocks, "answer": blocks_text(blocks)})
    except _CannotPrune:
        return verdict
    return pruned if _MARKER_RE.search(pruned.answer) else verdict


def _citations_from(
    verdict: Answered, evidence: Sequence[EvidenceChunk] = ()
) -> tuple[tuple[Citation, ...], str, dict[int, int]] | None:
    """Build Citations and the answer with its ``[n]`` markers renumbered to ``1..n``.

    Returns ``(citations, answer, remap)`` or ``None`` when the verdict would ship a footnote
    with no source behind it (#78, I-4); the FSM treats ``None`` as a failed verify and
    regenerates. ``remap`` maps the model's numbers to the new ones, for the blocks.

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
    It sometimes does the same with a marker alone: refs ``[1..4]`` but ``[6]`` in the body,
    meaning source S6. A marker that is not a ref but names a source (``evidence[n-1]``) that
    one of the quotes was taken from cites that quote; on Spark A this refused EX-02 in blocks
    mode. Any other marker without a quote still returns ``None``.
    """
    refs, quotes = verdict.refs, verdict.quotes
    if len(set(refs)) != len(refs):
        return None
    paired = refs[: len(quotes)]
    remap = {old: new for new, old in enumerate(paired, start=1)}
    for marker in {int(m) for m in _MARKER_RE.findall(verdict.answer)} - set(paired):
        if not 1 <= marker <= len(evidence):
            return None
        source = evidence[marker - 1].chunk_id
        from_source = [i for i, quote in enumerate(quotes, start=1) if quote.chunk_id == source]
        if not from_source:
            return None
        remap[marker] = from_source[0]
    citations = tuple(
        Citation(ref=new, chunk_id=quote.chunk_id, quote=quote.text)
        for new, quote in enumerate(quotes, start=1)
    )
    return citations, _renumbered(verdict.answer, remap), remap


_REASON_QUOTE_RE = re.compile(r"[\"'\u2018\u201c]([^\"'\u2019\u201d]{12,})[\"'\u2019\u201d]")


# A reranker score this high means the chunk is about the question; on Spark A a not_found
# refusal with such a chunk was wrong in the HR and commercial runs (HR-02, 1 run in 5).
_STRONG_EVIDENCE = 0.9
_SECOND_LOOK_HINTS = frozenset(
    {"refused_but_found", "refused_strong_sources", "refused_relevant_sources"}
)


def _second_look(reason: str, evidence: Sequence[EvidenceChunk]) -> str | None:
    """The regenerate hint for a refusal worth a second attempt, or ``None`` to let it stand.

    Every refusal that reaches here had evidence above the sufficiency gate (POL-KN-04), so it
    gets one second look; the hint says how strong the case for an answer is. On Spark A
    (24 Dec) the same question flipped between an answer and a refusal from run to run (e8,
    about half each way, temperature 0 included): one more attempt turns most of those
    refusals into the answer, and a second refusal still stands (I-4).
    """
    if _reason_quotes_evidence(reason, evidence):
        return "refused_but_found"
    if any((chunk.score or 0.0) >= _STRONG_EVIDENCE for chunk in evidence):
        return "refused_strong_sources"
    if evidence:
        return "refused_relevant_sources"
    return None


def _reason_quotes_evidence(reason: str, evidence: Sequence[EvidenceChunk]) -> bool:
    """True when a refusal's reason quotes, in quote marks, at least 12 characters that one of
    the retrieved chunks contains: the model found the answer and refused anyway."""
    chunks = [normalize_for_verify(chunk.text) for chunk in evidence]
    for span in _REASON_QUOTE_RE.findall(reason):
        needle = normalize_for_verify(span)
        if len(needle) >= 12 and any(needle in chunk for chunk in chunks):
            return True
    return False


def _renumbered(text: str, remap: dict[int, int]) -> str:
    """``text`` with each ``[n]`` rewritten to its new number; every marker is in ``remap``
    because ``_citations_from`` checked the whole body, which holds every block's text."""
    return _MARKER_RE.sub(lambda m: f"[{remap[int(m.group(1))]}]", text)


def _shown_blocks(
    blocks: Sequence[AnswerBlock],
    remap: dict[int, int],
    citations: Sequence[Citation],
    ports: WeavePorts,
) -> list[dict[str, object]]:
    """The blocks as they go on the wire (ADR 0026 section 4).

    Markers are renumbered and written as the block contract's ``[cite ref=N]`` token, and
    every text field is masked on its own (I-6), so masking never runs across a field
    boundary. A table row the model left uncited gets the ``[n]`` of the verified quote that
    holds all its numbers (``_cited_row``).
    """

    def wire_text(text: str) -> str:
        return _MARKER_RE.sub(r"[cite ref=\1]", without_placeholders(_shown_quote(ports, text)))

    def shown(text: str) -> str:
        return wire_text(_renumbered(text, remap))

    out: list[dict[str, object]] = []
    for block in blocks:
        wire = block.model_dump()
        if isinstance(block, ListBlock):
            wire["items"] = [shown(item) for item in block.items]
        elif isinstance(block, TableBlock):
            wire["head"] = [shown(cell) for cell in block.head]
            rows = [
                _cited_row([_renumbered(c, remap) for c in row], citations) for row in block.rows
            ]
            wire["rows"] = [[wire_text(cell) for cell in row] for row in rows]
        else:
            wire["text"] = shown(block.text)
        out.append(wire)
    return out


_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")


def _cited_row(row: list[str], citations: Sequence[Citation]) -> list[str]:
    """``row`` with a ``[n]`` on its last cell when it has none and exactly one kind of proof
    exists: a verified quote that contains every number in the row. Never a guess: a row with
    no numbers, or numbers no quote holds, stays as the model wrote it."""
    if any(_MARKER_RE.search(cell) for cell in row):
        return row
    numbers = _NUMBER_RE.findall(" ".join(row))
    if not numbers:
        return row
    for citation in citations:
        held = set(_NUMBER_RE.findall(citation.quote))
        if all(number in held for number in numbers):
            return [*row[:-1], f"{row[-1]} [{citation.ref}]"]
    return row


def _shown_followups(followups: Sequence[str], ports: WeavePorts) -> list[str]:
    """Follow-up chips are prompts, not facts: no ``[n]`` and no marks, masked like answers."""
    plain = (_MARKER_RE.sub("", f).replace("**", "").strip() for f in followups)
    return [without_placeholders(_shown_quote(ports, chip)) for chip in plain if chip]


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
    chars, index = _without_dropped_tokens(chars, index)
    normalised = "".join(chars)
    start = normalised.find(target)
    end = start + len(target) - 1
    if start < 0 or end >= len(index):
        return quote
    return chunk_text[index[start] : index[end] + 1]


# The whole-token folds of ``normalize_for_verify``: a lone ``-``/``+`` bullet and a markdown
# table rule (``---``). A pipe folds to a space, so a table row can also leave a double space.
_DROPPED_TOKEN_RE = re.compile(r"[-+]|:?-{3,}:?")


def _without_dropped_tokens(chars: list[str], index: list[int]) -> tuple[list[str], list[int]]:
    """``chars`` (with ``index``) as ``normalize_for_verify`` would leave it: single spaces, and
    no token it drops, so a quote verified after those folds still maps back to its span."""
    out_chars: list[str] = []
    out_index: list[int] = []
    j, n = 0, len(chars)
    while j < n:
        if chars[j] == " ":
            if out_chars and out_chars[-1] != " ":
                out_chars.append(" ")
                out_index.append(index[j])
            j += 1
            continue
        k = j
        while k < n and chars[k] != " ":
            k += 1
        if not _DROPPED_TOKEN_RE.fullmatch("".join(chars[j:k])):
            out_chars.extend(chars[j:k])
            out_index.extend(index[j:k])
        j = k
    return out_chars, out_index
