from __future__ import annotations

from utinix.pulse.attributes import REDACTED, clean, label


def test_unknown_keys_are_dropped() -> None:
    assert clean({"utinix.alias": "reason", "question": "my bill"}) == {"utinix.alias": "reason"}


def test_free_text_values_are_redacted() -> None:
    out = clean({"error.type": "bad prompt from Ravi Kumar", "http.route": "/api/v1/chat/{id}"})
    assert out == {"error.type": REDACTED, "http.route": "/api/v1/chat/{id}"}


def test_numbers_pass_and_none_is_dropped() -> None:
    assert clean({"gen_ai.usage.input_tokens": 42, "utinix.first_token_ms": None}) == {
        "gen_ai.usage.input_tokens": 42
    }


def test_labels_fall_back_to_other_outside_the_closed_set() -> None:
    assert label("reason", frozenset({"reason"})) == "reason"
    assert label("someone@example.com", frozenset({"reason"})) == "other"
    assert label("free text") == REDACTED
