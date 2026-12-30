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
    mask_for_logs,
    mask_with_report,
    try_masking,
)
from utinix.shield.internal.custom_patterns import validate
from utinix.shield.internal.pii_policy import LOG
from utinix.shield.internal.tier0 import mask_text

VOTER = CustomPattern(  # a ration card number: a kind the built-in rules do not know
    "voter_id",
    "VOTER_ID",
    r"\bRC[0-9]{7}\b",
    keep_last=3,
    should_match=("card RC1234567",),
    should_not_match=("RCX1234567", "RC123456"),
)
STAFF = CustomPattern("staff", "STAFF_NO", r"\bWB-EMP-[0-9]{5}\b", should_match=("WB-EMP-00123",))
V1 = CustomPatternSet(1, (VOTER,))


def test_built_in_rules_run_first_then_custom_patterns() -> None:
    registry = CustomPatternRegistry()
    masker = Tier0Masker(registry)
    text = "Voter ID RC1234567, phone 9876543210, staff WB-EMP-00123"
    assert masker.mask(text).value == "Voter ID RC1234567, phone XXXXXX3210, staff WB-EMP-00123"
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
        ({"should_not_match": ("RC7654321",)}, "voter_id:negative_example_matched"),
    ],
)
def test_bad_patterns_are_rejected(change: dict[str, object], error: str) -> None:
    pattern = replace(VOTER, **change)
    assert error in validate(CustomPatternSet(1, (pattern,)))
    registry = CustomPatternRegistry()
    assert registry.publish(CustomPatternSet(1, (pattern,)))
    assert registry.live is None


def test_removing_a_pattern_that_is_not_live_never_echoes_the_id() -> None:
    """#690 review (I-1): the id may hold anything a caller typed, a phone number say."""
    registry = CustomPatternRegistry()
    assert registry.remove("9876543210") == ["pattern:not_live"]
    assert registry.publish(V1) == []
    assert registry.remove("Ravi Kumar") == ["pattern:not_live"]
    assert registry.remove("voter_id") == []
    assert registry.live is not None
    assert registry.live.patterns == CustomPatternSet(2, ())


def test_duplicate_ids_are_rejected() -> None:
    assert "set:duplicate_id" in validate(CustomPatternSet(1, (VOTER, VOTER)))


def test_try_masking_previews_a_draft_without_publishing() -> None:
    preview = try_masking("card RC1234567, Aadhaar 2341 2341 2346", CustomPatternSet(9, (VOTER,)))
    assert preview.text.value == "card [VOTER_ID ending 567], Aadhaar XXXX XXXX 2346"
    assert dict(preview.counts) == {"aadhaar": 1, "voter_id": 1}
    assert preview.errors == ()
    bad = try_masking("RC1234567", CustomPatternSet(9, (replace(VOTER, regex="(a+)+"),)))
    assert bad.errors == ("voter_id:slow_pattern",)
    assert bad.text.value == "RC1234567"


def test_every_pack_example_is_masked_by_its_own_detector() -> None:
    pack = india_pii_pack()
    assert [d.label for d in pack] == [
        "Aadhaar number",
        "PAN",
        "Mobile number",
        "Bank account",
        "IFSC code",
        "Consumer number",
        "Meter serial",
        "Voter ID (EPIC)",
        "Email address",
        "Postal address",
        "Person name",
        "Long number",
    ]
    for detector in pack:
        logged = mask_text(detector.example, LOG)
        assert {str(k): v for k, v in logged.counts.items()} == {detector.id: 1}, detector.id
        assert detector.example_masked == logged.text.value != detector.example


@pytest.mark.parametrize(
    ("text", "prompt", "log"),
    [
        ("IFSC SBIN0001234", "IFSC SBIN0001234", "IFSC SBIN0XXXXXX"),
        ("meter MTR12349921", "meter MTR12349921", "meter MTR-XXXX9921"),
        ("EPIC ABC1234567", "EPIC XXXXXX4567", "EPIC XXXXXX4567"),
    ],
)
def test_ifsc_and_meter_stay_in_prompts_and_are_masked_in_logs(
    text: str, prompt: str, log: str
) -> None:
    assert mask_with_report(text).text.value == prompt
    assert mask_for_logs(text).value == log
