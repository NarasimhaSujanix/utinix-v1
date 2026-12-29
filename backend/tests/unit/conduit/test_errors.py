"""Gateway errors: stable wire codes, whole-second retries, SSE events that match the contract."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from utinix.conduit.errors import (
    AliasNotAllowed,
    CircuitOpen,
    DepartmentBudgetExceeded,
    GatewayError,
    InvalidRequest,
    NoOutsideModelKey,
    Overloaded,
    PolicyUnavailable,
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
from utinix.conduit.ports import GatewayFailure

SSE_SCHEMA = Path(__file__).resolve().parents[4] / "contracts" / "sse" / "events.schema.json"

# The wire contract with Weave and the UI: changing a row is a breaking change.
WIRE: dict[type[GatewayError], tuple[str, int]] = {
    Unauthenticated: ("unauthenticated", 401),
    InvalidRequest: ("invalid_request", 400),
    RequestTooLarge: ("request_too_large", 413),
    AliasNotAllowed: ("alias_not_allowed", 403),
    NoOutsideModelKey: ("alias_not_allowed", 403),  # #578: no outside key
    PolicyUnavailable: ("policy_unavailable", 503),
    RateLimited: ("rate_limited", 429),
    RequestLimited: ("rate_limited", 429),  # same code: the chat shows the same "retry in N s"
    UserBudgetExceeded: ("user_budget_exceeded", 429),
    DepartmentBudgetExceeded: ("department_budget_exceeded", 429),
    Overloaded: ("overloaded", 429),
    CircuitOpen: ("model_unavailable", 503),
    UpstreamTimeout: ("model_timeout", 504),
    UpstreamUnavailable: ("model_unavailable", 503),
    RequestLogUnavailable: ("model_unavailable", 503),  # the chat shows "try again"
    UpstreamBadOutput: ("model_bad_output", 502),
    UpstreamError: ("model_error", 502),
}


@pytest.mark.parametrize("cls", list(WIRE))
def test_wire_code_and_status_are_stable(cls: type[GatewayError]) -> None:
    err = cls()
    assert (err.code, err.http_status) == WIRE[cls]
    assert str(err) == cls.message
    assert err.retry_after_s is None


@pytest.mark.parametrize(
    ("given", "sent"), [(0.0, 1), (0.2, 1), (1.0, 1), (2.0, 2), (2.01, 3), (41.5, 42)]
)
def test_retry_after_is_whole_seconds_rounded_up_and_at_least_one(given: float, sent: int) -> None:
    assert RateLimited(retry_after_s=given).retry_after_s == sent


@pytest.mark.parametrize("err", [Overloaded(retry_after_s=2), RateLimited(), UpstreamError()])
def test_sse_error_event_matches_the_contract(err: GatewayError) -> None:
    schema = json.loads(SSE_SCHEMA.read_text(encoding="utf-8"))
    event = {**err.sse_error(), "seq": 3, "message_id": "m-1", "ts": "2026-01-01T00:00:00Z"}

    validator: Any = Draft202012Validator(schema)  # jsonschema's stubs leave iter_errors untyped
    errors: list[Any] = list(validator.iter_errors(event))
    assert [e.message for e in errors] == []
    assert event["code"] == err.code
    assert ("retry_after_s" in event) == (err.retry_after_s is not None)


def test_model_timeout_and_bad_output_payloads_are_stable_for_weave() -> None:
    """Pinned for Weave integration: gateway failure codes are matched structurally."""
    assert UpstreamTimeout().sse_error() == {"type": "error", "code": "model_timeout"}
    assert UpstreamBadOutput().sse_error() == {"type": "error", "code": "model_bad_output"}


@pytest.mark.parametrize("cls", list(WIRE))
def test_every_error_crosses_the_layer_wall_structurally(cls: type[GatewayError]) -> None:
    err: GatewayFailure = cls(retry_after_s=3)

    assert isinstance(err, GatewayFailure)
    assert err.sse_error()["code"] == err.code
