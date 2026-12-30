"""Masked names are numbered within one text, and public figures from holidays are kept (#260,
#152, I-6). Numbering is local to a single call: no key, no hash and no state between texts, so
nothing exists that could reverse a token (ADR 0007)."""

from __future__ import annotations

import pytest

from utinix.shield.api import Shield, ShieldPorts, mask, mask_document, mask_with_report
from utinix.shield.fakes import FakeClock, FakeDecisionSink, FakeEntityDetector
from utinix.shield.internal.entities import apply_spans
from utinix.shield.ports import EntitySpan, IdentifierKind

K = IdentifierKind


def test_different_names_in_one_text_get_different_numbers() -> None:
    text = "My name is Ravi Kumar. Shri A. K. Das, AE, has not replied"
    report = mask_with_report(text)
    assert report.text.value == "My name is [NAME_1]. Shri [NAME_2], AE, has not replied"
    assert dict(report.counts) == {K.NAME: 2}


def test_the_same_name_twice_in_one_text_gets_the_same_number() -> None:
    text = "Shri A. K. Das, AE, said Shri A K Das would call. Smt Sunita Devi agreed"
    assert mask(text).value == (
        "Shri [NAME_1], AE, said Shri [NAME_1] would call. Smt [NAME_2] agreed"
    )


def test_numbering_starts_again_in_every_text() -> None:
    """No state between calls: the same name in two messages is not linkable (ADR 0007)."""
    assert mask("Shri Ravi Das, AE").value == "Shri [NAME_1], AE"
    assert mask("Smt Sunita Devi and Shri Ravi Das").value == "Smt [NAME_1] and Shri [NAME_2]"


def test_numbering_carries_on_after_tokens_already_in_the_text() -> None:
    """The answer path masks model output that echoes the prompt's tokens; a new name must not
    reuse a number that is already there (#492 review)."""
    assert mask("Ask [NAME_1] or Shri Ravi Das").value == "Ask [NAME_1] or Shri [NAME_2]"
    assert mask("[NAME_3] and Smt Sunita Devi").value == "[NAME_3] and Smt [NAME_4]"


def test_the_callers_kept_own_name_takes_no_number() -> None:
    out = mask("My name is Ajith. Shri Ravi Das is my AE", own_name="Ajith").value
    assert out == "My name is Ajith. Shri [NAME_1] is my AE"


@pytest.mark.parametrize(
    "text",
    [
        "Is Dr B R Ambedkar Jayanti a holiday?",
        "Is Dr. B. R. Ambedkar Jayanti a holiday in 2026?",
        "Is Dr B R Ambedkar jayanti a holiday?",
        "Dr B R Ambedkar birthday circular",
        "Is Shri Biju Patnaik Jayanti a holiday?",
        "Is Sri Guru Nanak Dev's birthday a holiday?",
    ],
)
def test_public_figures_named_for_holidays_are_not_masked(text: str) -> None:
    """#152: masking these made retrieval miss the holiday list."""
    assert mask(text).value == text


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("Shri Ravi Das is hereby posted", "Shri [NAME_1] is hereby posted"),
        ("Smt Jayanti is on leave", "Smt [NAME_1] is on leave"),
        ("Dr Ambedkar Mohanty, AE", "Dr [NAME_1], AE"),
        ("Shri Biju Patnaik Das, lineman", "Shri [NAME_1], lineman"),
        # A listed name with no occasion word is a person, not an observance (#492 review).
        ("Shri Biju Patnaik is posted to Cuttack", "Shri [NAME_1] is posted to Cuttack"),
        ("Dr B R Ambedkar, JE, has joined", "Dr [NAME_1], JE, has joined"),
        # Names that are also common personal names are not on the list at all.
        (
            "Shri Rajendra Prasad, AE Cuttack, is hereby transferred",
            "Shri [NAME_1], AE Cuttack, is hereby transferred",
        ),
        ("Leave on Dr Rajendra Prasad Jayanti", "Leave on Dr [NAME_1] Jayanti"),
        ("Shri Madhusudan Das Jayanti", "Shri [NAME_1] Jayanti"),
        ("Dr Ambedkar birthday circular", "Dr [NAME_1] birthday circular"),
    ],
)
def test_private_names_that_look_like_public_ones_are_still_masked(text: str, masked: str) -> None:
    """Only a whole listed name followed by an occasion word is kept: a first name that is also a
    holiday word, a public surname inside a longer private name, or a listed name with no
    occasion is masked as before (I-6)."""
    assert mask(text).value == masked


def test_documents_still_keep_every_name() -> None:
    text = "Shri Ravi Das is posted. Dr B R Ambedkar Jayanti is a holiday"
    assert mask_document(text).text.value == text


def test_detector_names_continue_the_numbering() -> None:
    report = mask_with_report("Shri Ravi Das met Priya and then Priya met Mohan")
    assert report.text.value == "Shri [NAME_1] met Priya and then Priya met Mohan"
    text = report.text.value
    spans = [
        EntitySpan(K.NAME, start, start + len(word), 0.9)
        for word, start in (("Priya", text.index("Priya")), ("Priya", text.rindex("Priya")))
    ] + [EntitySpan(K.NAME, text.index("Mohan"), text.index("Mohan") + 5, 0.9)]
    out = apply_spans(report, spans, threshold=0.6)
    assert out.text.value == "Shri [NAME_1] met [NAME_2] and then [NAME_2] met [NAME_3]"
    assert dict(out.counts) == {K.NAME: 4}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # #492 review: rules mask the 2nd mention, the detector the 1st; one person, in order.
        ("Ravi Kumar here, my name is Ravi Kumar", "[NAME_1] here, my name is [NAME_1]"),
        ("Sita called. My name is Ravi Kumar", "[NAME_1] called. My name is [NAME_2]"),
    ],
)
async def test_rule_and_detector_names_are_numbered_in_one_pass(text: str, expected: str) -> None:
    detector = FakeEntityDetector({"Ravi Kumar": K.NAME, "Sita": K.NAME})
    shield = Shield(ShieldPorts(FakeDecisionSink(), FakeClock(), entities=detector))
    report = await shield.mask_message(text)
    assert report.text.value == expected
