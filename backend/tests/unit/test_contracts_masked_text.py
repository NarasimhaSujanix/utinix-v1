"""MaskedText keeps its content out of reprs and tracebacks (I-1)."""

from __future__ import annotations

import pytest

from utinix.contracts.text import MaskedText


def test_repr_and_str_hide_the_text() -> None:
    text = MaskedText("Aadhaar [AADHAAR] for leave")
    assert "leave" not in repr(text)
    assert "leave" not in str(text)
    assert repr(text) == "MaskedText(<27 chars>)"


def test_value_equality_and_length() -> None:
    assert MaskedText("a") == MaskedText("a")
    assert len(MaskedText("abc")) == 3


def test_non_string_is_rejected() -> None:
    with pytest.raises(TypeError):
        MaskedText(b"bytes")  # type: ignore[arg-type] - checking the runtime guard
