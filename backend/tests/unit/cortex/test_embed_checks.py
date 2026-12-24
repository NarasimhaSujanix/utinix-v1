"""Embedding replies are checked before a vector leaves Cortex (KN-06).

A broken embedder reply (wrong dimension, NaN, booleans, a repeated or boolean index) must never
reach the vector index: it would be stored and silently mis-rank every later search.
"""

from __future__ import annotations

import json
import math
from typing import Any

import httpx
import pytest

from utinix.cortex import client as client_module
from utinix.cortex.catalogue import Catalogue
from utinix.cortex.errors import CortexError, InvalidModelOutput, ModelOverloaded, ModelUnavailable

from .conftest import Handler

DIM = 8


def cortex(catalogue: Catalogue, handler: Handler) -> client_module.VLLMCortex:
    aliases = dict(catalogue.aliases)
    aliases["embed"] = aliases["embed"].model_copy(update={"dimensions": DIM})
    cat = catalogue.model_copy(update={"aliases": aliases})
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client_module.VLLMCortex(cat, http=http)


def reply(*items: dict[str, Any]) -> Handler:
    body = json.dumps({"data": list(items)}).encode()  # allows NaN, as a broken server sends

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body, headers={"content-type": "application/json"})

    return handler


def test_the_catalogue_embed_alias_pins_the_index_dimension(catalogue: Catalogue) -> None:
    assert catalogue.aliases["embed"].dimensions == 1024  # knowledge.chunk.embedding vector(1024)


async def test_embedder_honours_the_reply_index_and_normalizes(catalogue: Catalogue) -> None:
    first, second = [3.0] + [0.0] * (DIM - 1), [0.0, 4.0] + [0.0] * (DIM - 2)
    handler = reply({"index": 1, "embedding": second}, {"index": 0, "embedding": first})
    vectors = await cortex(catalogue, handler).embed(["a", "b"], kind="document")
    assert vectors[0][0] == pytest.approx(1.0), "index 0 is the FIRST input, not the first reply"
    assert vectors[1][1] == pytest.approx(1.0)
    for vector in vectors:
        assert math.fsum(v * v for v in vector) == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("index", "values", "problem"),
    [
        (True, [0.5] * DIM, "index"),
        (0, [True] * DIM, "value"),
        (0, [float("nan")] + [0.5] * (DIM - 1), "value"),
        (0, [0.0] * DIM, "value"),
        (0, [1.5e308] * DIM, "value"),
        (0, ["0.5"] * DIM, "value"),
        (0, [0.5] * (DIM - 1), "dimensions"),
        (0, [0.5] * (DIM + 1), "dimensions"),
        (0, "0.5", "dimensions"),
    ],
)
async def test_embedder_rejects_bad_vectors(
    catalogue: Catalogue, index: Any, values: Any, problem: str
) -> None:
    with pytest.raises(InvalidModelOutput, match=problem):
        await cortex(catalogue, reply({"index": index, "embedding": values})).embed(
            ["a"], kind="document"
        )


async def test_embedder_rejects_a_boolean_index_even_in_range(catalogue: Catalogue) -> None:
    vector = [0.5] * DIM
    handler = reply({"index": True, "embedding": vector}, {"index": 0, "embedding": vector})
    with pytest.raises(InvalidModelOutput, match="index"):  # `true` is no index 1
        await cortex(catalogue, handler).embed(["a", "b"], kind="document")


async def test_embedder_rejects_a_repeated_index(catalogue: Catalogue) -> None:
    vector = [0.5] * DIM
    handler = reply({"index": 0, "embedding": vector}, {"index": 0, "embedding": vector})
    with pytest.raises(InvalidModelOutput, match="index"):
        await cortex(catalogue, handler).embed(["a", "b"], kind="document")


async def test_embedder_huge_but_finite_values_normalize_to_a_unit_vector(
    catalogue: Catalogue,
) -> None:
    handler = reply({"index": 0, "embedding": [1e200] * DIM})
    (vector,) = await cortex(catalogue, handler).embed(["a"], kind="document")
    assert all(math.isfinite(v) for v in vector)
    assert math.fsum(v * v for v in vector) == pytest.approx(1.0), "never an all-zero vector"


def _status(code: int) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(code, json={"error": "echo of the input"})

    return handler


def _bad_json(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=b"not json")


def _refused(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)


@pytest.mark.parametrize(
    ("handler", "error"),
    [
        (_status(429), ModelOverloaded),
        (_status(503), ModelOverloaded),
        (_refused, ModelUnavailable),
        (_bad_json, InvalidModelOutput),
        (reply({"index": 0, "embedding": [0.5] * 3}), InvalidModelOutput),
        (reply({"index": 0, "embedding": [0.5] * DIM}), InvalidModelOutput),  # 1 vector, 2 texts
    ],
)
async def test_embedder_failures_are_typed(
    catalogue: Catalogue, handler: Handler, error: type[CortexError]
) -> None:
    with pytest.raises(error):
        await cortex(catalogue, handler).embed(["a", "b"], kind="document")


async def test_a_client_error_is_typed_but_not_retryable(catalogue: Catalogue) -> None:
    with pytest.raises(CortexError) as raised:
        await cortex(catalogue, _status(400)).embed(["a"], kind="document")
    assert type(raised.value) is CortexError
    assert "echo" not in str(raised.value), "the body may echo the input"


async def test_embedder_never_fakes_vectors(catalogue: Catalogue) -> None:
    assert not hasattr(client_module, "FakeEmbedder"), "the fake lives in cortex.fakes only"
    with pytest.raises(ModelUnavailable):
        await cortex(catalogue, _refused).embed(["a"], kind="query")
