"""Custom patterns (AD-SF-06), the India PII pack (AD-SF-04) and test masking (AD-SF-05)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from utinix.shield.api import (
    CustomPattern,
    CustomPatternRegistry,
    CustomPatternSet,
    Tier0Masker,
    india_pii_pack,
    try_masking,
)
from utinix.shield.internal.custom_patterns import validate

VOTER = CustomPattern(
    "voter_id",
    "VOTER_ID",
    r"\b[A-Z]{3}[0-9]{7}\b",
    keep_last=3,
    should_match=("EPIC ABC1234567",),
    should_not_match=("ABCD1234567", "AB1234567"),
)
STAFF = CustomPattern("staff", "STAFF_NO", r"\bWB-EMP-[0-9]{5}\b", should_match=("WB-EMP-00123",))
V1 = CustomPatternSet(1, (VOTER,))


def test_built_in_rules_run_first_then_custom_patterns() -> None:
    registry = CustomPatternRegistry()
    masker = Tier0Masker(registry)
    text = "Voter ID ABC1234567, phone 9876543210, staff WB-EMP-00123"
    assert masker.mask(text).value == "Voter ID ABC1234567, phone XXXXXX3210, staff WB-EMP-00123"
    assert registry.publish(V1) == []
    assert masker.mask(text).value == (
        "Voter ID [VOTER_ID ending 567], phone XXXXXX3210, staff WB-EMP-00123"
    )
    assert registry.publish(CustomPatternSet(2, (VOTER, STAFF))) == []
    assert masker.mask(text).value.endswith("staff [STAFF_NO]")
    assert registry.publish(V1) == ["set:version_not_newer"]
    assert registry.rollback(1)
    assert masker.mask(text).value.endswith("staff WB-EMP-00123")


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"regex": "(a+)+$"}, "voter_id:slow_pattern"),
        ({"regex": r"(\d)\1"}, "voter_id:slow_pattern"),
        ({"regex": "[A-Z"}, "voter_id:bad_regex"),
        ({"regex": "x" * 201}, "voter_id:too_long"),
        ({"regex": "[0-9]*"}, "voter_id:matches_empty"),
        ({"label": "voter id"}, "voter_id:bad_label"),
        ({"keep_last": 5}, "voter_id:keep_last_out_of_range"),
        ({"should_match": ()}, "voter_id:no_examples"),
        ({"should_match": ("ID 12",)}, "voter_id:example_not_matched"),
        ({"should_not_match": ("XYZ7654321",)}, "voter_id:negative_example_matched"),
    ],
)
def test_bad_patterns_are_rejected(change: dict[str, object], error: str) -> None:
    pattern = replace(VOTER, **change)
    assert error in validate(CustomPatternSet(1, (pattern,)))
    registry = CustomPatternRegistry()
    assert registry.publish(CustomPatternSet(1, (pattern,)))
    assert registry.live is None


def test_duplicate_ids_are_rejected() -> None:
    assert "set:duplicate_id" in validate(CustomPatternSet(1, (VOTER, VOTER)))


def test_try_masking_previews_a_draft_without_publishing() -> None:
    preview = try_masking("EPIC ABC1234567, Aadhaar 2341 2341 2346", CustomPatternSet(9, (VOTER,)))
    assert preview.text.value == "EPIC [VOTER_ID ending 567], Aadhaar XXXX XXXX 2346"
    assert dict(preview.counts) == {"aadhaar": 1, "voter_id": 1}
    assert preview.errors == ()
    bad = try_masking("ABC1234567", CustomPatternSet(9, (replace(VOTER, regex="(a+)+"),)))
    assert bad.errors == ("voter_id:slow_pattern",)
    assert bad.text.value == "ABC1234567"


def test_every_pack_example_is_masked_by_its_own_detector() -> None:
    pack = india_pii_pack()
    assert [d.id for d in pack] == [
        "aadhaar",
        "phone",
        "consumer_number",
        "pan",
        "bank_account",
        "long_number",
        "email",
        "name",
        "address",
    ]
    for detector in pack:
        preview = try_masking(detector.example)
        assert dict(preview.counts) == {detector.id: 1}, detector.id
        assert detector.example_masked == preview.text.value != detector.example
