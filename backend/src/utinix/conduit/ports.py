"""Ports Conduit offers (``GatewayPort``) and the ones it consumes.

Keystone, Policy and Vault have not published their ports yet, so the minimum Conduit needs from
each is stated here as a Protocol. Their real types satisfy these structurally; nothing in
Conduit changes when they land. Message, alias and event types are Cortex's, so a caller in a
sibling layer (Weave) can match ``GatewayPort`` without importing Conduit.

Every port has a fake in ``fakes.py`` with production semantics.

Owner: Conduit (Dasharatha).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable
from uuid import UUID

from utinix.cortex.ports import (
    ChatAlias,
    ChatEvent,
    ChatResult,
    LiteLLMTeam,
    Message,
    OutputSchema,
)
from utinix.vault.ports import Caller as ConnectionCaller
from utinix.vault.ports import ConnectionInfo, ToolPolicy

GENERAL_ROUTE = "general"

GatewayOutcome = Literal[
    "ok",
    "unauthenticated",
    "invalid_request",
    "request_too_large",
    "forbidden",
    "policy_unavailable",
    "rate_limited",
    "overloaded",
    "circuit_open",
    "timeout",
    "unavailable",
    "bad_output",
    "cancelled",
    "error",
]


@runtime_checkable
class Caller(Protocol):
    """The verified caller. Built only by Keystone from the session (I-2), never from a body.

    Keystone's ``Principal`` satisfies this structurally.
    """

    @property
    def user_id(self) -> str: ...

    @property
    def groups(self) -> frozenset[str]: ...

    @property
    def department(self) -> str | None: ...


@dataclass(frozen=True, slots=True)
class Route:
    """AD-GW-02: a named set of aliases callers may use. P0 has one, ``general``, read-only."""

    name: str
    aliases: frozenset[ChatAlias]


@dataclass(frozen=True, slots=True)
class GatewayRequestRecord:
    """One request-log row (AD-GW-10). Numbers, enums and an HMAC: never content (I-1).

    Written for every request that names a caller, including denied ones, so the console can
    show who was shed and why.
    """

    request_id: UUID
    started_at: datetime  # timezone-aware UTC
    route: str
    alias: str
    model: str | None  # the served model id, known only after Cortex finishes
    user_hmac: str
    department: str | None
    reserved_tokens: int
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    first_token_ms: int | None
    outcome: GatewayOutcome
    # The chat answer this call served (Weave's message id; Shield's request_id). An id only,
    # never content (I-1). None for calls outside a chat answer. Traces join on it (#560).
    message_id: UUID | None = None
    # ADR 0033 (#579): who served it, what it cost at the catalogue price, and LiteLLM's call id.
    provider: str | None = None  # "local" (our vLLM) or the outside provider, e.g. "anthropic"
    cost_inr: float | None = None  # None when the catalogue has no price for the alias
    litellm_call_id: str | None = None  # None with the direct engine


@dataclass(frozen=True, slots=True)
class AliasPricing:
    """Who serves an alias and its catalogue price in rupees per million tokens (ADR 0033).

    Built from Cortex's catalogue at start-up; Conduit only multiplies. A price of None means the
    catalogue sets none: the row's cost is then NULL, never a guess.
    """

    provider: str
    input_per_mtok: float | None = None
    output_per_mtok: float | None = None

    def cost_inr(self, prompt_tokens: int, completion_tokens: int) -> float | None:
        if self.input_per_mtok is None or self.output_per_mtok is None:
            return None
        rupees = prompt_tokens * self.input_per_mtok + completion_tokens * self.output_per_mtok
        return round(rupees / 1_000_000, 4)


class PricingLookup(Protocol):
    """The provider and price for an alias, or None when the catalogue does not know it."""

    def __call__(self, alias: str) -> AliasPricing | None: ...


class Clock(Protocol):
    """Time source. Injected so limits are testable without sleeping."""

    def monotonic(self) -> float: ...

    def now(self) -> datetime:
        """Timezone-aware UTC wall time."""
        ...


class GatewayPolicyPort(Protocol):
    """``policy.get("gateway.*", scope)`` from Policy (Kartick).

    Values change only through an approved four-eyes ChangeRequest (I-9). Raises on any failure;
    Conduit treats every failure as a denial.
    """

    async def get(self, key: str, scope: str) -> Mapping[str, object]: ...


class LiteLLMAdminPort(Protocol):
    """The LiteLLM proxy's team and key admin, as the department sync uses it (#577).

    Implemented by ``utinix.cortex.litellm_admin.LiteLLMAdminClient`` with the master key, which
    only the sync job holds. Keys returned by ``create_key`` are secrets: never logged.
    """

    async def teams(self) -> list[LiteLLMTeam]: ...

    async def create_team(
        self, alias: str, models: Sequence[str], max_budget: float, budget_duration: str
    ) -> str: ...

    async def update_team(
        self, team_id: str, models: Sequence[str], max_budget: float, budget_duration: str
    ) -> None: ...

    async def delete_teams(self, team_ids: Sequence[str]) -> None: ...

    async def create_key(self, team_id: str, alias: str) -> str: ...

    async def delete_keys(self, aliases: Sequence[str]) -> None: ...


class DepartmentKeys(Protocol):
    """Each department's LiteLLM virtual keys (#578; written by the #577 sync job).

    ``external`` asks for the key of the department's outside-model team (Claude). ``None``
    means the department has no such key. Keys are secrets: never logged, never in a record.
    """

    def key_for(self, department: str | None, *, external: bool) -> str | None: ...

    def coverage(self) -> Mapping[str, KeyCoverage]:
        """Which departments hold which keys, by lower-case department name. Never the keys:
        the admin console shows whether a key exists, not what it is (I-1)."""
        ...


@dataclass(frozen=True, slots=True)
class KeyCoverage:
    """Whether a department has a key for our own models and one for outside models."""

    internal: bool
    external: bool


class GatewayRequestSink(Protocol):
    """Where request-log rows go: Vault's ``GatewayRequestRepository`` (Indra)."""

    async def write(self, record: GatewayRequestRecord) -> None: ...


@runtime_checkable
class GatewayFailure(Protocol):
    """What a sibling layer needs from a gateway error, without importing Conduit (ADR 0012).

    Weave and Conduit are independent layers, so Weave cannot import ``GatewayError``. Every
    ``GatewayError`` satisfies this Protocol; Weave declares the same one in its own ports,
    checks a caught exception with ``isinstance`` and sends ``sse_error()`` as the SSE ``error``
    event, re-raising anything else.
    """

    @property
    def code(self) -> str: ...

    @property
    def retry_after_s(self) -> int | None: ...

    def sse_error(self) -> dict[str, object]: ...


@runtime_checkable
class GatewayPort(Protocol):
    """The single front door for chat generation (offered to Weave).

    Admission failures raise a ``GatewayError`` before the first event; upstream failures raise
    one mid-stream. The stream yields Cortex's events unchanged: text, then one ``Finished``.

    ``new_question`` (POL-GW-01): an answer call counts as one question against the user's
    per-minute limit. A caller that tries again for the same question (Weave regenerates an
    answer that failed its checks) passes ``False``, so one question is counted once.

    ``message_id`` names the chat answer the call serves; it is only stored on the request log.
    """

    def stream(  # noqa: PLR0913 - GatewayPort's keyword options
        self,
        caller: Caller,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
        new_question: bool = True,
        message_id: UUID | None = None,
    ) -> AsyncIterator[ChatEvent]: ...

    async def complete(  # noqa: PLR0913 - GatewayPort's keyword options
        self,
        caller: Caller,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
        new_question: bool = True,
        message_id: UUID | None = None,
    ) -> ChatResult: ...


# ---------------------------------------------------------------------------
# Connector tool-call gate (issue #170, ADR 0021)
#
# When the model wants to call a connector tool, Conduit decides allow / ask / deny from the
# per-tool policy and the connection's live state (status + token epoch). It makes the decision
# only; Relay performs the outbound call once allowed (the httpx wall keeps HTTP out of Conduit).
# `ConnectionCaller`, `ConnectionInfo` and `ToolPolicy` are Vault's published types
# (migrations 0016/0017/0018, issue #268). Conduit reads them; it defines none of its own.
# ---------------------------------------------------------------------------

ToolDecision = Literal["allow", "ask", "deny"]
ToolDenyReason = Literal[
    "blocked_by_admin",  # an admin blocked this tool for everyone
    "blocked",  # the user blocked this tool
    "policy_unavailable",  # the policy could not be read (fail closed)
    "not_found",  # no such connection, not visible, or someone else's personal connection
    "connection_mismatch",  # the connection belongs to a different connector than the call
    "revoked",  # the connection was revoked
    "not_connected",  # expired or errored, not usable
    "epoch_stale",  # revoked/reconnected since the plan was authorized (fail closed)
    "unavailable",  # the connection store could not be read (fail closed)
]


@dataclass(frozen=True, slots=True)
class ToolCall:
    """A model's request to use one connector tool."""

    connector_id: UUID
    connection_id: UUID
    tool: str
    epoch: int | None = None  # the token epoch the plan was authorized under, if any


@dataclass(frozen=True, slots=True)
class ToolGateResult:
    """Conduit's admission decision for a tool call. `ask` means the UI must confirm first."""

    decision: ToolDecision
    reason: ToolDenyReason | None = None
    epoch: int | None = None  # the connection's current epoch at decision time

    @property
    def allowed(self) -> bool:
        return self.decision == "allow"


class ToolPolicyLookup(Protocol):
    """The read slice of Vault's `ToolPolicyStore` the gate uses (migration 0018, #268).

    `policy()` returns the *effective* policy for the caller: `blockedByAdmin` when an admin
    or a switched-off connector blocks the tool, else the caller's own setting, else `None`
    (nothing set or the connector not visible), on which the gate denies (fail closed). Vault's
    real `ToolPolicyStore` and its `FakeToolPolicyStore` both satisfy this.
    """

    async def policy(
        self, caller: ConnectionCaller, connector_id: UUID, tool: str
    ) -> ToolPolicy | None: ...


class ConnectionLookup(Protocol):
    """The slice of Vault's `ConnectionStore` the gate reads. The real store satisfies it."""

    async def get(self, caller: ConnectionCaller, connection_id: UUID) -> ConnectionInfo | None: ...
