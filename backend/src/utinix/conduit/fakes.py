"""In-memory fakes for every Conduit port, with production semantics.

Unit tests in Conduit and in other layers use these. Behaviour that differs from production is a
bug here.

Owner: Conduit (Dasharatha).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from utinix.conduit.errors import GatewayError, Unauthenticated
from utinix.conduit.internal.limits import LIMITS_KEY
from utinix.conduit.ports import Caller, GatewayRequestRecord
from utinix.cortex.fakes import FakeChatModel
from utinix.cortex.ports import (
    ChatAlias,
    ChatEvent,
    ChatModelPort,
    ChatResult,
    Finished,
    Message,
    OutputSchema,
    TextDelta,
)


@dataclass
class FakeClock:
    """Implements ``Clock``. Time moves only when a test calls ``advance``."""

    mono: float = 1_000.0
    wall: datetime = datetime(2026, 1, 1, tzinfo=UTC)

    def monotonic(self) -> float:
        return self.mono

    def now(self) -> datetime:
        return self.wall

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("time only moves forward")
        self.mono += seconds
        self.wall += timedelta(seconds=seconds)


@dataclass(frozen=True, slots=True)
class FakeCaller:
    """Implements ``Caller``. Stands in for Keystone's ``Principal``."""

    user_id: str
    groups: frozenset[str] = frozenset()
    department: str | None = None


def _limits(
    user_tpm: int, user_burst: int, department_tpm: int, department_burst: int, user_rpm: int
) -> dict[str, object]:
    return {
        "user_tokens_per_minute": user_tpm,
        "user_burst_tokens": user_burst,
        "department_tokens_per_minute": department_tpm,
        "department_burst_tokens": department_burst,
        "user_requests_per_minute": user_rpm,
    }


@dataclass
class FakePolicy:
    """Implements ``GatewayPolicyPort``. Serves ``gateway.limits``; any other key is unknown.

    ``overrides`` maps a scope (``department:<name>``) to its own limits. Set ``broken = True``
    to simulate a policy store outage, ``hang = True`` for one that never answers.
    """

    limits: Mapping[str, object] = field(
        default_factory=lambda: _limits(100_000, 100_000, 1_000_000, 1_000_000, 30)
    )
    overrides: dict[str, Mapping[str, object]] = field(
        default_factory=dict[str, Mapping[str, object]]
    )
    broken: bool = False
    hang: bool = False
    calls: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    @classmethod
    def with_limits(
        cls,
        *,
        user_tpm: int = 100_000,
        user_burst: int = 100_000,
        department_tpm: int = 1_000_000,
        department_burst: int = 1_000_000,
        user_rpm: int = 30,
    ) -> FakePolicy:
        return cls(limits=_limits(user_tpm, user_burst, department_tpm, department_burst, user_rpm))

    async def get(self, key: str, scope: str) -> Mapping[str, object]:
        self.calls.append((key, scope))
        if self.hang:
            await asyncio.Event().wait()
        if self.broken:
            raise ConnectionError("policy store down")
        if key != LIMITS_KEY:
            raise LookupError(key)
        return self.overrides.get(scope, self.limits)


@dataclass
class FakeRequestSink:
    """Implements ``GatewayRequestSink``. Set ``broken = True`` to simulate a storage error."""

    records: list[GatewayRequestRecord] = field(default_factory=list[GatewayRequestRecord])
    broken: bool = False

    async def write(self, record: GatewayRequestRecord) -> None:
        if self.broken:
            raise ConnectionError("request log store down")
        self.records.append(record)


def _verified(caller: object) -> bool:
    return isinstance(caller, Caller) and bool(caller.user_id.strip())


@dataclass
class FakeGateway:
    """Implements ``GatewayPort`` over a chat model, with no limits.

    For layers that call the gateway (Weave): set ``deny`` to make every call fail with that
    error before the first event, as a real admission failure would.
    """

    model: ChatModelPort = field(default_factory=FakeChatModel)
    deny: GatewayError | None = None
    calls: list[tuple[str, ChatAlias]] = field(default_factory=list[tuple[str, ChatAlias]])
    # ``new_question`` of each call, in order, for tests of who counts a question (POL-GW-01).
    questions: list[bool] = field(default_factory=list[bool])
    # One entry per call: the chat message id it was given (#560), None when there was none.
    message_ids: list[UUID | None] = field(default_factory=list["UUID | None"])

    async def stream(  # noqa: PLR0913 - GatewayPort's keyword options
        self,
        caller: Caller,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
        new_question: bool = True,
        message_id: UUID | None = None,
    ) -> AsyncIterator[ChatEvent]:
        if not _verified(caller):
            raise Unauthenticated
        self.calls.append((caller.user_id, alias))
        self.questions.append(new_question)
        self.message_ids.append(message_id)
        if self.deny is not None:
            raise self.deny
        async for event in self.model.stream(alias, messages, output=output, max_tokens=max_tokens):
            yield event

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
        if finished is None:
            raise RuntimeError("fake stream ended without Finished")
        return ChatResult("".join(parts), finished.finish_reason, finished.usage, finished.model)


# The tool-call gate's `ToolPolicyLookup` is a read slice of Vault's `ToolPolicyStore`; its fake
# is `utinix.vault.fakes.FakeToolPolicyStore` (migration 0018 semantics). Conduit keeps none of
# its own, so the gate is tested against the same effective-policy rules production uses.
