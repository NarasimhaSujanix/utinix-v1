"""The only HTTP client to model servers: vLLM's OpenAI-compatible API, addressed by alias.

Rules this client keeps:
- Every call has a deadline. Chat has two: first visible token, then the whole answer.
- No automatic retries for generation: a retry doubles load exactly when the box is busy.
- Load shedding (429/503) surfaces as ``ModelOverloaded`` with the server's retry hint.
- Hidden reasoning is dropped on the floor; it is never returned, stored or logged.
- Telemetry carries numbers and ids only (I-1). Prompt and answer text never leave this module
  except as the return value.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from collections.abc import AsyncIterator, Callable, Generator, Mapping, Sequence
from typing import Any, Literal, cast

import httpx

from utinix.cortex.catalogue import Alias, Catalogue, External, Server, ServerKind
from utinix.cortex.errors import (
    BudgetExceeded,
    CortexError,
    InvalidModelOutput,
    ModelOverloaded,
    ModelTimeout,
    ModelUnavailable,
    UnknownAlias,
)
from utinix.cortex.ports import (
    CallObserver,
    CallRecord,
    CallTag,
    ChatAlias,
    ChatEvent,
    ChatResult,
    Finished,
    Message,
    Outcome,
    OutputSchema,
    RerankHit,
    TextDelta,
    Usage,
    Vector,
)
from utinix.cortex.telemetry import PulseObserver

_QWEN3_RERANK_PREFIX = (
    "<|im_start|>system\nJudge whether the Document meets the requirements based on the Query "
    'and the Instruct provided. Note that the answer can only be "yes" or "no".<|im_end|>\n'
    "<|im_start|>user\n"
)
_QWEN3_RERANK_SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
_DEFAULT_RERANK_INSTRUCTION = (
    "Given a staff question about utility policy, judge whether the passage answers it"
)
_EMBED_BATCH = 128
# Chat-template control tokens (<|im_end|> and friends). A passage containing them could rewrite
# the hand-built Qwen3 rerank prompt around it and inflate its own score, so they are removed.
_SPECIAL_TOKEN = re.compile(r"<\|[^|<>]{1,40}\|>")
# Finish reasons that mean the model ended the answer itself (stop) or hit the token cap (length).
_COMPLETE = frozenset({"stop", "length"})
# LiteLLM names each call in a reply header (ADR 0033). Kept only if it is a plain opaque id.
_CALL_ID_HEADER = "x-litellm-call-id"
_CALL_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")

type _Json = dict[str, Any]


def _connect_timeout() -> httpx.Timeout:
    # Read deadlines are enforced per call below; httpx only bounds connecting and writing.
    return httpx.Timeout(connect=2.0, read=None, write=10.0, pool=5.0)


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def _raise_for_status(response: httpx.Response, server: str) -> None:
    if response.status_code < 400:
        return
    if response.status_code in (429, 503):
        raise ModelOverloaded(
            f"{server} shed load ({response.status_code})", retry_after_s=_retry_after(response)
        )
    # The body may echo the prompt, so only the status code is kept.
    raise CortexError(f"{server} answered HTTP {response.status_code}")


def _budget_error(response: httpx.Response, server: str, tag: CallTag) -> BudgetExceeded | None:
    """The proxy's spent-budget refusal (#578), or ``None`` for any other 422.

    LiteLLM answers ``{"error": {"type": "budget_exceeded", "message": ...}}``. The message names
    whose budget it was; only that is read, and none of it is kept (it names the user's tag).
    """
    try:
        payload: object = response.json()
    except ValueError:
        return None
    error = cast(dict[str, object], payload).get("error") if isinstance(payload, dict) else None
    if not isinstance(error, dict):
        return None
    fields = cast(dict[str, object], error)
    if fields.get("type") != "budget_exceeded":
        return None
    message = fields.get("message")
    named_user = isinstance(message, str) and (tag.user in message or "End User" in message)
    scope = "user" if named_user else "department"
    return BudgetExceeded(f"{server}: the {scope} budget is spent", scope=scope)


def _lost_upstream(error: object) -> bool:
    """An in-band error from the LiteLLM proxy saying its connection to vLLM failed.

    Measured on Spark A (LiteLLM 1.112.1): when vLLM drops mid-answer, the proxy sends
    ``{"error": {"message": "litellm.APIConnectionError: ...", "code": "500"}}`` and then
    ``[DONE]``, rather than breaking the connection the way vLLM does. Only the prefix is read.
    """
    message = cast(dict[str, object], error).get("message") if isinstance(error, dict) else None
    return isinstance(message, str) and message.startswith("litellm.APIConnectionError")


class _ProxyBearer(httpx.Auth):
    """``Authorization: Bearer <key>`` on requests to one origin (scheme, host, port) only."""

    def __init__(self, url: str, key: str) -> None:
        self._origin = _origin(httpx.URL(url))
        self._header = f"Bearer {key}"

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response]:
        # A department's own key, set on the call (#578), wins over the default key.
        if _origin(request.url) == self._origin and "Authorization" not in request.headers:
            request.headers["Authorization"] = self._header
        yield request


def _origin(url: httpx.URL) -> tuple[str, str, int | None]:
    return (url.scheme, url.host, url.port or {"http": 80, "https": 443}.get(url.scheme))


class VLLMCortex:
    """Implements ``ChatModelPort``, ``EmbedderPort`` and ``RerankerPort`` against Forge."""

    def __init__(
        self,
        catalogue: Catalogue,
        *,
        http: httpx.AsyncClient | None = None,
        observer: CallObserver | None = None,
        proxy_auth: tuple[str, str] | None = None,
    ) -> None:
        """``proxy_auth`` is ``(base URL, key)`` of the LiteLLM proxy (ADR 0027).

        Requests to that origin carry ``Authorization: Bearer <key>``; no other server sees it.
        """
        self._cat = catalogue
        auth: httpx.Auth | None = None
        self._proxy_origin: tuple[str, str, int | None] | None = None
        if proxy_auth is not None:
            url, key = proxy_auth
            if not key:
                raise ValueError("proxy_auth needs a non-empty key")
            auth = _ProxyBearer(url, key)
            self._proxy_origin = _origin(httpx.URL(url))
        self._http = http or httpx.AsyncClient(
            timeout=_connect_timeout(),
            limits=httpx.Limits(max_connections=128, max_keepalive_connections=32),
        )
        if auth is not None:
            self._http.auth = auth
        self._owns_http = http is None
        self._observer = observer or PulseObserver()

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    # ------------------------------------------------------------------ helpers
    def _resolve(self, alias: str, kind: ServerKind) -> tuple[str, Server | External, Alias]:
        try:
            name, server, cfg = self._cat.server_for(alias)
        except CortexError as exc:
            raise UnknownAlias(str(exc)) from exc
        if server.kind is not kind:
            raise UnknownAlias(f"alias {alias!r} is not a {kind} alias")
        return name, server, cfg

    def _record(self, **fields: Any) -> None:
        self._observer.record(CallRecord(**fields))

    async def ready(self) -> dict[str, bool]:
        """Health of every server. A server warming up (first ~25 s JIT) reports False."""
        out: dict[str, bool] = {}
        for name in self._cat.production_servers:  # candidates are not Cortex's
            try:
                r = await self._http.get(f"{self._cat.base_url(name)}/health", timeout=2.0)
                out[name] = r.status_code == 200
            except httpx.HTTPError:
                out[name] = False
        return out

    # ------------------------------------------------------------------ chat
    def _via_proxy(self, url: str) -> bool:
        return self._proxy_origin is not None and _origin(httpx.URL(url)) == self._proxy_origin

    def _chat_body(
        self,
        name: str,
        cfg: Alias,
        messages: Sequence[Message],
        output: OutputSchema | None,
        max_tokens: int | None,
    ) -> _Json:
        body: _Json = {
            "model": name,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if not self._cat.is_external(name):
            # vLLM's own field; an external model through the proxy gets plain OpenAI fields only
            # (the catalogue refuses a thinking alias on an external model).
            body["chat_template_kwargs"] = {"enable_thinking": cfg.thinking}
        limit = max_tokens if max_tokens is not None else cfg.max_tokens
        if cfg.thinking and cfg.thinking_budget is not None:
            if limit is not None and limit <= cfg.thinking_budget:
                # Hidden thinking would use every token and the caller would get an empty answer.
                msg = (
                    f"{name}: max_tokens {limit} must exceed thinking_budget {cfg.thinking_budget}"
                )
                raise ValueError(msg)
            body["thinking_token_budget"] = cfg.thinking_budget
        if limit is not None:
            body["max_tokens"] = min(limit, cfg.max_tokens) if cfg.max_tokens else limit
        if cfg.temperature is not None:
            body["temperature"] = cfg.temperature
        if cfg.top_p is not None:
            body["top_p"] = cfg.top_p
        if output is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": output.name, "schema": dict(output.schema), "strict": True},
            }
        return body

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
        name, _server, cfg = self._resolve(alias.value, ServerKind.CHAT)
        url = f"{self._cat.base_url(name)}/v1/chat/completions"
        body = self._chat_body(name, cfg, messages, output, max_tokens)
        # The tag goes to the LiteLLM proxy only (#578): its user field and the department key.
        proxy_tag = tag if self._via_proxy(url) else None
        headers: dict[str, str] = {}
        if proxy_tag is not None:
            body["user"] = proxy_tag.user
            if proxy_tag.key:
                headers["Authorization"] = f"Bearer {proxy_tag.key}"
        # httpx's read timeout bounds the wait for headers and any single silent gap;
        # _StreamState bounds first visible token and the whole answer.
        timeout = httpx.Timeout(connect=2.0, read=cfg.first_token_timeout_s, write=10.0, pool=5.0)
        state = _StreamState(name, cfg.first_token_timeout_s, cfg.total_timeout_s)
        outcome: Outcome = "error"
        call_id: str | None = None
        try:
            async with self._http.stream(
                "POST", url, json=body, headers=headers, timeout=timeout
            ) as response:
                # Read before any status check: a refused or failed proxy reply (429, 502,
                # a spent budget) is still in LiteLLM's spend log under this id (#579, #584).
                call_id = _call_id(response.headers)
                if call_id is not None and on_call_id is not None:
                    on_call_id(call_id)  # before any text: a cut stream still keeps it
                if response.status_code == 422 and proxy_tag is not None:
                    await response.aread()
                    budget = _budget_error(response, name, proxy_tag)
                    if budget is not None:
                        raise budget
                _raise_for_status(response, name)
                async for chunk in state.chunks(response.aiter_lines()):
                    for text in state.apply(chunk):
                        yield TextDelta(text)
            state.check_complete()
            outcome = "ok"
            yield Finished(state.finish_reason, state.usage, state.model, call_id=call_id)
        except (GeneratorExit, asyncio.CancelledError):
            # The caller stopped reading or its task was cancelled (user closed the stream);
            # closing the HTTP stream aborts the vLLM job.
            outcome = "cancelled"
            raise
        except (TimeoutError, httpx.TimeoutException) as exc:
            outcome = "timeout"
            raise ModelTimeout(f"{name}: deadline exceeded") from exc
        except httpx.TransportError as exc:
            outcome = "unavailable"
            raise ModelUnavailable(f"{name}: {type(exc).__name__}") from exc
        except CortexError as exc:
            outcome = exc.outcome
            raise
        finally:
            self._record(
                alias=alias.value,
                model=state.model,
                outcome=outcome,
                latency_ms=state.elapsed_ms(),
                first_token_ms=state.first_token_ms,
                prompt_tokens=state.usage.prompt_tokens,
                completion_tokens=state.usage.completion_tokens,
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
        if finished is None:  # pragma: no cover - stream always ends with Finished or raises
            raise InvalidModelOutput("stream ended without a finish event")
        text = "".join(parts)
        if output is not None:
            if finished.finish_reason == "length":
                raise InvalidModelOutput(f"{alias.value}: output cut at max_tokens")
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                raise InvalidModelOutput(f"{alias.value}: output is not valid JSON") from exc
        return ChatResult(text, finished.finish_reason, finished.usage, finished.model)

    # ------------------------------------------------------------------ embeddings
    async def embed(
        self, texts: Sequence[str], *, kind: Literal["query", "document"]
    ) -> list[Vector]:
        if not texts:
            return []
        name, _server, cfg = self._resolve("embed", ServerKind.EMBED)
        inputs = [
            f"{cfg.query_instruction}{t}" if kind == "query" and cfg.query_instruction else t
            for t in texts
        ]
        vectors: list[Vector] = []
        start = time.monotonic()
        outcome: Outcome = "error"
        try:
            for i in range(0, len(inputs), _EMBED_BATCH):
                batch = inputs[i : i + _EMBED_BATCH]
                payload = await self._post_json(
                    name,
                    "/v1/embeddings",
                    {"model": name, "input": batch, "encoding_format": "float"},
                    cfg.total_timeout_s,
                )
                vectors.extend(_unit_vectors(name, payload.get("data"), len(batch), cfg.dimensions))
            outcome = "ok"
            return vectors
        except CortexError as exc:
            outcome = exc.outcome
            raise
        except (KeyError, TypeError, ValueError) as exc:
            err = InvalidModelOutput(f"{name}: malformed embeddings response")
            outcome = err.outcome
            raise err from exc
        finally:
            self._record(
                alias="embed",
                model=name,
                outcome=outcome,
                latency_ms=(time.monotonic() - start) * 1000,
                items=len(texts),
            )

    # ------------------------------------------------------------------ reranking
    async def rerank(
        self, query: str, documents: Sequence[str], *, top_n: int | None = None
    ) -> list[RerankHit]:
        if not documents:
            return []
        name, _server, cfg = self._resolve("rerank", ServerKind.RERANK)
        if cfg.rerank_format == "qwen3":
            # The Qwen3 prompt is built here, so the rerank server must run WITHOUT
            # --chat-template (vLLM suggests one at start-up); with it the template is applied
            # twice and scores degrade silently.
            instruction = cfg.rerank_instruction or _DEFAULT_RERANK_INSTRUCTION
            query = _SPECIAL_TOKEN.sub(" ", query)
            q = f"{_QWEN3_RERANK_PREFIX}<Instruct>: {instruction}\n<Query>: {query}\n"
            docs = [
                f"<Document>: {_SPECIAL_TOKEN.sub(' ', d)}{_QWEN3_RERANK_SUFFIX}" for d in documents
            ]
        else:
            q, docs = query, list(documents)
        body: _Json = {"model": name, "query": q, "documents": docs}
        if top_n is not None:
            body["top_n"] = top_n
        start = time.monotonic()
        outcome: Outcome = "error"
        try:
            payload = await self._post_json(name, "/rerank", body, cfg.total_timeout_s)
            hits = [
                RerankHit(int(r["index"]), float(r["relevance_score"]))
                for r in cast(list[_Json], payload.get("results") or [])
            ]
            if any(not 0 <= h.index < len(documents) for h in hits):
                raise InvalidModelOutput(f"{name}: rerank index out of range")
            hits.sort(key=lambda h: (-h.score, h.index))
            outcome = "ok"
            return hits[:top_n] if top_n is not None else hits
        except CortexError as exc:
            outcome = exc.outcome
            raise
        except (KeyError, TypeError, ValueError) as exc:
            err = InvalidModelOutput(f"{name}: malformed rerank response")
            outcome = err.outcome
            raise err from exc
        finally:
            self._record(
                alias="rerank",
                model=name,
                outcome=outcome,
                latency_ms=(time.monotonic() - start) * 1000,
                items=len(documents),
            )

    async def _post_json(
        self, name: str, path: str, body: Mapping[str, Any], timeout_s: float
    ) -> _Json:
        url = f"{self._cat.base_url(name)}{path}"
        try:
            response = await self._http.post(
                url, json=body, timeout=httpx.Timeout(timeout_s, connect=2.0)
            )
        except httpx.TimeoutException as exc:
            raise ModelTimeout(f"{name}: deadline exceeded") from exc
        except httpx.TransportError as exc:
            raise ModelUnavailable(f"{name}: {type(exc).__name__}") from exc
        _raise_for_status(response, name)
        try:
            payload: object = response.json()
        except ValueError as exc:
            raise InvalidModelOutput(f"{name}: response is not JSON") from exc
        if not isinstance(payload, dict):
            raise InvalidModelOutput(f"{name}: response is not a JSON object")
        return cast(_Json, payload)


def _call_id(headers: Mapping[str, str]) -> str | None:
    """LiteLLM's call id from the reply, or None: absent (vLLM directly) or not a plain id."""
    value = headers.get(_CALL_ID_HEADER)
    return value if value is not None and _CALL_ID.fullmatch(value) else None


class _StreamState:
    """Parses vLLM's server-sent events and keeps the two chat deadlines."""

    def __init__(self, server: str, first_token_s: float, total_s: float) -> None:
        self.server = server
        self.model = server
        self.usage = Usage()
        self.finish_reason = "unknown"
        self.done = False
        self.first_token_ms: float | None = None
        self._start = time.monotonic()
        self._total_s = total_s
        self._deadline = self._start + first_token_s

    def elapsed_ms(self) -> float:
        return (time.monotonic() - self._start) * 1000

    def check_complete(self) -> None:
        """A stream that closed early (server restart, proxy cut) or was aborted is a failure,
        never a short answer that looks complete."""
        if not self.done or self.finish_reason == "unknown":
            raise ModelUnavailable(f"{self.server}: stream ended before the answer finished")
        if self.finish_reason == "abort":
            raise ModelUnavailable(f"{self.server}: generation aborted by the server")
        if self.finish_reason not in _COMPLETE:
            raise InvalidModelOutput(f"{self.server}: unexpected finish {self.finish_reason!r}")

    async def chunks(self, lines: AsyncIterator[str]) -> AsyncIterator[_Json]:
        while True:
            remaining = self._deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            try:
                line = await asyncio.wait_for(anext(lines), timeout=remaining)
            except StopAsyncIteration:
                return  # check_complete() decides whether the answer actually finished
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                self.done = True
                return
            chunk = _parse_chunk(data, self.server)
            if "error" in chunk:
                # vLLM reports mid-stream failures in-band; the detail may echo input, so drop it.
                if _lost_upstream(chunk["error"]):
                    # The LiteLLM proxy (ADR 0027) reports a lost vLLM connection in-band. On the
                    # direct path the same cut is a transport error, so surface it the same way.
                    raise ModelUnavailable(f"{self.server}: upstream lost mid-stream")
                raise CortexError(f"{self.server}: generation failed mid-stream")
            yield chunk

    def apply(self, chunk: _Json) -> list[str]:
        """Update usage and finish state; return visible text. Reasoning fields are ignored."""
        self.model = str(chunk.get("model") or self.model)
        usage = chunk.get("usage")
        if isinstance(usage, dict):
            u = cast(_Json, usage)
            self.usage = Usage(
                int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
            )
        texts: list[str] = []
        for choice in cast(list[_Json], chunk.get("choices") or []):
            text = cast(_Json, choice.get("delta") or {}).get("content")
            if isinstance(text, str) and text:
                if self.first_token_ms is None:
                    self.first_token_ms = self.elapsed_ms()
                    self._deadline = self._start + self._total_s
                texts.append(text)
            if choice.get("finish_reason"):
                self.finish_reason = str(choice["finish_reason"])
        return texts


def _unit_vectors(name: str, data: object, expected: int, dimensions: int | None) -> list[Vector]:
    """The reply's vectors in input order, L2-normalised, or ``InvalidModelOutput``.

    A broken vector must never reach the index, where it would mis-rank every later search.
    ``bool`` is an ``int`` subclass, so ``index: true`` or a vector of booleans is refused by
    exact type. Messages carry counts only, never input text (I-1).
    """
    if not isinstance(data, list):
        raise InvalidModelOutput(f"{name}: embeddings reply has no data list")
    rows = cast(list[object], data)
    if len(rows) != expected:
        raise InvalidModelOutput(f"{name}: {len(rows)} vectors for {expected} texts")
    by_index: dict[int, Vector] = {}
    for position, row in enumerate(rows):
        item = cast(_Json, row) if isinstance(row, dict) else {}
        index = item.get("index", position)
        if type(index) is not int or not 0 <= index < expected or index in by_index:
            raise InvalidModelOutput(f"{name}: embedding index missing, repeated or out of range")
        values = item.get("embedding")
        if not isinstance(values, list):
            raise InvalidModelOutput(f"{name}: embedding has no dimensions list")
        vector = cast(list[object], values)
        if dimensions is not None and len(vector) != dimensions:
            raise InvalidModelOutput(
                f"{name}: embedding has {len(vector)} dimensions, expected {dimensions}"
            )
        by_index[index] = _unit(name, vector)
    return [by_index[i] for i in range(expected)]


def _unit(name: str, vector: list[object]) -> Vector:
    numbers: list[float] = []
    for value in vector:
        if type(value) not in (int, float) or not math.isfinite(cast(float, value)):
            raise InvalidModelOutput(f"{name}: embedding value is not a finite number")
        numbers.append(float(cast(float, value)))
    # hypot scales internally: huge finite values (1e200) cannot overflow the sum of squares to
    # inf and collapse the vector to zeros; a norm past the float range is refused instead.
    norm = math.hypot(*numbers)
    if norm == 0 or not math.isfinite(norm):
        raise InvalidModelOutput(f"{name}: embedding value is zero or too large to normalise")
    return tuple(v / norm for v in numbers)


def _parse_chunk(data: str, server: str) -> _Json:
    try:
        chunk: object = json.loads(data)
    except json.JSONDecodeError as exc:
        raise InvalidModelOutput(f"{server}: malformed stream chunk") from exc
    if not isinstance(chunk, dict):
        raise InvalidModelOutput(f"{server}: malformed stream chunk")
    return cast(_Json, chunk)
