"""Shared Conduit fixtures: a scriptable Cortex stand-in and a gateway wired to fakes."""

from __future__ import annotations

import asyncio
import io
import json
import logging
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

import pytest

from utinix.conduit.api import Gateway
from utinix.conduit.config import GatewayConfig
from utinix.conduit.fakes import FakeClock, FakePolicy, FakeRequestSink
from utinix.conduit.ports import (
    DepartmentKeys,
    GatewayRequestRecord,
    GatewayRequestSink,
    PricingLookup,
)
from utinix.cortex.errors import CortexError
from utinix.cortex.ports import (
    CallTag,
    ChatAlias,
    ChatEvent,
    ChatResult,
    Finished,
    Message,
    OutputSchema,
    TextDelta,
    Usage,
)
from utinix.pulse.logs import configure_logging

KEY = b"conduit-test-hmac-key-0123456789abcdef"


@dataclass
class ScriptedModel:
    """Implements ``ChatModelPort``. Streams ``texts`` then one ``Finished``, as Cortex does.

    ``gate`` holds the stream before delta number ``gate_at`` (0 = before any output);
    ``fail`` is raised before delta number ``fail_at``; ``finish = False`` ends without a
    ``Finished``. ``started`` fires once ``started_target`` streams are running.
    """

    texts: list[str] = field(default_factory=lambda: ["Hello ", "there"])
    usage: Usage = field(default_factory=lambda: Usage(prompt_tokens=40, completion_tokens=2))
    finish: bool = True
    finish_reason: str = "stop"
    call_id: str | None = None  # LiteLLM's x-litellm-call-id, as Cortex reports it
    fail: CortexError | Exception | None = None
    fail_at: int = 0
    gate: asyncio.Event | None = None
    gate_at: int = 0
    started_target: int = 0
    started: asyncio.Event = field(default_factory=asyncio.Event)
    calls: list[tuple[ChatAlias, int | None]] = field(
        default_factory=list[tuple[ChatAlias, int | None]]
    )
    running: int = 0
    closed: int = 0
    tags: list[CallTag | None] = field(default_factory=list["CallTag | None"])

    async def stream(  # noqa: PLR0913 - ChatModelPort's keyword options
        self,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
        tag: CallTag | None = None,
        on_call_id: Callable[[str], None] | None = None,
    ) -> AsyncIterator[ChatEvent]:
        del messages, output
        self.calls.append((alias, max_tokens))
        self.tags.append(tag)
        if self.call_id is not None and on_call_id is not None:
            on_call_id(self.call_id)  # as Cortex does: from the reply headers, before any text
        self.running += 1
        if self.running == self.started_target:
            self.started.set()
        try:
            for i, text in enumerate(self.texts):
                await self._checkpoint(i)
                yield TextDelta(text)
            await self._checkpoint(len(self.texts))
            if self.finish:
                yield Finished(
                    self.finish_reason, self.usage, f"fake-{alias.value}", call_id=self.call_id
                )
        finally:
            self.closed += 1

    async def _checkpoint(self, index: int) -> None:
        if self.gate is not None and index == self.gate_at:
            await self.gate.wait()
        if self.fail is not None and index == self.fail_at:
            raise self.fail

    async def complete(
        self,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
        tag: CallTag | None = None,
    ) -> ChatResult:  # pragma: no cover - the gateway builds complete() on stream()
        raise NotImplementedError


@dataclass
class SlowSink:
    """Implements ``GatewayRequestSink``. Suspends on every write, as a database client does."""

    records: list[GatewayRequestRecord] = field(default_factory=list[GatewayRequestRecord])
    hang: bool = False

    async def write(self, record: GatewayRequestRecord) -> None:
        await asyncio.sleep(0)  # a bare yield to the loop, like waiting on a socket
        if self.hang:
            await asyncio.Event().wait()
        self.records.append(record)


type MakeGateway = Callable[..., Gateway]


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def policy() -> FakePolicy:
    return FakePolicy.with_limits()


@pytest.fixture
def sink() -> FakeRequestSink:
    return FakeRequestSink()


@pytest.fixture
def model() -> ScriptedModel:
    return ScriptedModel()


@pytest.fixture
def make_gateway(
    clock: FakeClock, policy: FakePolicy, sink: FakeRequestSink, model: ScriptedModel
) -> MakeGateway:
    def build(
        *,
        request_sink: GatewayRequestSink | None = None,
        keys: DepartmentKeys | None = None,
        pricing: PricingLookup | None = None,
        **config: Any,
    ) -> Gateway:
        return Gateway(
            GatewayConfig(hmac_key=KEY, **config),
            model=model,
            policy=policy,
            sink=request_sink or sink,
            clock=clock,
            keys=keys,
            pricing=pricing,
        )

    return build


@pytest.fixture
def pulse_log() -> Iterator[io.StringIO]:
    """Route logging through Pulse's real JSON pipeline (with its content filter)."""
    stream = io.StringIO()
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    configure_logging("utinix-test", level=logging.INFO, stream=stream)
    yield stream
    for h in list(root.handlers):
        root.removeHandler(h)
    for h in saved[0]:
        root.addHandler(h)
    root.setLevel(saved[1])
    logging.getLogger("uvicorn.access").disabled = False


def log_lines(stream: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(x) for x in stream.getvalue().splitlines() if x.strip()]
