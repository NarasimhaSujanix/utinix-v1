"""Shield's document view for Lens (CH-33, I-6): identifiers masked, a document's names kept.

All numbers here are synthetic; the Aadhaar value is a Verhoeff-valid test number.
"""

from __future__ import annotations

import pytest

from utinix.shield.api import mask_document, mask_with_report
from utinix.shield.ports import IdentifierKind

K = IdentifierKind


@pytest.mark.parametrize(
    "text",
    [
        "| 14 April 2026 | Maha Vishuba Sankranti / Dr B R Ambedkar Jayanti |",
        'Write "Shri/Smt X is hereby posted" in the third person.',
        "Send queries to Smt Sunita Devi, DGM (HR), hr-helpdesk@utility.example",
        "Office: Vill: Rampur, PIN 751001",
    ],
)
def test_a_documents_names_addresses_and_emails_are_kept(text: str) -> None:
    report = mask_document(text)
    assert report.text.value == text
    assert report.total == 0


def test_the_prompt_view_still_masks_a_name_the_document_view_keeps() -> None:
    text = "Dr B R Ambedkar Jayanti"
    assert mask_with_report(text).text.value != text
    assert mask_document(text).text.value == text


def test_identifiers_in_a_document_are_masked() -> None:
    report = mask_document(
        "Smt Sunita Devi, Aadhaar 2341 2341 2346, mobile +91 98765 43210, "
        "PAN ABCPE1234F, consumer no 123456789"
    )
    assert report.text.value == (
        "Smt Sunita Devi, Aadhaar XXXX XXXX 2346, mobile XXXXXX3210, "
        "PAN XXXXX1234X, consumer no XXXXX6789"
    )
    assert dict(report.counts) == {K.AADHAAR: 1, K.PHONE: 1, K.PAN: 1, K.CONSUMER_NUMBER: 1}
