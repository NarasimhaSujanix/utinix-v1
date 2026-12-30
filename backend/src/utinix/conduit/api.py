"""Conduit's public surface: the ``Gateway`` every chat-model call passes through (ADR 0012).

Admission, fail closed at every step: verified caller, input limits, alias on the route, policy
limits, tokens (user and department, all or nothing), a generation permit, then the circuit
breaker last so a denied request never spends the breaker's single recovery trial. Once a
caller is known, ``finally`` always releases the permit, settles tokens, reports the breaker and
writes one request-log row, whether the stream finished, failed, timed out or the client left.

Owner: Conduit (Dasharatha).
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Coroutine, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from utinix.conduit.config import EXTERNAL_ALIASES, GatewayConfig
from utinix.conduit.errors import (
    AliasNotAllowed,
    CircuitOpen,
    DepartmentBudgetExceeded,
    GatewayError,
    InvalidRequest,
    NoOutsideModelKey,
    Overloaded,
    RateLimited,
    RequestLimited,
    RequestLogUnavailable,
    RequestTooLarge,
    Unauthenticated,
    UpstreamBadOutput,
    UpstreamError,
    UpstreamTimeout,
    UpstreamUnavailable,
    UserBudgetExceeded,
)
from utinix.conduit.internal.audit import REQUEST_EVENT, log_request, user_hmac, write_record
from utinix.conduit.internal.circuit import CircuitBreaker
from utinix.conduit.internal.clock import SystemClock
from utinix.conduit.internal.concurrency import ConcurrencyLimiter, Permit
from utinix.conduit.internal.keys import FileDepartmentKeys, KeyFileError
from utinix.conduit.internal.limits import (
    LIMITS_KEY,
    GatewayLimits,
    LimitsCache,
    department_scope,
    parse_limits,
)
from utinix.conduit.internal.team_sync import (
    TEAM_PREFIX,
    KeyMap,
    TeamBudget,
    sync_department_teams,
    team_alias,
)
from utinix.conduit.internal.token_bucket import Denied, Reservation, TokenBuckets
from utinix.conduit.ports import (
    AliasPricing,
    Caller,
    Clock,
    DepartmentKeys,
    GatewayOutcome,
    GatewayPolicyPort,
    GatewayRequestRecord,
    GatewayRequestSink,
    PricingLookup,
)
from utinix.cortex.errors import (
    BudgetExceeded,
    CortexError,
    InvalidModelOutput,
    ModelOverloaded,
    ModelTimeout,
    ModelUnavailable,
)
from utinix.cortex.ports import (
    CallTag,
    ChatAlias,
    ChatEvent,
    ChatModelPort,
    ChatResult,
    Finished,
    Message,
    OutputSchema,
    TextDelta,
)
from utinix.pulse import record_span

logger = logging.getLogger(__name__)

# Deliberately pessimistic: over-reserving is refunded at settlement, under-reserving would let a
# burst overrun the bucket. English averages ~4 characters per token, so 3 is safe; Devanagari and
# other non-ASCII scripts run ~1-2 characters per token in Qwen's tokenizer, so they count 1 each.
_ASCII_CHARS_PER_TOKEN = 3
_MESSAGE_OVERHEAD_TOKENS = 8
_UNKNOWN_ALIAS = "unknown"
UNEXPECTED_EVENT = "conduit.unexpected_error"

_BREAKER_FAILURES: frozenset[GatewayOutcome] = frozenset({"unavailable", "timeout"})
# ``overloaded`` is neither: the server is up but shedding, and must not reset a failure count.
_BREAKER_SUCCESSES: frozenset[GatewayOutcome] = frozenset({"ok", "bad_output"})
# The server may have processed the prompt even though no usage came back.
_PROCESSED: frozenset[GatewayOutcome] = frozenset({"ok", "cancelled", "timeout"})
# Faults worth a red span; denials and client disconnects are the gateway working as designed.
_FAULTS: frozenset[GatewayOutcome] = frozenset(
    {"policy_unavailable", "circuit_open", "timeout", "unavailable", "bad_output", "error"}
)


def _ascii_chars(text: str) -> int:
    return len(text.encode("ascii", "ignore"))


def _tokens(ascii_chars: int, other_chars: int) -> int:
    return math.ceil(ascii_chars / _ASCII_CHARS_PER_TOKEN) + other_chars


def estimate_text_tokens(text: str) -> int:
    ascii_chars = _ascii_chars(text)
    return _tokens(ascii_chars, len(text) - ascii_chars)


def estimate_prompt_tokens(messages: Sequence[Message]) -> int:
    return sum(estimate_text_tokens(m.content) + _MESSAGE_OVERHEAD_TOKENS for m in messages)


def _verified_user(caller: object) -> str | None:
    if not isinstance(caller, Caller):
        return None
    user_id: object = getattr(caller, "user_id", None)
    if not isinstance(user_id, str) or not user_id.strip():
        return None
    return user_id


def _known_alias(alias: object) -> ChatAlias | None:
    """A real ``ChatAlias``; a plain string equal to one is rejected, not silently coerced."""
    return alias if isinstance(alias, ChatAlias) else None


def _from_cortex(exc: CortexError, default_retry_s: int) -> GatewayError:
    if isinstance(exc, ModelTimeout):
        return UpstreamTimeout()
    if isinstance(exc, ModelUnavailable):
        return UpstreamUnavailable()
    if isinstance(exc, ModelOverloaded):
        # vLLM sends no Retry-After on 429/503, but the UI needs one to say "retry in N s".
        retry = exc.retry_after_s if exc.retry_after_s is not None else default_retry_s
        return Overloaded(retry_after_s=retry)
    if isinstance(exc, InvalidModelOutput):
        return UpstreamBadOutput()
    if isinstance(exc, BudgetExceeded):
        return UserBudgetExceeded() if exc.scope == "user" else DepartmentBudgetExceeded()
    return UpstreamError()


@dataclass(slots=True)
class _Attempt:
    """Bookkeeping for one request, read by ``finally``."""

    started: float
    started_at: datetime
    user_hmac: str
    department: str | None
    message_id: uuid.UUID | None = None
    alias: ChatAlias | None = None
    tag: CallTag | None = None
    reservation: Reservation | None = None
    request_reservation: Reservation | None = None  # one question, POL-GW-01
    permit: Permit | None = None
    alias_permit: Permit | None = None  # an alias's own, tighter cap (Claude: 8)
    dispatched: bool = False
    output_cap: int = 0
    prompt_estimate: int = 0
    streamed_ascii: int = 0
    streamed_other: int = 0
    structured_text: list[str] | None = None  # kept only when an output schema must be checked
    first_token_ms: int | None = None
    finished: Finished | None = None
    call_id: str | None = None  # LiteLLM's, kept as soon as Cortex has it, even if the stream fails
    outcome: GatewayOutcome = "error"
    retry_after_s: int | None = None

    def note_call_id(self, call_id: str) -> None:
        self.call_id = call_id

    def usage_is_reported(self) -> bool:
        """True when ``usage()`` is the model's own count, not an estimate."""
        f = self.finished
        return f is not None and f.usage.prompt_tokens > 0

    def usage(self) -> tuple[int, int]:
        """(prompt, completion) tokens to charge.

        Cortex's own count when the stream finished with one; otherwise an estimate of what the
        server processed (no phantom reservation survives a disconnect); otherwise nothing.
        """
        f = self.finished
        if f is not None and self.usage_is_reported():
            return f.usage.prompt_tokens, f.usage.completion_tokens
        streamed = _tokens(self.streamed_ascii, self.streamed_other)
        processed = streamed > 0 or self.outcome in _PROCESSED
        if self.dispatched and processed:
            # Never bill past the cap Cortex enforced, however long the streamed text looks.
            return self.prompt_estimate, min(streamed, self.output_cap)
        return 0, 0


@dataclass(frozen=True, slots=True)
class LimitsView:
    """The per-minute limits as an admin reads them: whole numbers, never a refill rate."""

    user_questions_per_minute: int
    user_tokens_per_minute: int
    user_burst_tokens: int
    department_tokens_per_minute: int
    department_burst_tokens: int


async def read_limits(policy: GatewayPolicyPort, department: str | None = None) -> LimitsView:
    """The limits Conduit enforces for ``department`` (the default when ``None``), read from
    Policy and validated exactly as admission validates them. Raises ``ValueError`` on a broken
    value and whatever the policy store raises on an outage."""
    limits = parse_limits(await policy.get(LIMITS_KEY, department_scope(department)))
    return LimitsView(
        user_questions_per_minute=round(limits.user_requests.refill_per_s * 60),
        user_tokens_per_minute=round(limits.user.refill_per_s * 60),
        user_burst_tokens=limits.user.capacity,
        department_tokens_per_minute=round(limits.department.refill_per_s * 60),
        department_burst_tokens=limits.department.capacity,
    )


class Gateway:
    """Implements ``GatewayPort``: the single front door for chat generation."""

    def __init__(  # noqa: PLR0913 - keyword-only ports, injected at start-up
        self,
        config: GatewayConfig,
        *,
        model: ChatModelPort,
        policy: GatewayPolicyPort,
        sink: GatewayRequestSink,
        clock: Clock | None = None,
        keys: DepartmentKeys | None = None,
        pricing: PricingLookup | None = None,
    ) -> None:
        """``keys``: the departments' LiteLLM keys (#578). ``None`` (no key file) sends every
        call with the proxy's default key, as before budgets existed."""
        self._config = config
        self._pricing = pricing
        self._model = model
        self._keys = keys
        self._sink = sink
        self._clock: Clock = clock or SystemClock()
        self._limits = LimitsCache(
            policy, self._clock, ttl_s=config.policy_cache_ttl_s, timeout_s=config.policy_timeout_s
        )
        self._buckets = TokenBuckets(self._clock)
        self._permits = ConcurrencyLimiter(config.max_concurrent_generations)
        self._alias_permits = {
            alias: ConcurrencyLimiter(cap) for alias, cap in config.alias_max_concurrent.items()
        }
        self._breaker = CircuitBreaker(
            self._clock,
            failure_threshold=config.circuit_failure_threshold,
            cooldown_s=config.circuit_cooldown_s,
        )
        self._pending: set[asyncio.Task[bool]] = set()
        # The last request-log write failed: outside models wait until a row is written again.
        self._log_down = False

    @property
    def in_flight(self) -> int:
        return self._permits.in_use

    async def flush(self) -> None:
        """Wait for request-log writes still in flight; call at shutdown."""
        if self._pending:
            await asyncio.gather(*self._pending, return_exceptions=True)

    async def stream(  # noqa: PLR0913 - GatewayPort's keyword options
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
        user_id = _verified_user(caller)
        if user_id is None:
            logger.warning(REQUEST_EVENT, extra={"utinix.outcome": "unauthenticated"})
            raise Unauthenticated
        attempt = _Attempt(
            started=self._clock.monotonic(),
            started_at=self._clock.now(),
            user_hmac=user_hmac(self._config.hmac_key, user_id),
            department=caller.department,
            message_id=message_id,
        )
        upstream: AsyncIterator[ChatEvent] | None = None
        try:
            alias_ok, output_cap = await self._admit(
                attempt, alias, messages, max_tokens, new_question=new_question
            )
            if output is not None:
                attempt.structured_text = []
            attempt.dispatched = True
            upstream = self._model.stream(
                alias_ok,
                messages,
                output=output,
                max_tokens=output_cap,
                tag=attempt.tag,
                on_call_id=attempt.note_call_id,
            )
            # One deadline checked around each upstream step; a cancel scope must never be held
            # across ``yield``, or it would fire inside the caller's code.
            deadline = asyncio.get_running_loop().time() + self._config.generation_timeout_s
            while True:
                async with asyncio.timeout_at(deadline):
                    try:
                        event = await anext(upstream)
                    except StopAsyncIteration:
                        break
                self._observe(attempt, event)
                if isinstance(event, Finished):
                    _check_structured(attempt, event)
                yield event
            if attempt.finished is None:
                raise UpstreamBadOutput
            attempt.outcome = "ok"
        except (asyncio.CancelledError, GeneratorExit):
            # A client that leaves right after the final event still got a whole answer.
            attempt.outcome = "ok" if attempt.finished is not None else "cancelled"
            raise
        except Exception as exc:
            mapped = self._fail(attempt, exc)
            if mapped is exc:
                raise
            raise mapped from exc
        finally:
            # Bookkeeping and telemetry first, with no await: under anyio (FastAPI) every await
            # in a cancelled scope is cancelled again, so nothing after the first await is sure
            # to run. The row is written by its own task, which that cancellation cannot reach.
            self._release(attempt)
            record = self._report(attempt)
            persist = self._spawn(
                write_record(
                    self._sink, record, logger, timeout_s=self._config.request_log_timeout_s
                )
            )
            persist.add_done_callback(self._note_log_write)
            if isinstance(upstream, AsyncGenerator):
                await _close_quietly(cast("AsyncGenerator[ChatEvent]", upstream))
            await asyncio.shield(persist)

    async def complete(  # noqa: PLR0913 - GatewayPort's keyword options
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
        parts: list[str] = []
        finished: Finished | None = None
        async for event in self.stream(
            caller,
            alias,
            messages,
            output=output,
            max_tokens=max_tokens,
            new_question=new_question,
            message_id=message_id,
        ):
            if isinstance(event, TextDelta):
                parts.append(event.text)
            else:
                finished = event
        if finished is None:  # pragma: no cover - stream() raises rather than end without one
            raise UpstreamBadOutput
        return ChatResult("".join(parts), finished.finish_reason, finished.usage, finished.model)

    async def _admit(
        self,
        attempt: _Attempt,
        alias: ChatAlias,
        messages: Sequence[Message],
        max_tokens: int | None,
        *,
        new_question: bool,
    ) -> tuple[ChatAlias, int]:
        """Run every admission check in order; return the alias and output cap to dispatch."""
        known = attempt.alias = _known_alias(alias)
        if known is None:
            raise InvalidRequest
        if known in EXTERNAL_ALIASES:
            self._check_log_up()
        attempt.tag = self._tag(attempt, known)
        output_cap = attempt.output_cap = self._check_request(known, messages, max_tokens)
        attempt.prompt_estimate = estimate_prompt_tokens(messages)
        if attempt.prompt_estimate + output_cap > self._config.max_context_tokens:
            raise InvalidRequest  # vLLM would answer 400 and Cortex would surface a bare error
        limits = await self._limits.get(attempt.department)
        if new_question and known in self._config.request_counted_aliases:
            attempt.request_reservation = self._reserve_question(attempt, limits)
        attempt.reservation = self._reserve(attempt, limits, attempt.prompt_estimate + output_cap)
        attempt.permit = self._permits.try_acquire()
        if attempt.permit is None:
            raise Overloaded(retry_after_s=self._config.overload_retry_after_s)
        alias_cap = self._alias_permits.get(known)
        if alias_cap is not None:
            attempt.alias_permit = alias_cap.try_acquire()
            if attempt.alias_permit is None:
                raise Overloaded(retry_after_s=self._config.overload_retry_after_s)
        wait = self._breaker.before_call(self._config.alias_server[known])
        if wait is not None:
            raise CircuitOpen(retry_after_s=wait)
        return known, output_cap

    def _check_log_up(self) -> None:
        """Refuse an outside model while the request log is failing (ADR 0030, fail closed).

        A refused call still writes its own row, so the pause ends with the first row that is
        written. Only the call that finds the log down can leave without a row: the write
        happens after the answer, and no earlier write had failed.
        """
        if self._log_down:
            raise RequestLogUnavailable(retry_after_s=self._config.circuit_cooldown_s)

    def _note_log_write(self, task: asyncio.Task[bool]) -> None:
        """After each request-log write, whichever model it was for: down until one succeeds."""
        self._log_down = task.cancelled() or task.exception() is not None or not task.result()

    def _tag(self, attempt: _Attempt, alias: ChatAlias) -> CallTag:
        """The user's HMAC and the department's key, for the proxy's budgets (#578, I-1/I-2).

        Without a key for our own models the proxy's default key is used (budgets not yet set
        up for that department); without one for outside models, Claude is refused.
        """
        key: str | None = None
        if self._keys is not None:
            external = alias in EXTERNAL_ALIASES
            key = self._keys.key_for(attempt.department, external=external)
            if key is None and external:
                raise NoOutsideModelKey
        return CallTag(user=attempt.user_hmac, key=key)

    def _observe(self, attempt: _Attempt, event: ChatEvent) -> None:
        if isinstance(event, TextDelta):
            if attempt.first_token_ms is None:
                attempt.first_token_ms = self._elapsed_ms(attempt)
            ascii_chars = _ascii_chars(event.text)
            attempt.streamed_ascii += ascii_chars
            attempt.streamed_other += len(event.text) - ascii_chars
            if attempt.structured_text is not None:
                attempt.structured_text.append(event.text)
        else:
            attempt.finished = event

    def _fail(self, attempt: _Attempt, exc: Exception) -> GatewayError:
        """Map any failure to a typed ``GatewayError`` and note its outcome on the attempt."""
        if isinstance(exc, GatewayError):
            mapped = exc
        elif isinstance(exc, CortexError):
            mapped = _from_cortex(exc, self._config.overload_retry_after_s)
        elif isinstance(exc, TimeoutError):
            mapped = UpstreamTimeout()
        else:
            logger.exception(UNEXPECTED_EVENT, extra={"error.type": type(exc).__name__})
            mapped = UpstreamError()
        attempt.outcome = mapped.outcome
        attempt.retry_after_s = mapped.retry_after_s
        return mapped

    def _check_request(
        self, alias: ChatAlias, messages: Sequence[Message], max_tokens: int | None
    ) -> int:
        """Validate the input; return the output-token cap to reserve and to send to Cortex."""
        cfg = self._config
        if not 1 <= len(messages) <= cfg.max_messages:
            raise InvalidRequest
        if sum(len(m.content) for m in messages) > cfg.max_input_chars:
            raise InvalidRequest
        if alias not in cfg.route.aliases:
            raise AliasNotAllowed
        cap = cfg.max_output_tokens[alias]
        if max_tokens is not None:
            if type(max_tokens) is not int or not 1 <= max_tokens <= cap:
                raise InvalidRequest
            cap = max_tokens
        if cap <= cfg.thinking_budget.get(alias, 0):
            raise InvalidRequest  # hidden thinking would use every token; Cortex refuses it
        return cap

    def _reserve(self, attempt: _Attempt, limits: GatewayLimits, tokens: int) -> Reservation:
        result = self._buckets.try_reserve(
            [
                (f"user:{attempt.user_hmac}", limits.user),
                (department_scope(attempt.department), limits.department),
            ],
            tokens,
        )
        if isinstance(result, Denied):
            if result.never:
                raise RequestTooLarge
            raise RateLimited(retry_after_s=result.retry_after_s)
        return result

    def _reserve_question(self, attempt: _Attempt, limits: GatewayLimits) -> Reservation:
        """One question from the user's request bucket (POL-GW-01); refused at once if empty."""
        result = self._buckets.try_reserve(
            [(f"requests:user:{attempt.user_hmac}", limits.user_requests)], 1
        )
        if isinstance(result, Denied):
            raise RequestLimited(retry_after_s=result.retry_after_s)
        return result

    def _release(self, attempt: _Attempt) -> None:
        """Synchronous on purpose: with no ``await``, a second cancellation cannot skip it."""
        if attempt.alias_permit is not None:
            attempt.alias_permit.release()
        if attempt.permit is not None:
            attempt.permit.release()
        if attempt.request_reservation is not None:
            # A question counts once it is sent; one refused before that is given back.
            self._buckets.settle(attempt.request_reservation, 1 if attempt.dispatched else 0)
        if attempt.reservation is not None:
            self._buckets.settle(attempt.reservation, sum(attempt.usage()))
        if attempt.dispatched and attempt.alias is not None:
            server = self._config.alias_server[attempt.alias]
            if attempt.outcome in _BREAKER_FAILURES:
                self._breaker.on_failure(server)
            elif attempt.outcome in _BREAKER_SUCCESSES:
                self._breaker.on_success(server)
            else:
                self._breaker.release_trial(server)

    def _spawn(self, work: Coroutine[Any, Any, bool]) -> asyncio.Task[bool]:
        task = asyncio.get_running_loop().create_task(work)
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)
        return task

    def _report(self, attempt: _Attempt) -> GatewayRequestRecord:
        """Build the request-log row and emit its log event and span. Synchronous."""
        prompt_tokens, completion_tokens = attempt.usage()
        finished = attempt.finished
        pricing = self._price(attempt)
        record = GatewayRequestRecord(
            request_id=uuid.uuid4(),
            started_at=attempt.started_at,
            route=self._config.route.name,
            alias=attempt.alias.value if attempt.alias is not None else _UNKNOWN_ALIAS,
            model=finished.model if finished is not None else None,
            user_hmac=attempt.user_hmac,
            department=attempt.department,
            reserved_tokens=attempt.reservation.tokens if attempt.reservation else 0,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=self._elapsed_ms(attempt),
            first_token_ms=attempt.first_token_ms,
            outcome=attempt.outcome,
            message_id=attempt.message_id,
            provider=None if pricing is None else pricing.provider,
            # Only the model's own token count is priced: an estimate (a cut or abandoned
            # stream) leaves the cost NULL, and #584 takes it from LiteLLM's spend log.
            cost_inr=pricing.cost_inr(prompt_tokens, completion_tokens)
            if pricing is not None and attempt.usage_is_reported()
            else None,
            litellm_call_id=attempt.call_id or (finished.call_id if finished is not None else None),
        )
        log_request(logger, record, retry_after_s=attempt.retry_after_s)
        record_span(
            REQUEST_EVENT,
            duration_ms=record.latency_ms,
            attrs={
                "utinix.alias": record.alias,
                "utinix.outcome": record.outcome,
                "utinix.first_token_ms": record.first_token_ms,
                "utinix.retry_after_s": attempt.retry_after_s,
                "gen_ai.usage.input_tokens": record.prompt_tokens,
                "gen_ai.usage.output_tokens": record.completion_tokens,
            },
            error=record.outcome in _FAULTS,
        )
        return record

    def _price(self, attempt: _Attempt) -> AliasPricing | None:
        """Provider and price for the alias, if it was sent to a model. A missing or failing
        lookup only leaves the row's provider and cost empty: it never fails the answer."""
        if self._pricing is None or attempt.alias is None or not attempt.dispatched:
            return None
        try:
            return self._pricing(attempt.alias.value)
        except Exception:  # noqa: BLE001 - a log row must not fail an answer the user has
            logger.warning("conduit.pricing_failed", extra={"utinix.alias": attempt.alias.value})
            return None

    def _elapsed_ms(self, attempt: _Attempt) -> int:
        return max(0, round((self._clock.monotonic() - attempt.started) * 1000))


def _check_structured(attempt: _Attempt, finished: Finished) -> None:
    """With an output schema, a cut-off or unparsable answer is bad output, never ``ok``.

    Checked before ``Finished`` reaches the caller, so a caller never sees a finished stream
    for half a JSON object. Mirrors Cortex's own ``complete()`` checks.
    """
    if attempt.structured_text is None:
        return
    if finished.finish_reason == "length":
        raise UpstreamBadOutput
    try:
        json.loads("".join(attempt.structured_text))
    except json.JSONDecodeError as exc:
        raise UpstreamBadOutput from exc


async def _close_quietly(upstream: AsyncGenerator[ChatEvent]) -> None:
    """Close Cortex's stream so the model server stops generating for a client that left."""
    try:
        await upstream.aclose()
    except Exception as exc:
        logger.exception("conduit.upstream_close_failed", extra={"error.type": type(exc).__name__})


def department_keys_from_file(path: Path) -> DepartmentKeys:
    """The departments' LiteLLM keys from the #577 key file (#578). Raises ``KeyFileError`` if
    the file is malformed or readable by anyone but its owner, and ``OSError`` if missing."""
    return FileDepartmentKeys(path)


__all__ = [
    "TEAM_PREFIX",
    "Gateway",
    "KeyFileError",
    "KeyMap",
    "TeamBudget",
    "department_keys_from_file",
    "estimate_prompt_tokens",
    "estimate_text_tokens",
    "sync_department_teams",
    "team_alias",
]
