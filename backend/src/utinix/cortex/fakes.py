"""Deterministic fakes for every Cortex port. Unit tests use these; never a model server."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from utinix.cortex.ports import (
    CallTag,
    ChatAlias,
    ChatEvent,
    ChatResult,
    Finished,
    Message,
    OcrReader,
    OutputSchema,
    RerankHit,
    TextDelta,
    Usage,
    Vector,
)


@dataclass
class FakeChatModel:
    """Replays scripted replies in order; falls back to ``default`` when the script runs out."""

    script: list[str] = field(default_factory=list[str])
    default: str = "ok"
    calls: list[tuple[ChatAlias, tuple[Message, ...], OutputSchema | None]] = field(
        default_factory=list[tuple[ChatAlias, tuple[Message, ...], OutputSchema | None]]
    )
    tags: list[CallTag | None] = field(default_factory=list["CallTag | None"])  # one per call

    def _next(self) -> str:
        return self.script.pop(0) if self.script else self.default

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
        del max_tokens, on_call_id  # the fake is the direct engine: no proxy, no call id
        self.calls.append((alias, tuple(messages), output))
        self.tags.append(tag)
        text = self._next()
        for piece in re.findall(r"\S+\s*|\s+", text):
            yield TextDelta(piece)
        yield Finished(
            finish_reason="stop",
            usage=Usage(
                prompt_tokens=sum(len(m.content.split()) for m in messages),
                completion_tokens=len(text.split()),
            ),
            model=f"fake-{alias.value}",
        )

    async def complete(
        self,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
        tag: CallTag | None = None,
    ) -> ChatResult:
        parts: list[str] = []
        finished: Finished | None = None
        async for event in self.stream(
            alias, messages, output=output, max_tokens=max_tokens, tag=tag
        ):
            if isinstance(event, TextDelta):
                parts.append(event.text)
            else:
                finished = event
        if finished is None:  # pragma: no cover - stream always ends with Finished
            raise RuntimeError("fake stream ended without Finished")
        return ChatResult("".join(parts), finished.finish_reason, finished.usage, finished.model)


@dataclass
class FakeEmbedder:
    """Unit-length vectors derived from a hash of the text: same text, same vector."""

    dim: int = 16

    async def embed(
        self, texts: Sequence[str], *, kind: Literal["query", "document"]
    ) -> list[Vector]:
        del kind
        out: list[Vector] = []
        for text in texts:
            digest = hashlib.sha256(text.encode()).digest()
            raw = [(digest[i % len(digest)] - 127.5) / 127.5 for i in range(self.dim)]
            norm = math.sqrt(sum(x * x for x in raw)) or 1.0
            out.append(tuple(x / norm for x in raw))
        return out


@dataclass
class FakeReranker:
    """Scores by word overlap with the query, so tests can predict the order."""

    async def rerank(
        self, query: str, documents: Sequence[str], *, top_n: int | None = None
    ) -> list[RerankHit]:
        q = set(re.findall(r"\w+", query.lower()))
        hits = [
            RerankHit(i, len(q & set(re.findall(r"\w+", d.lower()))) / (len(q) or 1))
            for i, d in enumerate(documents)
        ]
        hits.sort(key=lambda h: (-h.score, h.index))
        return hits[:top_n] if top_n is not None else hits


@dataclass
class FakeOcrReader:
    """Answers from a script keyed by reader; an exception in it is raised. Calls are kept."""

    replies: dict[str, object] = field(default_factory=dict[str, object])
    calls: list[tuple[str, str, int]] = field(default_factory=list[tuple[str, str, int]])

    async def read(self, image: bytes, *, reader: OcrReader, media_type: str) -> object:
        self.calls.append((reader, media_type, len(image)))
        reply = self.replies.get(reader)
        if isinstance(reply, Exception):
            raise reply
        return reply
