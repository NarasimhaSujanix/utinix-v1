"""Exception and span helpers of the Weave FSM (sync tests)."""

from __future__ import annotations

import contextlib
import time
from collections.abc import Generator

import pytest

from utinix.weave.internal.fsm import PortFailure, original_span


def test_port_failure_survives_a_context_manager() -> None:
    @contextlib.contextmanager
    def passthrough() -> Generator[None]:
        yield

    with pytest.raises(PortFailure), passthrough():
        raise PortFailure(code="x", refusal_type=None)


def test_original_span_maps_back_to_the_chunk_text() -> None:
    chunk = "Leave:  the \u201cearned\u201d leave is 30\u00a0days \u2014 see rule 4."
    assert original_span(chunk, '"earned" leave is 30 days - see') == (
        "\u201cearned\u201d leave is 30\u00a0days \u2014 see"
    )
    assert original_span(chunk, "not in the chunk") == "not in the chunk"


def test_original_span_is_linear_on_long_chunks() -> None:
    chunk = "word " * 2000 + "the penalty is five thousand rupees " + "word " * 2000
    quote = "the penalty is five thousand rupees " * 1
    start = time.perf_counter()
    assert original_span(chunk, quote) == quote.strip()
    assert time.perf_counter() - start < 0.5
