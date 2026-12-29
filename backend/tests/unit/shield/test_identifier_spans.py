"""Tier-0 rules report spans on a same-length fold (#93, I-6).

``identifier_spans`` matches on a folded copy of the text that has the same length, so each
span is an offset into the text the caller passed in, untouched characters and all. Ported from
the hybrid pipeline's tests, with Shield's masks (``XXXX XXXX 0124``) in place of
``[REDACTED]``. All numbers are synthetic; the Aadhaar value is a Verhoeff-valid test number.
"""

from __future__ import annotations

import itertools
import re
import time

import pytest

from utinix.shield.api import mask_with_report
from utinix.shield.internal.fold import fold
from utinix.shield.internal.pii_policy import LOG, PROMPT
from utinix.shield.internal.tier0 import identifier_spans, redact
from utinix.shield.ports import IdentifierKind

K = IdentifierKind
AADHAAR = "2345 6789 0124"


def test_fold_keeps_the_length_and_maps_lookalikes() -> None:
    raw = "\u0968\u0969\u2013\u00a0\u00b7\u200d\u200c\u00ad\U000e0041x"
    folded = fold(raw)
    assert len(folded) == len(raw)
    assert folded == "23- .    x"
    assert fold("plain ASCII 2345") == "plain ASCII 2345"
    assert fold("\u0909\u092a\u092d\u094b\u0915\u094d\u0924\u093e") == (
        "\u0909\u092a\u092d\u094b\u0915\u094d\u0924\u093e"
    )


@pytest.mark.parametrize(
    "raw",
    [
        "Aadhaar 2345\u200d6789\u200d0124",  # ZWJ
        "Aadhaar 2345\u200c6789\u200c0124",  # ZWNJ
        "Aadhaar 2345\u200b6789\u200b0124",  # ZWSP
        "Aadhaar 2345\u20606789\u20600124",  # word joiner
        "Aadhaar 2345\u20136789\u20130124",  # en dash, as Word autocorrects " - "
        "Aadhaar 2345\u00a06789\u00a00124",  # no-break space
        "Aadhaar 2345/6789/0124",
        "Aadhaar 2345_6789_0124",
        "Aadhaar \u0968\u0969\u096a\u096b \u096c\u096d\u096e\u096f \u0966\u0967\u0968\u096a",
    ],
)
def test_zero_width_characters_between_digit_groups(raw: str) -> None:
    spans = identifier_spans(raw)
    assert [(s.start, s.end, s.kind) for s in spans] == [(8, len(raw), K.AADHAAR)]
    report = mask_with_report(raw)
    assert dict(report.counts) == {K.AADHAAR: 1}
    assert report.text.value.endswith("XXXX XXXX 0124")
    assert "6789" not in report.text.value


@pytest.mark.parametrize("raw", ["Mobile 98765\u200d43210", "Mobile 98765\u201143210"])
def test_zero_width_and_dash_variants_inside_a_mobile_number(raw: str) -> None:
    report = mask_with_report(raw)
    assert dict(report.counts) == {K.PHONE: 1}
    assert report.text.value == "Mobile XXXXXX3210"


@pytest.mark.parametrize(
    ("raw", "kept", "masked"),
    [
        ("Plot 4521 2345 6789 0124 Hyderabad", "Plot 4521 ", "XXXX XXXX 0124 Hyderabad"),
        ("Ward 7731 2345 6789 0124", "Ward 7731 ", "XXXX XXXX 0124"),
        ("Ramesh 2024 2345 6789 0124", "Ramesh 2024 ", "XXXX XXXX 0124"),
        ("Contact 75000 98765 43210", "Contact ", "XXXXXX3210"),
    ],
)
def test_rejected_candidate_never_hides_the_identifier_next_to_it(
    raw: str, kept: str, masked: str
) -> None:
    text = mask_with_report(raw).text.value
    assert text == kept + masked
    assert not re.search(r"6789|98765|43210", text), text


def test_aadhaar_never_starts_with_0_or_1_unless_a_label_says_so() -> None:
    assert K.AADHAAR not in mask_with_report("Reference 1234 5678 9012").counts
    assert K.AADHAAR not in mask_with_report("Reference 0234 5678 9012").counts
    assert dict(mask_with_report(f"Aadhaar {AADHAAR}").counts) == {K.AADHAAR: 1}


def test_spans_are_sorted_disjoint_and_one_per_identifier() -> None:
    raw = f"Aadhaar {AADHAAR}, mobile +91 98765 43210, PAN ABCPE1234F, a/c 1234567890"
    spans = identifier_spans(raw)
    assert [s.kind for s in spans] == [K.AADHAAR, K.PHONE, K.PAN, K.BANK_ACCOUNT]
    assert [raw[s.start : s.end] for s in spans] == [
        AADHAAR,
        "+91 98765 43210",
        "ABCPE1234F",
        "1234567890",
    ]
    assert all(a.end <= b.start for a, b in itertools.pairwise(spans))
    assert redact(raw, spans) == mask_with_report(raw).text.value


def test_the_view_decides_which_kinds_are_spans() -> None:
    raw = "IFSC SBIN0001234, meter MTR12349921"
    assert identifier_spans(raw, PROMPT) == ()
    assert [s.kind for s in identifier_spans(raw, LOG)] == [K.IFSC, K.METER_SERIAL]


def test_redact_maps_spans_onto_a_slice_by_offset() -> None:
    raw = f"intro. Aadhaar {AADHAAR} end"
    spans = identifier_spans(raw)
    assert redact(raw[7:], spans, offset=7) == "Aadhaar XXXX XXXX 0124 end"


def test_a_span_repr_shows_no_digits() -> None:
    (span,) = identifier_spans(f"Aadhaar {AADHAAR}")
    assert "0124" not in repr(span)


def _export(rows: int) -> str:
    return "\n".join(f"Consumer {i}, mobile 98{i:08d}, account No 1{i:011d}" for i in range(rows))


def _seconds_to_mask(text: str) -> float:
    started = time.perf_counter()
    identifier_spans(text)
    mask_with_report(text)
    return time.perf_counter() - started


def test_masking_is_linear_on_a_2_mib_consumer_export() -> None:
    # Linear means 4x the text takes about 4x the time; a quadratic scan takes about 16x. The
    # ratio holds on any runner, where a fixed wall-time limit failed on slower CI machines.
    text, quarter = _export(40_000), _export(10_000)
    assert len(text) > 2_000_000
    spans = identifier_spans(text)
    report = mask_with_report(text)
    assert len(spans) == report.total == 80_000
    assert "9800012345" not in report.text.value

    small = min(_seconds_to_mask(quarter) for _ in range(2))  # the best of two: less noise
    full = _seconds_to_mask(text)
    assert full < 8 * small, f"4x the text took {full / small:.1f}x the time; linear is about 4x"
    assert full < 60.0, f"masking took {full:.1f}s; a quadratic scan takes minutes"
