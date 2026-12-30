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
    # A public figure named for a holiday is kept in prompts too (#152, test_name_tokens.py).
    text = "Shri Ravi Das is hereby posted as AE"
    assert mask_with_report(text).text.value == "Shri [NAME_1] is hereby posted as AE"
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


@pytest.mark.parametrize(
    ("asked", "masked"),
    [
        ("When is Dr B R Ambedkar Jayanti in 2026?", "When is Dr B R Ambedkar Jayanti in 2026?"),
        ("Is Shri Biju Patnaik Jayanti a holiday?", "Is Shri Biju Patnaik Jayanti a holiday?"),
        ("Is Shri Ravi Das Jayanti a holiday?", "Is Shri [NAME_1] Jayanti a holiday?"),
        ("Can Mr Sahoo take earned leave?", "Can Mr [NAME_1] take earned leave?"),
    ],
)
def test_a_titled_name_is_masked_but_the_occasion_after_it_stays(asked: str, masked: str) -> None:
    """Spark A, 24 Dec (#152): "Dr B R Ambedkar Jayanti" became "Dr [NAME]", so the question
    lost its subject and was routed out of scope. The occasion word always stays; a listed
    public figure before it stays too, and any other name is still masked (ADR 0007)."""
    assert mask_with_report(asked).text.value == masked
