"""Names with no cue go to the entity detector (Presidio) after the Tier-0 rules; its spans are
checked, and a detector outage falls back to the rules with ``complete=False``."""

from __future__ import annotations

from utinix.shield.api import Shield, ShieldPorts
from utinix.shield.fakes import FakeClock, FakeDecisionSink, FakeEntityDetector
from utinix.shield.internal.entities import apply_spans
from utinix.shield.internal.tier0 import mask_text
from utinix.shield.ports import EntitySpan, IdentifierKind

K = IdentifierKind


def shield(detector: FakeEntityDetector | None) -> Shield:
    return Shield(ShieldPorts(FakeDecisionSink(), FakeClock(), entities=detector))


async def test_names_without_a_cue_are_masked_after_the_rules() -> None:
    detector = FakeEntityDetector({"Ravi Kumar": K.NAME, "Salt Lake Sector 5": K.ADDRESS})
    report = await shield(detector).mask_message(
        "Ravi Kumar here from Salt Lake Sector 5, phone 9876543210"
    )
    assert report.text.value == "[NAME_1] here from [ADDRESS], phone XXXXXX3210"
    assert dict(report.counts) == {K.NAME: 1, K.ADDRESS: 1, K.PHONE: 1}
    assert report.complete
    assert detector.seen == ["Ravi Kumar here from Salt Lake Sector 5, phone XXXXXX3210"]


async def test_without_a_detector_only_the_rules_run() -> None:
    report = await shield(None).mask_message("Ravi Kumar here, my name is Ravi Kumar")
    assert report.text.value == "Ravi Kumar here, my name is [NAME_1]"


async def test_detector_outage_falls_back_to_rules_and_says_so() -> None:
    report = await shield(FakeEntityDetector(unavailable=True)).mask_message("call 9876543210")
    assert report.text.value == "call XXXXXX3210"
    assert not report.complete


def test_bad_spans_are_ignored() -> None:
    base = mask_text("Ravi Kumar, phone 9876543210")
    text = base.text.value  # "Ravi Kumar, phone XXXXXX3210"
    spans = [
        EntitySpan(K.NAME, 0, 4, 0.2),  # below the threshold
        EntitySpan(K.PHONE, 0, 4, 0.9),  # not a kind the detector may mask
        EntitySpan(K.NAME, 18, 28, 0.9),  # over an existing mask
        EntitySpan(K.NAME, 5, 999, 0.9),  # outside the text
        EntitySpan(K.NAME, 0, 10, 0.9),
        EntitySpan(K.NAME, 5, 10, 0.9),  # overlaps the one before
    ]
    report = apply_spans(base, spans, threshold=0.6)
    assert text == "Ravi Kumar, phone XXXXXX3210"
    assert report.text.value == "[NAME_1], phone XXXXXX3210"
    assert dict(report.counts) == {K.PHONE: 1, K.NAME: 1}
