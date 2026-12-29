"""Typed gateway failures. Each carries a stable wire ``code``, an HTTP status and, when retrying
can help, a whole-second ``retry_after_s`` for the "busy, retry in N s" UI state.

Messages are constants: an error never carries user text, ids or upstream messages (I-1).

Owner: Conduit (Dasharatha).
"""

from __future__ import annotations

import math
from typing import ClassVar

from utinix.conduit.ports import GatewayOutcome


class GatewayError(Exception):
    """Base for every gateway failure."""

    code: str = "gateway_error"  # not a ClassVar, so it satisfies ``GatewayFailure.code``
    http_status: ClassVar[int] = 500
    outcome: ClassVar[GatewayOutcome] = "error"
    message: ClassVar[str] = "The gateway could not complete the request."

    def __init__(self, *, retry_after_s: float | None = None) -> None:
        super().__init__(self.message)
        self.retry_after_s: int | None = (
            None if retry_after_s is None else max(1, math.ceil(retry_after_s))
        )

    def sse_error(self) -> dict[str, object]:
        """Payload of the SSE ``error`` event; the caller adds ``seq``, ``message_id``, ``ts``."""
        event: dict[str, object] = {"type": "error", "code": self.code}
        if self.retry_after_s is not None:
            event["retry_after_s"] = self.retry_after_s
        return event


class Unauthenticated(GatewayError):
    code = "unauthenticated"
    http_status = 401
    outcome = "unauthenticated"
    message = "No verified caller."


class InvalidRequest(GatewayError):
    code = "invalid_request"
    http_status = 400
    outcome = "invalid_request"
    message = "The request is malformed or exceeds the input limits."


class RequestTooLarge(GatewayError):
    """The request needs more tokens than any bucket can ever hold: retrying cannot help."""

    code = "request_too_large"
    http_status = 413
    outcome = "request_too_large"
    message = "The request needs more tokens than the caller's limit allows."


class AliasNotAllowed(GatewayError):
    code = "alias_not_allowed"
    http_status = 403
    outcome = "forbidden"
    message = "The model alias is not allowed on this route."


class NoOutsideModelKey(AliasNotAllowed):
    """The caller's department has no key for outside models, so it cannot use Claude even
    when the menu offers it (#578)."""

    message = "This department may not use outside models."


class PolicyUnavailable(GatewayError):
    code = "policy_unavailable"
    http_status = 503
    outcome = "policy_unavailable"
    message = "Gateway policy could not be read; the request was denied."


class RateLimited(GatewayError):
    code = "rate_limited"
    http_status = 429
    outcome = "rate_limited"
    message = "Token limit reached; retry later."


class RequestLimited(RateLimited):
    """POL-GW-01: too many questions this minute. Same code and outcome as the token limit."""

    message = "Request limit reached; retry later."


class UserBudgetExceeded(GatewayError):
    """The LiteLLM proxy refused: this user's monthly budget is spent (#578). The request log
    keeps the outcome ``rate_limited`` (its stored outcomes are fixed)."""

    code = "user_budget_exceeded"
    http_status = 429
    outcome = "rate_limited"
    message = "Your monthly model budget is used up."


class DepartmentBudgetExceeded(GatewayError):
    """The LiteLLM proxy refused: the department's monthly budget is spent (#578)."""

    code = "department_budget_exceeded"
    http_status = 429
    outcome = "rate_limited"
    message = "Your department's monthly model budget is used up."


class Overloaded(GatewayError):
    code = "overloaded"
    http_status = 429
    outcome = "overloaded"
    message = "The model service is busy; retry later."


class CircuitOpen(GatewayError):
    code = "model_unavailable"
    http_status = 503
    outcome = "circuit_open"
    message = "The model service is failing; requests are paused briefly."


class UpstreamTimeout(GatewayError):
    code = "model_timeout"
    http_status = 504
    outcome = "timeout"
    message = "The model did not answer in time."


class UpstreamUnavailable(GatewayError):
    code = "model_unavailable"
    http_status = 503
    outcome = "unavailable"
    message = "The model service is unavailable."


class RequestLogUnavailable(UpstreamUnavailable):
    """An outside model (Claude) is refused while the request log cannot be written: a question
    that leaves the premises must leave a record (ADR 0030). Same wire code as the model being
    unavailable, so the chat needs no change."""

    message = "Outside models are paused while the request log cannot be written."


class UpstreamBadOutput(GatewayError):
    code = "model_bad_output"
    http_status = 502
    outcome = "bad_output"
    message = "The model answered in an unexpected shape."


class UpstreamError(GatewayError):
    code = "model_error"
    http_status = 502
    outcome = "error"
    message = "The model call failed."
